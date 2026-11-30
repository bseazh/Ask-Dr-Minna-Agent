"""Domain 3: Knowledge Upload, Review & Publish Whitelist (M11, Spec 03).

Red lines enforced here (all asserted in tests/domains/test_knowledge.py):
1. C11 license provenance: empty/blank ``license_source`` -> 400 LICENSE_REQUIRED.
2. D-3 separation of duties: ``reviewer_id != uploader_id`` even for ops -> 403.
3. Whitelist hard isolation: only ``publish_status == published`` URIs are
   exposed to Brain; draft/parsing/pending/rejected/unpublished get 0 exposure.
4. Unpublish is synchronous in PostgreSQL-state (instant whitelist removal) and
   asynchronously enqueues the OpenViking resource deletion (<= 60s SLA).
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from minna.domains.knowledge import pipeline, storage
from minna.shared.contracts import ActorContext, PublishStatus, UserRole
from minna.shared.deps import get_store, require_roles
from minna.shared.store import StateStore, new_id, utc_now_iso
from minna.worker import ov_ingest

router = APIRouter(tags=["domain:knowledge"])

_MAX_UPLOAD_BYTES = 200 * 1024 * 1024


class KnowledgeReviewRequest(BaseModel):
    decision: str  # approved / rejected / unpublished
    comment: str = ""


def _version_view(version: dict[str, Any], asset: dict[str, Any]) -> dict[str, Any]:
    """Admin-facing projection; transcript bodies only via the preview route."""
    return {
        "version_id": version["id"],
        "asset_id": version["asset_id"],
        "title": asset["title"],
        "asset_type": asset["asset_type"],
        "version_no": version["version_no"],
        "parse_status": version["parse_status"],
        "publish_status": version["publish_status"],
        "license_source": version["license_source"],
        "original_filename": version["original_filename"],
        "checksum_sha256": version["checksum_sha256"],
        "storage_backend": version["storage_backend"],
        "ov_resource_uri": version.get("ov_resource_uri"),
        "ov_task_status": version.get("ov_task_status"),
        "uploader_id": version["uploader_id"],
        "pipeline_warnings": version.get("pipeline_warnings", []),
        "created_at": version["created_at"],
    }


@router.post("/api/v1/admin/knowledge/upload")
def upload_knowledge_asset(
    file: UploadFile = File(...),
    # Default to "" instead of required: blank/missing must yield the domain
    # 400 LICENSE_REQUIRED (not FastAPI's generic 422).
    title: str = Form(""),
    license_source: str = Form(""),
    asset_type: Optional[str] = Form(None),
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.OPS)),
    store: StateStore = Depends(get_store),
) -> dict[str, Any]:
    """Store the original with mandatory license provenance, then run the
    transcribe/parse/ingest pipeline until ``pending_review``."""
    # C11: license provenance is mandatory and cannot be whitespace.
    if not license_source.strip():
        raise HTTPException(status_code=400, detail={"code": "LICENSE_REQUIRED"})
    if not title.strip():
        raise HTTPException(status_code=400, detail={"code": "TITLE_REQUIRED"})
    if not file.filename:
        raise HTTPException(status_code=400, detail={"code": "FILENAME_REQUIRED"})

    detected = pipeline.detect_asset_type(file.filename)
    if asset_type and asset_type not in ("pdf", "docx", "audio", "video", "tool"):
        raise HTTPException(status_code=400, detail={"code": "UNSUPPORTED_ASSET_TYPE"})
    asset_kind = asset_type or detected
    if asset_kind is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "UNSUPPORTED_ASSET_TYPE", "filename": file.filename},
        )

    data = file.file.read()
    if not data:
        raise HTTPException(status_code=400, detail={"code": "EMPTY_FILE"})
    if len(data) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail={"code": "FILE_TOO_LARGE"})

    asset_id = new_id("ast")
    version_id = new_id("ver")
    stored = storage.save_object(f"{asset_id}/{version_id}/{file.filename}", data)

    initial_status = (
        pipeline.TRANSCRIBING if pipeline.is_audio_video(asset_kind) else PublishStatus.PARSING.value
    )
    store.knowledge_assets[asset_id] = {
        "id": asset_id,
        "school_id": actor.school_id,
        "title": title.strip(),
        "asset_type": asset_kind,
        "current_version_id": version_id,
        "created_by": actor.user_id,
        "created_at": utc_now_iso(),
    }
    version: dict[str, Any] = {
        "id": version_id,
        "asset_id": asset_id,
        "version_no": 1,
        "school_id": actor.school_id,
        "license_source": license_source.strip(),
        "original_filename": file.filename,
        "storage_key": stored.key,
        "storage_backend": stored.backend,
        "checksum_sha256": stored.checksum_sha256,
        "size_bytes": stored.size_bytes,
        "ov_slug": pipeline.slugify(title, asset_id, 1),
        "ov_resource_uri": None,
        "parse_status": initial_status,
        "publish_status": initial_status,
        "extracted_preview": "",
        "uploader_id": actor.user_id,
        "pipeline_warnings": list(stored.warnings),
        "created_at": utc_now_iso(),
    }
    store.knowledge_versions[version_id] = version

    if pipeline.get_pipeline_mode() == "queued":
        ov_ingest.default_queue.enqueue("ov_ingest", {"version_id": version_id})
    else:
        pipeline.run_pipeline(store, version_id)

    warnings = list(version.get("pipeline_warnings", []))
    return {
        "asset_id": asset_id,
        "version_id": version_id,
        "publish_status": version["publish_status"],
        "parse_status": version["parse_status"],
        "in_brain_whitelist": False,
        "checksum_sha256": stored.checksum_sha256,
        "storage_backend": stored.backend,
        "ov_resource_uri": version.get("ov_resource_uri"),
        "warnings": warnings,
    }


@router.get("/api/v1/admin/knowledge/versions")
def list_knowledge_versions(
    asset_id: Optional[str] = None,
    publish_status: Optional[str] = None,
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.REVIEWER, UserRole.OPS)),
    store: StateStore = Depends(get_store),
) -> dict[str, Any]:
    """Admin listing with optional asset/status filters."""
    rows: list[dict[str, Any]] = []
    for version in store.knowledge_versions.values():
        if asset_id and version["asset_id"] != asset_id:
            continue
        if publish_status and version["publish_status"] != publish_status:
            continue
        asset = store.knowledge_assets[version["asset_id"]]
        rows.append(_version_view(version, asset))
    rows.sort(key=lambda item: item["created_at"], reverse=True)
    return {"versions": rows, "total": len(rows)}


@router.get("/api/v1/admin/knowledge/versions/{version_id}/preview")
def preview_knowledge_version(
    version_id: str,
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.REVIEWER, UserRole.OPS)),
    store: StateStore = Depends(get_store),
) -> dict[str, Any]:
    """Reviewer-facing preview: canonical Markdown plus review history."""
    version = store.knowledge_versions.get(version_id)
    if not version:
        raise HTTPException(status_code=404, detail={"code": "VERSION_NOT_FOUND"})
    asset = store.knowledge_assets[version["asset_id"]]
    reviews = [r for r in store.knowledge_reviews if r["version_id"] == version_id]
    view = _version_view(version, asset)
    view.update(
        {
            "extracted_preview": version["extracted_preview"],
            "size_bytes": version.get("size_bytes"),
            "reviews": [
                {
                    "reviewer_id": r["reviewer_id"],
                    "decision": r["decision"],
                    "comment": r["comment"],
                    "created_at": r["created_at"],
                }
                for r in reviews
            ],
        }
    )
    return view


@router.post("/api/v1/admin/knowledge/versions/{version_id}/review")
def review_knowledge_version(
    version_id: str,
    req: KnowledgeReviewRequest,
    actor: ActorContext = Depends(require_roles(UserRole.REVIEWER, UserRole.OPS)),
    store: StateStore = Depends(get_store),
) -> dict[str, Any]:
    """Enforce separation of duties and drive publish/unpublish transitions."""
    version = store.knowledge_versions.get(version_id)
    if not version:
        raise HTTPException(status_code=404, detail={"code": "VERSION_NOT_FOUND"})
    if version["uploader_id"] == actor.user_id:
        raise HTTPException(
            status_code=403,
            detail={"code": "SELF_APPROVAL_FORBIDDEN"},
        )
    if req.decision not in ("approved", "rejected", "unpublished"):
        raise HTTPException(status_code=400, detail={"code": "INVALID_DECISION"})

    # State machine guard: approve/reject only from pending_review, unpublish
    # only from published. Anything else is an invalid transition.
    if req.decision in ("approved", "rejected"):
        if version["publish_status"] != PublishStatus.PENDING_REVIEW.value:
            raise HTTPException(status_code=400, detail={"code": "INVALID_STATE"})
        target = (
            PublishStatus.PUBLISHED.value if req.decision == "approved" else PublishStatus.REJECTED.value
        )
        version["publish_status"] = target
        ov_deletion_queued = False
    else:  # unpublished
        if version["publish_status"] != PublishStatus.PUBLISHED.value:
            raise HTTPException(status_code=400, detail={"code": "INVALID_STATE"})
        # Red line 4: whitelist removal is synchronous (this assignment), the
        # OpenViking deletion is async with its own <= 60s SLA.
        version["publish_status"] = PublishStatus.UNPUBLISHED.value
        ov_ingest.default_queue.enqueue("ov_delete", {"uri": version.get("ov_resource_uri")})
        ov_deletion_queued = True

    store.knowledge_reviews.append(
        {
            "id": new_id("rev"),
            "version_id": version_id,
            "school_id": actor.school_id,
            "reviewer_id": actor.user_id,
            "decision": req.decision,
            "comment": req.comment,
            "created_at": utc_now_iso(),
        }
    )
    return {
        "version_id": version_id,
        "publish_status": version["publish_status"],
        "in_brain_whitelist": version.get("ov_resource_uri") in store.published_ov_uris(),
        "ov_deletion_queued": ov_deletion_queued,
    }


@router.get("/api/v1/internal/knowledge/whitelist")
def get_published_whitelist(store: StateStore = Depends(get_store)):
    """Consumed by brain retriever so draft/unpublished docs are never retrieved.

    ``sources`` carries the metadata Brain needs for citation labels without
    leaking any draft version.
    """
    sources = {}
    for version in store.knowledge_versions.values():
        uri = version.get("ov_resource_uri")
        if uri in store.published_ov_uris():
            asset = store.knowledge_assets[version["asset_id"]]
            sources[uri] = {
                "version_id": version["id"],
                "asset_id": version["asset_id"],
                "title": asset["title"],
                "asset_type": asset["asset_type"],
            }
    return {"published_uris": sorted(store.published_ov_uris()), "sources": sources}
