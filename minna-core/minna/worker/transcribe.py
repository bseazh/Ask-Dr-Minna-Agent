"""Audio/video -> structured parenting-knowledge Markdown worker (Spec 03 redline #5, Spec 15 T1.1).

OpenViking cannot parse media directly, so every audio/video asset is
preprocessed and transcribed first. Backends (``TRANSCRIBE_BACKEND``):

- ``mock``       deterministic Markdown so tests/dev run offline; also the
                 automatic fallback whenever ``DASHSCOPE_API_KEY`` is absent.
- ``dashscope``  (production default) Alibaba Bailian ASR via the OpenAI
                 compatible endpoint using ``DASHSCOPE_API_KEY`` /
                 ``DASHSCOPE_BASE_URL``. The retired ``qwen2-audio-instruct``
                 model is gone (it 404s); ASR now runs on ``qwen3-asr-flash``.

Dashscope media pipeline (4C4G friendly, all disk work in one temp dir):

1. ``ffprobe`` reads the container duration.
2. ``ffmpeg -y -i <in> -vn -ac 1 -ar 16000 -b:a 64k <out.mp3>`` extracts a
   lightweight 16 kHz mono MP3 voice track (video frames are dropped).
3. Audio longer than :data:`SEGMENT_SECONDS` is split with
   ``ffmpeg -f segment -segment_time 180`` so every ASR submit stays small.
4. Each segment goes to Bailian ``qwen3-asr-flash`` through the OpenAI
   compatible ``/chat/completions`` call with a single plain-string
   ``data:audio/mp3;base64,`` audio part (the ASR task rejects dict-shaped
   audio values and any extra text part); segment texts are merged in order.
5. Bailian ``qwen-flash`` distills the merged transcript into the canonical
   structured parenting-knowledge Markdown (``# title`` / ``## 核心育儿要点``
   / ``## 实操沟通话术示例`` / ``## 完整语音转写全文``).

Redline #2 (zero raw-content logging): logs carry only the media sha256
prefix, duration seconds, segment count, elapsed ms and transcript char
counts — never the transcript itself.

Any provider/ffmpeg failure degrades to the mock backend and flags
``degraded=True`` instead of blocking the ingest pipeline.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import math
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

import httpx

logger = logging.getLogger("minna.worker.transcribe")

MOCK = "mock"
DASHSCOPE = "dashscope"

# Bailian ASR model served through the compatible-mode endpoint. The old
# ``qwen2-audio-instruct`` is retired provider-side (404) — never use it again.
DEFAULT_ASR_MODEL = "qwen3-asr-flash"
DEFAULT_STRUCTURE_MODEL = "qwen-flash"
DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
MAX_SUBMIT_BYTES = 25 * 1024 * 1024  # hard stop before we even try a huge payload

# Media containers/streams accepted for the ffmpeg -> ASR pipeline.
SUPPORTED_MEDIA_SUFFIXES = (".mp4", ".mov", ".webm", ".m4v", ".mp3", ".wav", ".m4a", ".aac", ".ogg")

# Segments above this length are split again by ffmpeg before each ASR submit.
SEGMENT_SECONDS = 180

STRUCTURE_SYSTEM_PROMPT = (
    "你是资深育儿知识编辑。把用户给出的语音逐字稿提炼成结构化育儿知识 Markdown。"
    "严格输出以下四段结构，不要添加其他小节，不要输出任何额外说明：\n"
    "# <根据内容拟定的简短中文标题>\n"
    "## 核心育儿要点\n"
    "- 要点（3-6 条，每条一句话）\n"
    "## 实操沟通话术示例\n"
    "- 家长可以直接使用的话术（2-4 条）\n"
    "## 完整语音转写全文\n"
    "<逐字稿原文，一字不改地完整保留>"
)


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def _env_float(key: str, default: float) -> float:
    try:
        return float(_env(key, str(default)))
    except ValueError:
        return default


def fingerprint(data: bytes) -> str:
    """sha256 prefix used for logging instead of any raw content."""
    return hashlib.sha256(data).hexdigest()[:16]


def active_backend() -> str:
    """Production defaults to dashscope once a key exists; tests (no key) get mock.

    An explicit ``TRANSCRIBE_BACKEND=mock`` always wins so local/dev runs stay
    offline even when a key is exported.
    """
    if _env("TRANSCRIBE_BACKEND", "").lower() == MOCK:
        return MOCK
    if _env("DASHSCOPE_API_KEY"):
        return DASHSCOPE
    return MOCK


def build_markdown(title: str, body: str) -> str:
    """Canonical Markdown shape shared by every backend."""
    title = (title or "Untitled").strip() or "Untitled"
    body = (body or "").strip()
    return f"# {title}\n\n{body}\n"


def segment_count(duration_seconds: float) -> int:
    """Number of <=SEGMENT_SECONDS slices ffmpeg will produce (>=1)."""
    if duration_seconds <= 0:
        return 1
    return max(1, math.ceil(duration_seconds / SEGMENT_SECONDS))


# ---------------------------------------------------------------------------
# ffmpeg / ffprobe preprocessing
# ---------------------------------------------------------------------------

def ffmpeg_available() -> bool:
    return bool(shutil.which("ffmpeg")) and bool(shutil.which("ffprobe"))


def _run_cmd(args: list[str]) -> None:
    """Run a preprocess command; nonzero exit or missing binary raises."""
    completed = subprocess.run(  # noqa: S603 - argv list, no shell
        args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False
    )
    if completed.returncode != 0:
        # stderr may embed the input path, never media content; keep it short.
        raise RuntimeError(f"{args[0]} exited {completed.returncode}")


def probe_duration_seconds(content: bytes, filename: str) -> float:
    """Container duration in seconds via ffprobe; 0.0 when it cannot be read."""
    if not shutil.which("ffprobe"):
        return 0.0
    suffix = Path(filename).suffix or ".mp4"
    try:
        with tempfile.TemporaryDirectory(prefix="minna-probe-") as tmp:
            source = Path(tmp) / f"source{suffix}"
            source.write_bytes(content)
            completed = subprocess.run(  # noqa: S603 - argv list, no shell
                ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(source)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
    except OSError:
        return 0.0
    if completed.returncode != 0:
        return 0.0
    try:
        return float(completed.stdout.decode("ascii", errors="replace").strip() or 0)
    except ValueError:
        return 0.0


def _extract_mono_mp3(source: Path, workdir: Path) -> Path:
    """Extract the 16 kHz mono MP3 voice track (drops video, saves memory)."""
    mp3 = workdir / "voice.mp3"
    _run_cmd(["ffmpeg", "-y", "-i", str(source), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "64k", str(mp3)])
    if not mp3.exists() or mp3.stat().st_size == 0:
        raise RuntimeError("ffmpeg produced an empty voice track")
    return mp3


def _segment_audio(mp3: Path, workdir: Path, duration_seconds: float) -> list[Path]:
    """One slice when short; else ``-f segment -segment_time 180`` pieces in order."""
    if duration_seconds <= SEGMENT_SECONDS:
        return [mp3]
    _run_cmd([
        "ffmpeg", "-y", "-i", str(mp3), "-f", "segment",
        "-segment_time", str(SEGMENT_SECONDS), "-c", "copy",
        str(workdir / "seg%03d.mp3"),
    ])
    segments = sorted(workdir.glob("seg*.mp3"))
    if not segments:
        raise RuntimeError("ffmpeg segmenting produced no slices")
    return segments


def _dashscope_error_detail(response: httpx.Response) -> str:
    """Safe provider error summary: status + short code only, never the payload."""
    code = ""
    try:
        code = str(response.json().get("error", {}).get("code", ""))[:60]
    except Exception:
        code = ""
    return f"status={response.status_code} code={code}"


def _chat_completion(payload: dict[str, Any]) -> str:
    """One OpenAI-compatible call to Bailian; returns the assistant text."""
    api_key = _env("DASHSCOPE_API_KEY")
    if not api_key:
        raise RuntimeError("DASHSCOPE_API_KEY missing")
    base_url = (_env("DASHSCOPE_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    # trust_env=False: a local proxy must never hijack this TLS call.
    with httpx.Client(trust_env=False, timeout=_env_float("DASHSCOPE_TIMEOUT", 120.0)) as client:
        response = client.post(f"{base_url}/chat/completions", json=payload, headers=headers)
        if response.status_code >= 400:
            raise RuntimeError(f"dashscope chat failed: {_dashscope_error_detail(response)}")
        data = response.json()
    try:
        return str(data["choices"][0]["message"]["content"]).strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"dashscope unexpected response shape: {exc}") from exc


def _asr_segment(mp3_bytes: bytes) -> str:
    """Transcribe one MP3 slice with ``qwen3-asr-flash``.

    Live contract (provider matrix 2026-12-02, same shape as
    ``domains/voice/service.py:asr_transcribe`` which passes online): the
    ``audio`` value must be a *plain string* data-URL and ``content`` carries
    exactly one part. A ``{"url": ...}`` dict hits a 500 pydantic validation
    error and any extra text part hits 400 "the dedicated task 'asr' does not
    support this input". The title/structure intent therefore lives in the
    follow-up ``qwen-flash`` structuring call, not here.
    """
    if len(mp3_bytes) > MAX_SUBMIT_BYTES:
        raise RuntimeError("segment too large for inline ASR submit")
    data_url = "data:audio/mp3;base64," + base64.b64encode(mp3_bytes).decode("ascii")
    payload = {
        "model": _env("DASHSCOPE_ASR_MODEL") or DEFAULT_ASR_MODEL,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "audio", "audio": data_url},
                ],
            }
        ],
    }
    return _chat_completion(payload)


def _structure_markdown(title: str, transcript: str) -> str:
    """Distill the merged transcript into structured knowledge via ``qwen-flash``."""
    payload = {
        "model": _env("DASHSCOPE_STRUCTURE_MODEL") or DEFAULT_STRUCTURE_MODEL,
        "messages": [
            {"role": "system", "content": STRUCTURE_SYSTEM_PROMPT},
            {"role": "user", "content": transcript[:MAX_SUBMIT_BYTES // 4]},
        ],
    }
    structured = _chat_completion(payload)
    if "## 完整语音转写全文" not in structured:
        # A model that ignored the shape contract must not become the stored
        # knowledge body; treat it as a structuring failure.
        raise RuntimeError("structured markdown missing transcript section")
    return structured


def _fallback_structured_markdown(title: str, transcript: str) -> str:
    """Local four-section assembly used when only the structuring call fails.

    Keeps the real transcript (the expensive part) instead of throwing it away.
    """
    title = (title or "Untitled").strip() or "Untitled"
    return (
        f"# {title}\n\n"
        "## 核心育儿要点\n"
        "- （AI 提炼暂不可用，以下为完整语音转写原文）\n\n"
        "## 实操沟通话术示例\n"
        "- （AI 提炼暂不可用，请阅读完整转写全文）\n\n"
        "## 完整语音转写全文\n"
        f"{transcript}\n"
    )


def _dashscope_pipeline(content: bytes, filename: str, title: str) -> dict[str, Any]:
    """ffmpeg preprocess -> per-segment ASR -> qwen-flash structuring.

    Returns ``{"markdown", "structured", "segments", "duration_seconds",
    "transcript_chars"}`` without ever logging the transcript.
    """
    if not ffmpeg_available():
        raise RuntimeError("ffmpeg/ffprobe not installed")
    suffix = Path(filename).suffix or ".mp4"
    with tempfile.TemporaryDirectory(prefix="minna-asr-") as tmp:
        workdir = Path(tmp)
        source = workdir / f"source{suffix}"
        source.write_bytes(content)
        duration_seconds = probe_duration_seconds(content, filename)
        mp3 = _extract_mono_mp3(source, workdir)
        segments = _segment_audio(mp3, workdir, duration_seconds or float(SEGMENT_SECONDS + 1))
        parts: list[str] = []
        for segment in segments:
            text = _asr_segment(segment.read_bytes())
            if text:
                parts.append(text)
        if not parts:
            raise RuntimeError("asr returned empty transcript")
        transcript = "\n".join(parts).strip()

    markdown = ""
    structured = False
    try:
        markdown = _structure_markdown(title, transcript)
        structured = True
    except Exception as exc:  # noqa: BLE001 - keep the transcript, flag degradation
        logger.warning("structure degraded media=%s reason=%s", fingerprint(content), str(exc)[:120])
        markdown = _fallback_structured_markdown(title, transcript)
    return {
        "markdown": markdown,
        "structured": structured,
        "segments": len(segments),
        "duration_seconds": duration_seconds,
        "transcript_chars": len(transcript),
    }


def _mock_markdown(title: str, asset_type: str, fp: str, hint: str = "") -> str:
    """Deterministic four-section Markdown so previews keep the canonical shape."""
    lines = [
        f"# {title}",
        "",
    ]
    if hint:
        lines += [hint.strip(), ""]
    lines += [
        "## 核心育儿要点",
        "",
        "- 这段素材由 mock 转写后端生成，用于本地联调与回归测试。",
        "- The mock backend keeps the ingest pipeline testable without ASR credits.",
        "",
        "## 实操沟通话术示例",
        "",
        "- 可以对孩子说：我们一起来看看接下来要做什么。",
        "",
        "## 完整语音转写全文",
        "",
        f"(mock transcript · asset_type={asset_type} · media_sha256_16={fp})",
        "",
    ]
    return "\n".join(lines)


def transcribe_media(
    *,
    content: bytes,
    filename: str,
    title: str,
    asset_type: str,
    pipeline: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Return ``{"markdown", "backend", "degraded", "reason"}`` for one media asset.

    ``pipeline`` injects the dashscope leg (tests pass a stub); production uses
    the real ffmpeg + Bailian flow. Any failure degrades to mock, never blocks.
    """
    fp = fingerprint(content)
    started = time.monotonic()
    backend = active_backend()
    if backend == DASHSCOPE:
        try:
            outcome = (pipeline or _dashscope_pipeline)(content, filename, title)
            logger.info(
                "asr ok media=%s backend=dashscope duration_s=%d segments=%d chars=%s ms=%d",
                fp,
                int(outcome.get("duration_seconds") or 0),
                int(outcome.get("segments") or 1),
                outcome.get("transcript_chars", "*"),
                int((time.monotonic() - started) * 1000),
            )
            return {
                "markdown": outcome["markdown"],
                "backend": DASHSCOPE if outcome.get("structured") else f"{DASHSCOPE}+fallback",
                "degraded": not bool(outcome.get("structured")),
                "reason": "" if outcome.get("structured") else "structuring degraded to local template",
            }
        except Exception as exc:  # noqa: BLE001 - degrade, never block the pipeline
            reason = str(exc)[:200]
            logger.warning("asr degraded media=%s reason=%s", fp, reason)
            return {
                "markdown": _mock_markdown(title, asset_type, fp, hint="(degraded: dashscope ASR unavailable)"),
                "backend": MOCK,
                "degraded": True,
                "reason": reason,
            }
    logger.info(
        "asr ok media=%s backend=mock chars=%d ms=%d",
        fp,
        len(content),
        int((time.monotonic() - started) * 1000),
    )
    return {"markdown": _mock_markdown(title, asset_type, fp), "backend": MOCK, "degraded": False, "reason": ""}
