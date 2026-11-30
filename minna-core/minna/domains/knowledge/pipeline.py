"""Knowledge pipeline: transcribe -> parse -> OpenViking -> pending_review.

Implements the Spec 03 state machine::

    draft -> (transcribing for AV) -> parsing -> pending_review
          -> published / rejected ; published -> unpublished

``KNOWLEDGE_PIPELINE_MODE=inline`` (default) advances the pipeline inside the
upload request so domain tests stay synchronous and fast; ``queued`` only
enqueues jobs on :class:`minna.worker.ov_ingest.LocalJobQueue` for an explicit
worker drain (the PostgreSQL ``job_queue`` will replace it in later waves).
"""
from __future__ import annotations

import os
import re
from typing import Any, Optional

from minna.domains.knowledge import storage
from minna.shared.store import StateStore, new_id
from minna.worker import ov_ingest, transcribe

# PublishStatus in shared contracts predates Wave 1; the transcribing state is
# knowledge-domain specific, so it lives here instead of the shared enum.
TRANSCRIBING = "transcribing"

AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".aac", ".ogg"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm"}
DOC_EXTENSIONS = {".pdf", ".docx", ".doc", ".md", ".txt", ".csv"}
SUPPORTED_EXTENSIONS = AUDIO_EXTENSIONS | VIDEO_EXTENSIONS | DOC_EXTENSIONS


def get_pipeline_mode() -> str:
    return os.getenv("KNOWLEDGE_PIPELINE_MODE", "inline").strip().lower() or "inline"


def detect_asset_type(filename: str) -> Optional[str]:
    """Map an upload filename to pdf / docx / audio / video / tool."""
    suffix = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if suffix == ".pdf":
        return "pdf"
    if suffix in {".docx", ".doc"}:
        return "docx"
    if suffix in AUDIO_EXTENSIONS:
        return "audio"
    if suffix in VIDEO_EXTENSIONS:
        return "video"
    if suffix in {".md", ".txt", ".csv"}:
        return "tool"
    return None


def is_audio_video(asset_type: str) -> bool:
    return asset_type in ("audio", "video")


def slugify(title: str, asset_id: str, version_no: int) -> str:
    """Stable OpenViking slug: ascii-safe + ids so URIs never collide."""
    ascii_part = re.sub(r"[^A-Za-z0-9]+", "-", title.encode("ascii", "ignore").decode()).strip("-")
    return f"{asset_id}/v{version_no}-{ascii_part.lower() or 'doc'}"


def extract_preview(filename: str, data: bytes, *, title: str, transcribed: Optional[str]) -> str:
    """Canonical Markdown preview. AV assets reuse the transcript verbatim;
    text files decode directly; binary docs get a provenance placeholder that
    the real OpenViking parse will replace in cloud mode."""
    if transcribed is not None:
        return transcribed
    suffix = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if suffix in {".md", ".txt", ".csv"}:
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            pass
    return (
        f"# {title}\n\n"
        f"> 本地解析为占位预览（{filename}，{len(data)} bytes）；"
        "正式版正文由 OpenViking 云端解析产出后同步回填。\n"
    )


def run_pipeline(store: StateStore, version_id: str) -> dict[str, Any]:
    """Advance one version through transcribe/parse/ingest to pending_review.

    Returns ``{status, warnings, ov_resource_uri}``. Never raises: failures are
    recorded on the version and surface through the review UI instead.
    """
    version = store.knowledge_versions[version_id]
    asset = store.knowledge_assets[version["asset_id"]]
    warnings: list[str] = list(version.get("pipeline_warnings", []))

    raw = storage.load_object(version["storage_key"])
    data = raw if raw is not None else b""

    if version["parse_status"] == TRANSCRIBING:
        result = transcribe.transcribe(
            data,
            filename=version["original_filename"],
            title=asset["title"],
            file_url=version.get("source_file_url"),
        )
        warnings.extend(result.warnings)
        version["transcript_backend"] = result.backend
        version["transcribed_markdown"] = result.markdown
        version["parse_status"] = "parsing"

    if version["parse_status"] == "parsing":
        preview = extract_preview(
            version["original_filename"],
            data,
            title=asset["title"],
            transcribed=version.get("transcribed_markdown"),
        )
        version["extracted_preview"] = preview
        ingest = ov_ingest.ingest_markdown(
            title=asset["title"],
            markdown=preview,
            slug=version["ov_slug"],
        )
        warnings.extend(ingest.warnings)
        version["ov_resource_uri"] = ingest.uri
        version["ov_task_status"] = ingest.task_status
        version["ov_backend"] = ingest.backend
        version["parse_status"] = "ready"
        version["publish_status"] = "pending_review"

    version["pipeline_warnings"] = warnings
    return {
        "status": version["publish_status"],
        "warnings": warnings,
        "ov_resource_uri": version.get("ov_resource_uri"),
    }
