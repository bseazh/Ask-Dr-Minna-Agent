"""Domain 3: Knowledge Upload, Review & Publish Whitelist (M11)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from minna.shared.contracts import ActorContext, PublishStatus, UserRole
from minna.shared.deps import get_store, require_roles
from minna.shared.store import StateStore, new_id, utc_now_iso

router = APIRouter(tags=["domain:knowledge"])


class KnowledgeUploadRequest(BaseModel):
    title: str
    asset_type: str  # pdf / docx / audio / video / tool
    license_source: str  # Required by client compliance C11
    ov_resource_uri: str
    extracted_preview: str = "Parsed markdown preview ready for review."


class KnowledgeReviewRequest(BaseModel):
    decision: str  # approved / rejected / unpublished
    comment: str = ""


@router.post("/api/v1/admin/knowledge/upload")
def upload_knowledge_asset(
    req: KnowledgeUploadRequest,
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.OPS)),
    store: StateStore = Depends(get_store),
):
    """Register uploaded asset + mandatory license; enters pending_review after parse."""
    if not req.license_source.strip():
        raise HTTPException(status_code=400, detail={"code": "LICENSE_REQUIRED"})
    asset_id = new_id("ast")
    version_id = new_id("ver")
    store.knowledge_assets[asset_id] = {
        "id": asset_id,
        "school_id": None,
        "title": req.title,
        "asset_type": req.asset_type,
        "current_version_id": version_id,
        "created_by": actor.user_id,
        "created_at": utc_now_iso(),
    }
    store.knowledge_versions[version_id] = {
        "id": version_id,
        "asset_id": asset_id,
        "version_no": 1,
        "license_source": req.license_source.strip(),
        "ov_resource_uri": req.ov_resource_uri,
        "parse_status": "ready",
        "publish_status": PublishStatus.PENDING_REVIEW.value,
        "extracted_preview": req.extracted_preview,
        "uploader_id": actor.user_id,
        "created_at": utc_now_iso(),
    }
    return {
        "asset_id": asset_id,
        "version_id": version_id,
        "publish_status": PublishStatus.PENDING_REVIEW.value,
        "in_brain_whitelist": False,
    }


@router.post("/api/v1/admin/knowledge/versions/{version_id}/review")
def review_knowledge_version(
    version_id: str,
    req: KnowledgeReviewRequest,
    actor: ActorContext = Depends(require_roles(UserRole.REVIEWER, UserRole.OPS)),
    store: StateStore = Depends(get_store),
):
    """Enforce separation of duties: reviewer_id != uploader_id."""
    version = store.knowledge_versions.get(version_id)
    if not version:
        raise HTTPException(status_code=404, detail={"code": "VERSION_NOT_FOUND"})
    if version["uploader_id"] == actor.user_id:
        raise HTTPException(
            status_code=403,
            detail={"code": "SELF_APPROVAL_FORBIDDEN"},
        )
    status_map = {
        "approved": PublishStatus.PUBLISHED.value,
        "rejected": PublishStatus.REJECTED.value,
        "unpublished": PublishStatus.UNPUBLISHED.value,
    }
    if req.decision not in status_map:
        raise HTTPException(status_code=400, detail={"code": "INVALID_DECISION"})
    version["publish_status"] = status_map[req.decision]
    store.knowledge_reviews.append(
        {
            "id": new_id("rev"),
            "version_id": version_id,
            "reviewer_id": actor.user_id,
            "decision": req.decision,
            "comment": req.comment,
            "created_at": utc_now_iso(),
        }
    )
    return {
        "version_id": version_id,
        "publish_status": version["publish_status"],
        "in_brain_whitelist": version["ov_resource_uri"] in store.published_ov_uris(),
    }


@router.get("/api/v1/internal/knowledge/whitelist")
def get_published_whitelist(store: StateStore = Depends(get_store)):
    """Consumed by brain retriever so draft/unpublished docs are never retrieved."""
    return {"published_uris": sorted(store.published_ov_uris())}
