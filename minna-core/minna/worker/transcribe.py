"""Audio/video -> canonical Markdown transcription worker (Spec 03 redline #5).

OpenViking cannot parse media directly, so every audio/video asset is
transcribed first. Backends (``TRANSCRIBE_BACKEND``):

- ``mock``       (default) deterministic Markdown so tests/dev run offline.
- ``dashscope``  Alibaba Bailian ASR via the OpenAI-compatible endpoint using
  ``DASHSCOPE_API_KEY`` / ``DASHSCOPE_BASE_URL``.

Any provider failure degrades to the mock backend and flags ``degraded=True``
instead of blocking the ingest pipeline. Privacy: logs carry only the sha256
fingerprint of the media, never its content.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
from typing import Any

import httpx

logger = logging.getLogger("minna.worker.transcribe")

MOCK = "mock"
DASHSCOPE = "dashscope"

# Bailian multi-modal ASR model served through the compatible-mode endpoint.
DEFAULT_ASR_MODEL = "qwen2-audio-instruct"
DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
MAX_SUBMIT_BYTES = 25 * 1024 * 1024  # hard stop before we even try a huge payload

_PROMPT = (
    "Transcribe the audio into clean Markdown. Use '# title' for the topic and "
    "short paragraphs. Keep the original language. Do not add commentary."
)


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def fingerprint(data: bytes) -> str:
    """sha256 prefix used for logging instead of any raw content."""
    return hashlib.sha256(data).hexdigest()[:16]


def active_backend() -> str:
    return DASHSCOPE if _env("TRANSCRIBE_BACKEND", MOCK).lower() == DASHSCOPE else MOCK


def build_markdown(title: str, body: str) -> str:
    """Canonical Markdown shape shared by every backend."""
    title = (title or "Untitled").strip() or "Untitled"
    body = (body or "").strip()
    return f"# {title}\n\n{body}\n"


def _mock_markdown(title: str, asset_type: str, fp: str, hint: str = "") -> str:
    lines = [
        f"# {title}",
        "",
        f"(mock transcript · asset_type={asset_type} · media_sha256_16={fp})",
        "",
    ]
    if hint:
        lines.append(hint.strip())
        lines.append("")
    lines += [
        "## Key points",
        "",
        "- 这段素材由 mock 转写后端生成，用于本地联调与回归测试。",
        "- The mock backend keeps the ingest pipeline testable without ASR credits.",
        "",
    ]
    return "\n".join(lines)


def _dashscope_error_detail(response: httpx.Response) -> str:
    """Safe provider error summary: status + short code only, never the payload."""
    code = ""
    try:
        code = str(response.json().get("error", {}).get("code", ""))[:60]
    except Exception:
        code = ""
    return f"status={response.status_code} code={code}"


def _transcribe_with_dashscope(content: bytes, fmt: str) -> str:
    """Submit the media inline (base64) to Bailian ASR and return the raw text."""
    api_key = _env("DASHSCOPE_API_KEY")
    if not api_key:
        raise RuntimeError("DASHSCOPE_API_KEY missing")
    if len(content) > MAX_SUBMIT_BYTES:
        raise RuntimeError("media too large for inline ASR submit")
    base_url = (_env("DASHSCOPE_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
    model = _env("DASHSCOPE_ASR_MODEL") or DEFAULT_ASR_MODEL
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "input_audio", "input_audio": {"data": base64.b64encode(content).decode("ascii"), "format": fmt}},
                    {"type": "text", "text": _PROMPT},
                ],
            }
        ],
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    # trust_env=False: a local proxy must never hijack this TLS call.
    with httpx.Client(trust_env=False, timeout=_env_float("DASHSCOPE_TIMEOUT", 60.0)) as client:
        response = client.post(f"{base_url}/chat/completions", json=payload, headers=headers)
        if response.status_code >= 400:
            raise RuntimeError(f"dashscope asr failed: {_dashscope_error_detail(response)}")
        data = response.json()
    try:
        return str(data["choices"][0]["message"]["content"]).strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"dashscope asr unexpected response shape: {exc}") from exc


def _env_float(key: str, default: float) -> float:
    try:
        return float(_env(key, str(default)))
    except ValueError:
        return default


def _audio_format(filename: str) -> str:
    suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else "mp3"
    return suffix[:8] or "mp3"


def transcribe_media(*, content: bytes, filename: str, title: str, asset_type: str) -> dict[str, Any]:
    """Return ``{"markdown", "backend", "degraded", "reason"}`` for one media asset."""
    fp = fingerprint(content)
    backend = active_backend()
    if backend == DASHSCOPE:
        try:
            text = _transcribe_with_dashscope(content, _audio_format(filename))
            if text:
                logger.info("asr ok media=%s backend=dashscope", fp)
                return {"markdown": build_markdown(title, text), "backend": DASHSCOPE, "degraded": False, "reason": ""}
        except Exception as exc:  # noqa: BLE001 - degrade, never block the pipeline
            reason = str(exc)[:200]
            logger.warning("asr degraded media=%s reason=%s", fp, reason)
            return {
                "markdown": _mock_markdown(title, asset_type, fp, hint="(degraded: dashscope ASR unavailable)"),
                "backend": MOCK,
                "degraded": True,
                "reason": reason,
            }
    logger.info("asr ok media=%s backend=mock", fp)
    return {"markdown": _mock_markdown(title, asset_type, fp), "backend": MOCK, "degraded": False, "reason": ""}
