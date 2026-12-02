"""OpenViking ingest worker (Spec 03 Step 3): two-step upload + poll with fallback.

Flow per asset: ``POST /resources/temp_upload`` -> ``POST /resources`` ->
``GET /tasks/{id}`` until terminal. ``KB_FALLBACK_MODE`` controls what happens
when the cloud space is unreachable, unconfigured or out of quota (HTTP 402):

- ``local``      (default) store nothing remotely, point the URI at
  ``local://kb/<version_id>`` and keep the pipeline green.
- ``selfhosted`` try the self-hosted OpenViking first (Spec 13: never burn a
  timeout on the known-402 cloud before the local :1933), then the cloud space,
  then local — and a degraded local URI is always flagged, never faked.
- ``strict``     no fallback: the version is marked ``failed`` and the job fails.

Self-host base resolution (Spec 13 gap 1): ``OPENVIKING_SELFHOST_API_BASE`` and
the legacy ``OPENVIKING_SELFHOST_BASE`` are both accepted; when the mode is
``selfhosted`` and neither is set, ``http://127.0.0.1:1933`` is assumed.

Privacy: logs carry only sha256 fingerprints (16 hex chars) of payloads and
identifiers, never the content itself.
"""
from __future__ import annotations

import hashlib
import importlib
import io
import logging
import os
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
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
# Spec 15 fix: the online OpenViking instance has no DELETE on /api/v1/resources
# (405/404) but exposes the resources namespace over WebDAV — the same storage
# plane temp_upload writes into. DELETE there returns 204 (404 = already gone).
WEBDAV_RESOURCES_PATH = "/webdav/resources"

SELFHOST_DEFAULT_BASE = "http://127.0.0.1:1933"

POLL_INTERVAL_SECONDS = 2.0
POLL_MAX_SECONDS = 15.0  # Spec 13: ingest parsing may take a while; poll up to 15s.
SUBMIT_TIMEOUT = 30.0


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def fallback_mode() -> str:
    mode = _env("KB_FALLBACK_MODE", MODE_LOCAL).lower()
    return mode if mode in (MODE_LOCAL, MODE_SELFHOSTED, MODE_STRICT) else MODE_LOCAL


def selfhost_base() -> str:
    """Unified self-host base (Spec 13: API_BASE first, legacy BASE second).

    Both names exist in the wild (brain reads API_BASE, the old worker read
    BASE) — the mismatch silently degraded every upload to ``local://``. When
    the mode is ``selfhosted`` and neither variable is set, default to the
    well-known local :1933 instead of disabling the self-host leg.
    """
    base = _env("OPENVIKING_SELFHOST_API_BASE") or _env("OPENVIKING_SELFHOST_BASE")
    if base:
        return base.rstrip("/")
    if fallback_mode() == MODE_SELFHOSTED:
        return SELFHOST_DEFAULT_BASE
    return ""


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
# Cloud / self-host client
# ---------------------------------------------------------------------------

def _auth_headers(api_key: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    """Bearer header only when a key exists (self-host :1933 runs key-less)."""
    headers = dict(extra or {})
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    return headers


def _submit_two_step(base: str, api_key: str, filename: str, content: bytes) -> dict[str, Any]:
    """temp_upload -> create resource; returns the raw provider result dict."""
    fp = _digest(content)
    headers = _auth_headers(api_key)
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
    """Best-effort bounded poll (<= POLL_MAX_SECONDS); terminal status or ``timeout``."""
    deadline = time.monotonic() + POLL_MAX_SECONDS
    with httpx.Client(trust_env=False, timeout=SUBMIT_TIMEOUT) as client:
        while time.monotonic() < deadline:
            time.sleep(POLL_INTERVAL_SECONDS)
            response = client.get(f"{base}{TASKS_PATH}/{task_id}", headers=_auth_headers(api_key))
            if response.status_code >= 400:
                return "poll_error"
            status = str((response.json().get("result") or {}).get("status") or "")
            if status in ("completed", "failed"):
                return status
    return "timeout"


def upload_resource(*, filename: str, content: bytes, version_id: str) -> dict[str, Any]:
    """Upload one asset to OpenViking, applying the fallback policy on failure.

    ``selfhosted`` mode puts the self-host leg first (Spec 13: the cloud space
    is known to 402 — never spend the submit timeout on it before :1933).
    """
    mode = fallback_mode()
    base, api_key = _credentials()
    attempts: list[str] = []

    targets: list[tuple[str, str, str]] = []
    if mode == MODE_SELFHOSTED:
        sh_base = selfhost_base()
        if sh_base:
            targets.append((sh_base, _env("OPENVIKING_SELFHOST_KEY"), MODE_SELFHOSTED))
    if base and api_key:
        targets.append((base, api_key, MODE_CLOUD))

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


def _webdav_resources_path(uri: str) -> str:
    """Map a ``viking://resources/<path>`` URI onto ``/webdav/resources/<path>``.

    WebDAV only exposes the resources namespace; URIs from other namespaces
    (e.g. legacy ``viking://kb/<hash>``) return "" and fall through to the
    legacy API delete.
    """
    if not uri.startswith("viking://"):
        return ""
    rest = uri[len("viking://"):]
    namespace, _, path = rest.partition("/")
    if namespace != "resources" or not path:
        return ""
    return f"{WEBDAV_RESOURCES_PATH}/{path}"


def _webdav_delete(base: str, api_key: str, uri: str) -> tuple[bool, str]:
    """One WebDAV DELETE against the resources storage plane.

    204/200 = deleted; 404 = the target is already gone, which satisfies the
    no-orphan goal, so it counts as success (idempotent retries stay green).
    """
    dav_path = _webdav_resources_path(uri)
    if not dav_path:
        return False, "uri not in webdav resources namespace"
    headers = _auth_headers(api_key)
    if api_key.strip():
        # WebDAV authenticates via X-API-Key (docs: all methods except OPTIONS).
        headers["X-API-Key"] = api_key.strip()
    try:
        with httpx.Client(trust_env=False, timeout=SUBMIT_TIMEOUT) as client:
            response = client.delete(f"{base}{dav_path}", headers=headers)
    except Exception as exc:  # noqa: BLE001 - caller keeps trying other targets
        return False, f"webdav:{str(exc)[:100]}"
    if response.status_code in (200, 204):
        return True, ""
    if response.status_code == 404:
        return True, "already gone"
    return False, f"webdav:status={response.status_code}"


def remove_resource(*, uri: str, version_id: str) -> dict[str, Any]:
    """Best-effort remote delete after an unpublish (whitelist is already updated).

    Capability probe order per configured remote (Spec 15 fix): WebDAV DELETE
    first — the online instance rejects DELETE /api/v1/resources with
    405/404, but its WebDAV plane (same storage temp_upload writes) accepts
    DELETE and returns 204. The legacy API delete stays as the fallback for
    older instances and non-resources namespaces. Cloud is tried before the
    self-host so a viking:// URI is removed wherever it was created.
    """
    if not uri or uri.startswith("local://"):
        logger.info("ov delete skipped local target=%s", hash_text(version_id))
        return {"mode": MODE_LOCAL, "deleted": False, "audited": True, "reason": "local fallback uri"}
    base, api_key = _credentials()
    targets: list[tuple[str, str, str]] = []
    if base and api_key:
        targets.append((base, api_key, MODE_CLOUD))
    sh_base = selfhost_base()
    if sh_base:
        targets.append((sh_base, _env("OPENVIKING_SELFHOST_KEY"), MODE_SELFHOSTED))
    if not targets:
        return {
            "mode": MODE_CLOUD,
            "deleted": False,
            "audited": True,
            "reason": "OpenViking credentials not configured",
        }
    reasons: list[str] = []
    for candidate_base, candidate_key, label in targets:
        deleted, webdav_reason = _webdav_delete(candidate_base, candidate_key, uri)
        if deleted:
            if webdav_reason:
                logger.info("ov delete gone target=%s via=webdav", hash_text(version_id))
            return {"mode": label, "deleted": True, "audited": True, "reason": webdav_reason}
        if webdav_reason != "uri not in webdav resources namespace":
            reasons.append(f"{label}:{webdav_reason}")
        try:
            with httpx.Client(trust_env=False, timeout=SUBMIT_TIMEOUT) as client:
                if label == MODE_SELFHOSTED:
                    # Legacy 0.5.x shape: DELETE /api/v1/resources?uri=...&recursive=true
                    response = client.delete(
                        f"{candidate_base}{RESOURCES_PATH}",
                        params={"uri": uri, "recursive": "true"},
                        headers=_auth_headers(candidate_key),
                    )
                else:
                    response = client.delete(
                        f"{candidate_base}{RESOURCES_PATH}/{hash_text(uri)}", headers=_auth_headers(candidate_key)
                    )
            if response.status_code < 400:
                return {"mode": label, "deleted": True, "audited": True, "reason": ""}
            reasons.append(f"{label}:api_status={response.status_code}")
        except Exception as exc:  # noqa: BLE001 - unpublish must never roll back
            reasons.append(f"{label}:{str(exc)[:120]}")
    return {"mode": MODE_CLOUD, "deleted": False, "audited": True, "reason": "; ".join(reasons)[:160]}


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


_DOCX_WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _extract_docx_text(content: bytes, max_chars: int) -> str:
    """Extract paragraph text from a .docx via stdlib zipfile + ElementTree.

    Only ``word/document.xml`` is read (``w:p`` paragraphs joined with
    newlines), so no extra dependency is introduced.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            xml_bytes = archive.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError):
        return ""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return ""
    paragraph_texts: list[str] = []
    for paragraph in root.iter(f"{{{_DOCX_WORD_NS}}}p"):
        text = "".join(node.text or "" for node in paragraph.iter(f"{{{_DOCX_WORD_NS}}}t"))
        if text.strip():
            paragraph_texts.append(text.strip())
    return "\n".join(paragraph_texts)[:max_chars]


def _extract_pdf_text(content: bytes, max_chars: int) -> str:
    """Extract PDF text with pypdf/pdfplumber when available; empty when not."""
    for module_name in ("pypdf", "pdfplumber"):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        try:
            if module_name == "pypdf":
                reader = module.PdfReader(io.BytesIO(content))
                text = "\n".join((page.extract_text() or "") for page in reader.pages)
            else:
                with module.open(io.BytesIO(content)) as pdf:  # type: ignore[attr-defined]
                    text = "\n".join((page.extract_text() or "") for page in pdf.pages)
        except Exception:  # noqa: BLE001 - a broken page must not kill ingest
            continue
        if text.strip():
            return text[:max_chars]
    return ""


def _build_preview(version: dict[str, Any], content: bytes | None) -> dict[str, Any]:
    """Transcribe media / decode text / unpack docx-pdf, returning real markdown.

    Spec 13: previews must carry a real readable summary — the old dead
    "(provider-side parse pending)" placeholder is reserved for the truly
    unextractable case and then clearly says OpenViking owns the parsing.
    """
    asset_type = version.get("asset_type") or "pdf"
    filename = version.get("source_filename") or f"{version['id']}.{asset_type}"
    title = _display_title(version)

    if content is not None and filename.lower().endswith(TEXT_SUFFIXES):
        text = content.decode("utf-8", errors="replace")[:MAX_PREVIEW_CHARS]
        return {"markdown": transcriber.build_markdown(title, text), "backend": "plaintext", "degraded": False, "reason": ""}
    if content is not None and filename.lower().endswith(".docx"):
        text = _extract_docx_text(content, MAX_PREVIEW_CHARS)
        if text.strip():
            return {"markdown": transcriber.build_markdown(title, text), "backend": "docx", "degraded": False, "reason": ""}
    if content is not None and filename.lower().endswith(".pdf"):
        text = _extract_pdf_text(content, MAX_PREVIEW_CHARS)
        if text.strip():
            return {"markdown": transcriber.build_markdown(title, text), "backend": "pdf", "degraded": False, "reason": ""}
        return {
            "markdown": f"# {title}\n\n(本 PDF 未提取到可读文本层，正文解析已交由 OpenViking 完成)",
            "backend": "pdf_deferred",
            "degraded": False,
            "reason": "pdf text layer empty; OpenViking owns parsing",
        }
    if content is not None and asset_type in MEDIA_ASSET_TYPES:
        return transcriber.transcribe_media(
            content=content, filename=filename, title=title, asset_type=asset_type
        )
    return {
        "markdown": f"# {title}\n\n(本地无法预览该格式，正文解析已交由 OpenViking 完成)",
        "backend": "deferred",
        "degraded": False,
        "reason": "no local extractor for this format",
    }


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
    asset_type = version.get("asset_type") or ""
    if asset_type in MEDIA_ASSET_TYPES:
        # Spec 15 T1.1: OpenViking only parses documents — submit the structured
        # transcription Markdown as ``<stem>.md``; storage_key above keeps the
        # original audio/video playable from the backoffice/parent pages.
        payload = preview["markdown"].encode("utf-8")
        stem = Path(version.get("source_filename") or version_id).stem or version_id
        upload_name = f"{stem}.md"
    else:
        payload = content if content is not None else preview["markdown"].encode("utf-8")
        upload_name = version.get("source_filename") or f"{version_id}.md"
    try:
        upload = upload_resource(
            filename=upload_name,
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
            "upload_filename": upload_name,
            "payload_chars": len(payload),
            "transcript_chars": len(preview["markdown"]),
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
        "upload_filename": upload_name,
        "transcript_chars": len(preview["markdown"]),
    }
