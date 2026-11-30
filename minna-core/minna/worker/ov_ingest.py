"""OpenViking ingest worker (Spec 03 Step 3): two-step upload + poll with fallback.

Flow per asset: ``POST /resources/temp_upload`` -> ``POST /resources`` ->
``GET /tasks/{id}`` until terminal. ``KB_FALLBACK_MODE`` controls what happens
when the cloud space is unreachable, unconfigured or out of quota (HTTP 402):

- ``local``      (default) store nothing remotely, point the URI at
  ``local://kb/<version_id>`` and keep the pipeline green.
- ``selfhosted`` try the cloud space, then ``OPENVIKING_SELFHOST_BASE``, then local.
- ``strict``     no fallback: the version is marked ``failed`` and the job fails.

Privacy: logs carry only sha256 fingerprints (16 hex chars) of payloads and
identifiers, never the content itself.
"""
from __future__ import annotations

import hashlib
import io
import logging
import os
import time
from typing import Any

import httpx

from minna.domains.knowledge import service
from minna.domains.knowledge.schemas import MEDIA_ASSET_TYPES, MAX_PREVIEW_CHARS, TEXT_SUFFIXES
from minna.shared.contracts import PublishStatus, hash_text
from minna.worker import transcribe as transcriber

logger = logging.getLogger("minna.worker.ov_ingest")

MODE_LOCAL = "local"
MODE_SELFHOSTED = "selfhosted"
MODE_STRICT = "strict"
MODE_CLOUD = "cloud"

TEMP_UPLOAD_PATH = "/api/v1/resources/temp_upload"
RESOURCES_PATH = "/api/v1/resources"
TASKS_PATH = "/api/v1/tasks"

POLL_ATTEMPTS = 3
POLL_INTERVAL_SECONDS = 2.0
SUBMIT_TIMEOUT = 30.0


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def fallback_mode() -> str:
    mode = _env("KB_FALLBACK_MODE", MODE_LOCAL).lower()
    return mode if mode in (MODE_LOCAL, MODE_SELFHOSTED, MODE_STRICT) else MODE_LOCAL


def _credentials() -> tuple[str, str]:
    """Cloud space base + space API key (private-workspace/openviking-cloud.env)."""
    return _env("OPENVIKING_CLOUD_API_BASE"), _env("OPENVIKING_CLOUD_SPACE_API_KEY")


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()[:16]


def _mime_for(filename: str) -> str:
    lowered = filename.lower()
    if lowered.endswith(".pdf"):
        return "application/pdf"
    if lowered.endswith((".docx", ".doc")):
        return "application/msword"
    if lowered.endswith((".mp3", ".wav", ".m4a", ".aac")):
        return "audio/mpeg"
    if lowered.endswith((".mp4", ".mov")):
        return "video/mp4"
    return "application/octet-stream"


# ---------------------------------------------------------------------------
# Cloud client
# ---------------------------------------------------------------------------

def _submit_two_step(base: str, api_key: str, filename: str, content: bytes) -> dict[str, Any]:
    """temp_upload -> create resource; returns the raw provider result dict."""
    fp = _digest(content)
    headers = {"Authorization": f"Bearer {api_key}"}
    with httpx.Client(trust_env=False, timeout=SUBMIT_TIMEOUT) as client:
        upload = client.post(
            f"{base}{TEMP_UPLOAD_PATH}",
            headers=headers,
            files={"file": (filename, io.BytesIO(content), _mime_for(filename))},
        )
        if upload.status_code >= 400:
            raise RuntimeError(f"ov temp_upload failed: status={upload.status_code} fp={fp}")
        temp_file_id = str((upload.json().get("result") or {}).get("temp_file_id") or "")
        if not temp_file_id:
            raise RuntimeError(f"ov temp_upload missing temp_file_id fp={fp}")

        create = client.post(
            f"{base}{RESOURCES_PATH}",
            headers={**headers, "Content-Type": "application/json"},
            json={"temp_file_id": temp_file_id},
        )
    if create.status_code >= 400:
        # 402 (quota/credits exhausted) and every other >=400 lands here.
        raise RuntimeError(f"ov resource create failed: status={create.status_code} fp={fp}")
    result = create.json().get("result") or {}
    logger.info("ov submitted fp=%s task=%s", fp, hash_text(str(result.get("task_id") or "")))
    return result


def _poll_task(base: str, api_key: str, task_id: str) -> str:
    """Best-effort short poll; returns terminal status or ``timeout``."""
    with httpx.Client(trust_env=False, timeout=SUBMIT_TIMEOUT) as client:
        for _ in range(POLL_ATTEMPTS):
            time.sleep(POLL_INTERVAL_SECONDS)
            response = client.get(f"{base}{TASKS_PATH}/{task_id}", headers={"Authorization": f"Bearer {api_key}"})
            if response.status_code >= 400:
                return "poll_error"
            status = str((response.json().get("result") or {}).get("status") or "")
            if status in ("completed", "failed"):
                return status
    return "timeout"


def upload_resource(*, filename: str, content: bytes, version_id: str) -> dict[str, Any]:
    """Upload one asset to OpenViking, applying the fallback policy on failure."""
    mode = fallback_mode()
    base, api_key = _credentials()
    attempts: list[str] = []

    targets: list[tuple[str, str, str]] = []
    if base and api_key:
        targets.append((base, api_key, MODE_CLOUD))
    if mode == MODE_SELFHOSTED and _env("OPENVIKING_SELFHOST_BASE"):
        targets.append((_env("OPENVIKING_SELFHOST_BASE"), _env("OPENVIKING_SELFHOST_KEY"), MODE_SELFHOSTED))

    for candidate_base, candidate_key, label in targets:
        try:
            result = _submit_two_step(candidate_base, candidate_key, filename, content)
        except Exception as exc:  # noqa: BLE001 - provider errors must not kill the job
            reason = str(exc)[:160]
            attempts.append(f"{label}:{reason}")
            logger.warning("ov ingest failed fp=%s target=%s via=%s", _digest(content), hash_text(version_id), label)
            continue
        task_id = str(result.get("task_id") or "")
        uri = str(result.get("root_uri") or "")
        if task_id:
            logger.info("ov task fp=%s status=%s", _digest(content), _poll_task(candidate_base, candidate_key, task_id))
        if not uri:
            uri = f"viking://kb/{hash_text(version_id)}"
        return {"uri": uri, "mode": label, "degraded": False, "reason": "", "attempts": attempts}

    if mode == MODE_STRICT:
        detail = "; ".join(attempts) or "no OpenViking credentials configured"
        raise RuntimeError(f"ov ingest strict failure: {detail}")

    # local / selfhosted last resort: keep the pipeline alive, flag degraded.
    reason = "; ".join(attempts) or "OpenViking credentials not configured"
    logger.warning("ov ingest degraded target=%s reason=%s", hash_text(version_id), reason[:120])
    return {
        "uri": f"local://kb/{version_id}",
        "mode": MODE_LOCAL,
        "degraded": True,
        "reason": reason[:200],
        "attempts": attempts,
    }


def remove_resource(*, uri: str, version_id: str) -> dict[str, Any]:
    """Best-effort remote delete after an unpublish (whitelist is already updated)."""
    if not uri or uri.startswith("local://"):
        logger.info("ov delete skipped local target=%s", hash_text(version_id))
        return {"mode": MODE_LOCAL, "deleted": False, "audited": True, "reason": "local fallback uri"}
    base, api_key = _credentials()
    if not base or not api_key:
        return {
            "mode": MODE_CLOUD,
            "deleted": False,
            "audited": True,
            "reason": "OpenViking credentials not configured",
        }
    try:
        with httpx.Client(trust_env=False, timeout=SUBMIT_TIMEOUT) as client:
            response = client.delete(f"{base}{RESOURCES_PATH}/{hash_text(uri)}", headers={"Authorization": f"Bearer {api_key}"})
        if response.status_code >= 400:
            return {"mode": MODE_CLOUD, "deleted": False, "audited": True, "reason": f"status={response.status_code}"}
        return {"mode": MODE_CLOUD, "deleted": True, "audited": True, "reason": ""}
    except Exception as exc:  # noqa: BLE001 - unpublish must never roll back
        return {"mode": MODE_CLOUD, "deleted": False, "audited": True, "reason": str(exc)[:160]}


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

def _display_title(version: dict[str, Any]) -> str:
    """Asset title first, falling back to the original filename."""
    return (
        version.get("title")
        or version.get("source_filename")
        or version.get("id")
        or "Untitled"
    ).strip() or "Untitled"


def _build_preview(version: dict[str, Any], content: bytes | None) -> dict[str, Any]:
    """Transcribe media / decode text, returning markdown plus worker metadata."""
    asset_type = version.get("asset_type") or "pdf"
    filename = version.get("source_filename") or f"{version['id']}.{asset_type}"
    title = _display_title(version)

    if content is not None and filename.lower().endswith(TEXT_SUFFIXES):
        text = content.decode("utf-8", errors="replace")[:MAX_PREVIEW_CHARS]
        return {"markdown": transcriber.build_markdown(title, text), "backend": "plaintext", "degraded": False, "reason": ""}
    if content is not None and asset_type in MEDIA_ASSET_TYPES:
        return transcriber.transcribe_media(
            content=content, filename=filename, title=title, asset_type=asset_type
        )
    placeholder = (
        f"# {title}\n\n(provider-side parse pending: local text extraction not applicable)"
    )
    return {"markdown": placeholder, "backend": "deferred", "degraded": False, "reason": ""}


def ingest_version(version_id: str, *, worker_id: str = "worker") -> dict[str, Any]:
    """Run the ingest leg for one version and move it to ``pending_review``."""
    version = service.get_version(version_id)
    if version is None:
        raise RuntimeError(f"version not found: {hash_text(version_id)}")
    if version.get("parse_status") == service.READY and version.get("ov_resource_uri"):
        return {"version_id": version_id, "skipped": True, "parse_status": version["parse_status"]}

    content: bytes | None = None
    if version.get("storage_key"):
        try:
            from minna.db.adapters import get_storage

            content = get_storage().open(version["storage_key"])
        except Exception as exc:  # noqa: BLE001 - missing object degrades, pipeline survives
            logger.warning("storage open failed target=%s reason=%s", hash_text(version_id), str(exc)[:120])
            content = None

    preview = _build_preview(version, content)
    payload = content if content is not None else preview["markdown"].encode("utf-8")
    try:
        upload = upload_resource(
            filename=version.get("source_filename") or f"{version_id}.md",
            content=payload,
            version_id=version_id,
        )
    except Exception:
        # strict mode: mark the version failed so the backoffice shows a red state.
        service.update_version(version_id, parse_status=service.FAILED)
        service.record_audit(
            action="knowledge_ingest_failed",
            actor_id=worker_id,
            target_type="knowledge_version",
            target_id=hash_text(version_id),
            detail={"fallback_mode": fallback_mode()},
            school_id=version.get("school_id"),
        )
        raise

    service.update_version(
        version_id,
        extracted_preview=preview["markdown"],
        ov_resource_uri=upload["uri"],
        parse_status=service.READY,
        publish_status=PublishStatus.PENDING_REVIEW.value,
    )
    service.record_audit(
        action="knowledge_ingested",
        actor_id=worker_id,
        target_type="knowledge_version",
        target_id=hash_text(version_id),
        detail={
            "transcribe_backend": preview["backend"],
            "degraded": bool(preview["degraded"]),
            "ov_mode": upload["mode"],
            "ov_uri_fp": hash_text(upload["uri"]),
            "payload_fp": _digest(payload),
        },
        school_id=version.get("school_id"),
    )
    return {
        "version_id": version_id,
        "skipped": False,
        "parse_status": service.READY,
        "ov_resource_uri": upload["uri"],
        "ov_mode": upload["mode"],
        "ov_degraded": upload["degraded"],
        "transcribe_backend": preview["backend"],
        "transcribe_degraded": bool(preview["degraded"]),
        "degraded_reason": preview["reason"] or upload["reason"],
    }
