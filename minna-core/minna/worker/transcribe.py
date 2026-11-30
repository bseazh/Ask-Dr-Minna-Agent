"""Audio/video transcription worker (M11, Spec 03).

Dual-mode by design (test discipline 3): OpenViking cannot parse raw audio or
video, so every AV asset must be converted to canonical Markdown first.

- ``TRANSCRIBE_BACKEND=mock`` (default): deterministic Markdown derived from
  the asset metadata. Fully offline, used by all domain tests.
- ``TRANSCRIBE_BACKEND=dashscope``: Bailian (DashScope) recording-file ASR
  via REST (paraformer-v2). Requires ``DASHSCOPE_API_KEY`` and either a
  public ``file_url`` or a successful DashScope side upload. Any failure
  raises :class:`TranscribeUnavailableError` so the caller can fall back to
  the mock backend with a recorded warning instead of breaking the pipeline.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Optional

import httpx

DASHSCOPE_TRANSCRIPTION_ENDPOINT = (
    "https://dashscope.aliyuncs.com/api/v1/services/audio/asr/transcription"
)
DASHSCOPE_UPLOAD_ENDPOINT = "https://dashscope.aliyuncs.com/api/v1/uploads"
DEFAULT_ASR_MODEL = "paraformer-v2"
POLL_INTERVAL_SECONDS = 5.0
POLL_TIMEOUT_SECONDS = 900.0


class TranscribeUnavailableError(RuntimeError):
    """Raised when the configured remote backend cannot be reached."""


@dataclass
class TranscribeResult:
    """Canonical transcription output shared by every backend."""

    markdown: str
    backend: str
    language: str
    warnings: list[str]


def get_backend_name() -> str:
    return os.getenv("TRANSCRIBE_BACKEND", "mock").strip().lower() or "mock"


def _slug(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    return cleaned if cleaned else "untitled"


def transcribe_mock(data: bytes, *, filename: str, title: str) -> TranscribeResult:
    """Deterministic offline transcript so tests never hit the network."""
    import hashlib

    digest = hashlib.sha256(data or filename.encode("utf-8")).hexdigest()[:16]
    safe_title = _slug(title)
    markdown = (
        f"# {safe_title}（转写稿）\n\n"
        f"> 转写引擎：mock · 来源文件：{filename} · sha256:{digest}\n\n"
        "以下是本地模拟转写产生的规范化文稿，用于离线测试与审阅流程演练。\n\n"
        f"本段内容围绕《{safe_title}》展开，覆盖上传素材的核心要点，"
        "供审核人在发布前核对知识边界与表述口径。\n"
    )
    return TranscribeResult(
        markdown=markdown, backend="mock", language="zh", warnings=[]
    )


def _upload_side_file(client: httpx.Client, api_key: str, data: bytes, filename: str) -> str:
    """Upload local bytes to DashScope transient storage and return the file URL."""
    resp = client.post(
        DASHSCOPE_UPLOAD_ENDPOINT,
        headers={"Authorization": f"bearer {api_key}"},
        files={"file": (filename, data)},
        timeout=120,
    )
    resp.raise_for_status()
    payload = resp.json()
    file_url = (
        payload.get("data", {}).get("file_url")
        or payload.get("result", {}).get("file_url")
    )
    if not file_url:
        raise TranscribeUnavailableError(f"dashscope upload returned no file_url: {payload}")
    return file_url


def _poll_task(client: httpx.Client, api_key: str, task_id: str) -> dict:
    import time

    deadline = time.monotonic() + POLL_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        resp = client.get(
            DASHSCOPE_TRANSCRIPTION_ENDPOINT,
            headers={"Authorization": f"bearer {api_key}"},
            params={"task_id": task_id},
            timeout=30,
        )
        resp.raise_for_status()
        task = resp.json().get("output", {})
        status = task.get("task_status")
        if status == "PENDING" or status == "RUNNING":
            time.sleep(POLL_INTERVAL_SECONDS)
            continue
        if status == "SUCCEEDED":
            return task
        raise TranscribeUnavailableError(f"dashscope task {task_id} ended with status={status}")
    raise TranscribeUnavailableError(f"dashscope task {task_id} polling timed out")


def _result_markdown(title: str, task: dict) -> str:
    results = task.get("results", [])
    sentences: list[str] = []
    for item in results:
        transcript = item.get("transcription_url")
        # Sentence-level text lives in the per-result transcript; keep the
        # task-level transcript URL as citation when raw text is absent.
        text = item.get("text") or ""
        if text:
            sentences.append(text)
        elif transcript:
            sentences.append(f"（转写结果见 {transcript}）")
    body = "\n\n".join(sentences) or "（百炼转写未返回文本）"
    return f"# {_slug(title)}（转写稿）\n\n{body}\n"


def transcribe_dashscope(
    data: bytes,
    *,
    filename: str,
    title: str,
    file_url: Optional[str] = None,
) -> TranscribeResult:
    """Bailian recording-file ASR; network errors surface as TranscribeUnavailableError."""
    api_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    if not api_key:
        raise TranscribeUnavailableError("DASHSCOPE_API_KEY is not configured")
    model = os.getenv("TRANSCRIBE_MODEL", DEFAULT_ASR_MODEL).strip() or DEFAULT_ASR_MODEL
    with httpx.Client(trust_env=False, timeout=30) as client:
        url = file_url or _upload_side_file(client, api_key, data, filename)
        resp = client.post(
            DASHSCOPE_TRANSCRIPTION_ENDPOINT,
            headers={
                "Authorization": f"bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "input": {"file_urls": [url]},
                "parameters": {
                    "language_hints": [os.getenv("TRANSCRIBE_LANGUAGE", "zh") or "zh"],
                },
            },
            timeout=60,
        )
        resp.raise_for_status()
        task_id = resp.json().get("output", {}).get("task_id")
        if not task_id:
            raise TranscribeUnavailableError("dashscope returned no task_id")
        task = _poll_task(client, api_key, task_id)
    return TranscribeResult(
        markdown=_result_markdown(title, task),
        backend="dashscope",
        language=os.getenv("TRANSCRIBE_LANGUAGE", "zh") or "zh",
        warnings=[],
    )


def transcribe(
    data: bytes,
    *,
    filename: str,
    title: str,
    file_url: Optional[str] = None,
) -> TranscribeResult:
    """Entry point: honour TRANSCRIBE_BACKEND and degrade to mock on failure.

    Returns the mock result with a warning appended when the remote backend
    is unavailable, so the pipeline stays testable without external services.
    """
    backend = get_backend_name()
    if backend == "dashscope":
        try:
            return transcribe_dashscope(data, filename=filename, title=title, file_url=file_url)
        except (TranscribeUnavailableError, httpx.HTTPError) as exc:
            fallback = transcribe_mock(data, filename=filename, title=title)
            fallback.warnings.append(f"dashscope unavailable, degraded to mock: {exc}")
            return fallback
    return transcribe_mock(data, filename=filename, title=title)
