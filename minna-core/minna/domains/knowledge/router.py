"""Domain 3: Knowledge Upload, Review & Publish Whitelist (M11, Spec 03).

Two upload transports share one endpoint:
- ``multipart/form-data`` -> binary asset saved through the dual-mode storage
  adapter (checksum + storage key), then queued for transcribe/OV ingest.
- ``application/json``    -> direct registration of an already-parsed resource
  (used by tests, scripts and re-ingest flows), keeps the Wave 0 contract.

Red lines enforced here: license source mandatory (C11), reviewer != uploader
(D-3, even for ops), whitelist exposes published versions only, unpublish
leaves the whitelist synchronously before the response is written.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ValidationError

from minna.db.adapters import get_storage
from minna.domains.catalog import service as catalog_service
from minna.domains.knowledge import service
from minna.domains.knowledge.schemas import (
    ASSET_TYPE_BY_SUFFIX,
    KnowledgeUploadDirectRequest,
    InternalSearchRequest,
    MAX_PREVIEW_CHARS,
    MEDIA_ASSET_TYPES,
)
from minna.shared.contracts import ActorContext, PublishStatus, UserRole, hash_text
from minna.shared.deps import require_roles
from minna.shared.store import utc_now_iso
from minna.worker import ov_ingest
from minna.worker import queue as job_queue
from minna.worker import transcribe as transcriber

router = APIRouter(tags=["domain:knowledge"])

REVIEW_DECISIONS = {
    "approved": PublishStatus.PUBLISHED.value,
    "rejected": PublishStatus.REJECTED.value,
    "unpublished": PublishStatus.UNPUBLISHED.value,
}

# Spec 13 T1.1 #4: inline ingest budget for ``assets/upload`` (env-overridable).
INLINE_INGEST_TIMEOUT_SECONDS = 45.0

# Spec 15 T1.1: parent-side catalog sections a media upload may "also publish" to.
CATALOG_SECTIONS = ("video_library", "audio_calm")
DEFAULT_CATALOG_CATEGORY = "emotion_behavior"

# Admin shelf: only this namespace is listable (the preset parenting books).
OV_SHELF_URI_PREFIX = "viking://resources/"
OV_SHELF_URI_MAX_LEN = 512


def _selfhost_ov_base() -> str:
    """Self-host OpenViking API base for server-side admin calls (never public)."""
    return (
        os.environ.get("OPENVIKING_SELFHOST_API_BASE")
        or os.environ.get("OPENVIKING_LOCAL_API_BASE")
        or "http://127.0.0.1:1933"
    ).rstrip("/")


class KnowledgeReviewRequest(BaseModel):
    decision: str  # approved / rejected / unpublished
    comment: str = ""


class KnowledgeUploadResponse(BaseModel):
    """Both upload transports; ``job_id``/``storage`` only exist for multipart."""

    asset_id: str
    version_id: str
    publish_status: str
    parse_status: str
    in_brain_whitelist: bool
    queued: bool
    job_id: str | None = None
    storage: dict[str, Any] | None = None


class KnowledgeAssetUploadResponse(KnowledgeUploadResponse):
    """``assets/upload`` adds the inline-ingest outcome (Spec 13 T1.1 #4)."""

    ov_resource_uri: str | None = None
    ov_mode: str | None = None
    ov_degraded: bool | None = None
    inline_ingest: str | None = None  # done / timeout / failed / deferred
    # Spec 15 T1.1: one-click publish + the "one catch, two dishes" catalog leg.
    auto_published: bool | None = None  # True only when ops asked and it landed
    catalog_item_id: str | None = None  # parent-side media entry, if created


class KnowledgeVersionSummary(BaseModel):
    version_id: str
    asset_id: str
    title: str
    asset_type: str
    version_no: int | None = None
    parse_status: str
    publish_status: str
    license_source: str
    ov_resource_uri: str
    checksum_sha256: str
    uploader_id: str
    # PG rows carry raw datetimes; str ISO round-trips through datetime, and the
    # JSON dump stays an ISO 8601 string either way.
    created_at: datetime


class KnowledgeVersionListResponse(BaseModel):
    versions: list[KnowledgeVersionSummary]
    count: int
    scope: str


class KnowledgeReviewEntry(BaseModel):
    """PG rows omit ``school_id``; memory rows carry it (exclude_unset keeps both)."""

    id: str
    version_id: str
    reviewer_id: str
    decision: str
    comment: str
    created_at: datetime
    school_id: str | None = None


class KnowledgePreviewResponse(BaseModel):
    version_id: str
    asset_id: str
    title: str
    asset_type: str
    license_source: str
    parse_status: str
    publish_status: str
    ov_resource_uri: str
    extracted_preview: str
    uploader_id: str
    checksum_sha256: str
    storage_key: str
    created_at: datetime
    reviews: list[KnowledgeReviewEntry]


class KnowledgeTickResponse(BaseModel):
    """``job`` is None when the queue is empty, else the queue result envelope."""

    job: dict[str, Any] | None = None
    pending: int


class KnowledgeReviewDecisionResponse(BaseModel):
    version_id: str
    publish_status: str
    review_id: str
    in_brain_whitelist: bool
    ov_delete_queued: bool
    ov_delete_job_id: str


class KnowledgeWhitelistResponse(BaseModel):
    published_uris: list[str]
    count: int


class KnowledgeSearchHit(BaseModel):
    version_id: str
    title: str
    uri: str
    snippet: str
    score: int


class KnowledgeSearchResponse(BaseModel):
    hits: list[KnowledgeSearchHit]
    count: int
    query_fp: str


def _is_multipart(request: Request) -> bool:
    return request.headers.get("content-type", "").lower().startswith("multipart/form-data")


def _form_flag(form: Any, key: str) -> bool:
    """Parse a boolean form field (``true/1/yes/on``, case-insensitive)."""
    raw = form.get(key)
    if raw is None:
        return False
    value = raw if isinstance(raw, str) else str(raw)
    return value.strip().lower() in ("true", "1", "yes", "on")


def _guess_asset_type(filename: str, provided: str) -> str:
    if provided:
        return provided.lower()
    return ASSET_TYPE_BY_SUFFIX.get(Path(filename).suffix.lower(), "tool")


async def _register_multipart_asset(request: Request, actor: ActorContext) -> dict[str, Any]:
    """Multipart transport: validate, save the binary, create the draft, enqueue."""
    form = await request.form()
    upload = form.get("file")
    if upload is None or isinstance(upload, str):
        raise HTTPException(status_code=400, detail={"code": "FILE_REQUIRED"})
    title = str(form.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail={"code": "TITLE_REQUIRED"})
    license_source = str(form.get("license_source") or "").strip()
    if not license_source:
        raise HTTPException(status_code=400, detail={"code": "LICENSE_REQUIRED"})
    filename = upload.filename or "upload.bin"
    content = await upload.read()
    if not content:
        raise HTTPException(status_code=400, detail={"code": "FILE_EMPTY"})
    asset_type = _guess_asset_type(filename, str(form.get("asset_type") or "").strip())
    inline_preview = str(form.get("extracted_preview") or "").strip()
    # Spec 15 T1.1 upload-center switches (all optional, default off/absent).
    auto_publish = _form_flag(form, "auto_publish")
    also_publish_catalog = _form_flag(form, "also_publish_catalog")
    catalog_section = str(form.get("catalog_section") or "").strip().lower()
    category_code = str(form.get("category_code") or DEFAULT_CATALOG_CATEGORY).strip()
    if also_publish_catalog:
        if asset_type not in MEDIA_ASSET_TYPES:
            raise HTTPException(
                status_code=400,
                detail={"code": "CATALOG_PUBLISH_REQUIRES_MEDIA", "asset_type": asset_type},
            )
        if catalog_section not in CATALOG_SECTIONS:
            raise HTTPException(
                status_code=400,
                detail={"code": "INVALID_CATALOG_SECTION", "allowed": list(CATALOG_SECTIONS)},
            )

    storage = get_storage()
    storage_key, checksum = storage.save(filename, content, prefix="knowledge")
    is_media = asset_type in MEDIA_ASSET_TYPES
    media_duration_sec = (
        transcriber.probe_duration_seconds(content, filename) if is_media else 0
    )
    created = service.create_asset_with_version(
        title=title[:200],
        asset_type=asset_type,
        license_source=license_source[:300],
        uploader_id=actor.user_id,
        school_id=actor.school_id,
        storage_key=storage_key,
        checksum_sha256=checksum,
        source_filename=filename[:200],
        parse_status=service.TRANSCRIBING if is_media else service.PARSING,
        publish_status=PublishStatus.DRAFT.value,
        extracted_preview=inline_preview[:MAX_PREVIEW_CHARS],
    )
    version_id = created["version"]["id"]
    job_id = job_queue.enqueue(
        job_queue.JOB_INGEST,
        {"version_id": version_id, "checksum_sha256": checksum, "asset_type": asset_type},
        run_key=f"ingest:{version_id}",
        school_id=actor.school_id,
    )
    service.record_audit(
        action="knowledge_uploaded",
        actor_id=actor.user_id,
        target_type="knowledge_version",
        target_id=hash_text(version_id),
        detail={
            "transport": "multipart",
            "license_fp": hash_text(license_source),
            "checksum_sha256": checksum,
            "asset_type": asset_type,
            "auto_publish_requested": auto_publish,
            "also_publish_catalog": also_publish_catalog,
        },
        school_id=actor.school_id,
    )
    return {
        "asset_id": created["asset"]["id"],
        "version_id": version_id,
        "publish_status": created["version"]["publish_status"],
        "parse_status": created["version"]["parse_status"],
        "in_brain_whitelist": False,
        "queued": True,
        "job_id": job_id,
        "storage": {"key": storage_key, "checksum_sha256": checksum, "backend": storage.mode()},
        "title": title[:200],
        "auto_publish_requested": auto_publish,
        "also_publish_catalog": also_publish_catalog,
        "catalog_section": catalog_section,
        "category_code": category_code,
        "media_duration_sec": max(1, int(media_duration_sec or 0)) if is_media else 0,
    }


async def _register_direct_asset(request: Request, actor: ActorContext) -> dict[str, Any]:
    """JSON transport: register an already-parsed resource (Wave 0 contract)."""
    payload = await request.body()
    try:
        body = json.loads(payload or b"{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_JSON_BODY", "reason": str(exc)[:120]})
    try:
        req = KnowledgeUploadDirectRequest.model_validate(body)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_UPLOAD_BODY", "reason": str(exc)[:200]})
    if not req.license_source.strip():
        raise HTTPException(status_code=400, detail={"code": "LICENSE_REQUIRED"})

    created = service.create_asset_with_version(
        title=req.title.strip()[:200],
        asset_type=req.asset_type.strip().lower() or "pdf",
        license_source=req.license_source.strip()[:300],
        uploader_id=actor.user_id,
        school_id=actor.school_id,
        parse_status=service.READY,
        publish_status=PublishStatus.PENDING_REVIEW.value,
        extracted_preview=req.extracted_preview,
    )
    version_id = created["version"]["id"]
    # Direct mode has no binary: the OV uri comes from the caller or stays local.
    service.update_version(
        version_id, ov_resource_uri=req.ov_resource_uri.strip() or f"local://kb/{version_id}"
    )
    service.record_audit(
        action="knowledge_uploaded",
        actor_id=actor.user_id,
        target_type="knowledge_version",
        target_id=hash_text(version_id),
        detail={"transport": "json", "license_fp": hash_text(req.license_source)},
        school_id=actor.school_id,
    )
    return {
        "asset_id": created["asset"]["id"],
        "version_id": version_id,
        "publish_status": PublishStatus.PENDING_REVIEW.value,
        "parse_status": service.READY,
        "in_brain_whitelist": False,
        "queued": False,
    }


def _inline_ingest_with_timeout(version_id: str) -> dict[str, Any]:
    """Run one ingest leg inside the request, bounded by a join timeout.

    Spec 13 T1.1 #4: the upload response must already carry
    ``parse_status="ready"`` and the real ``viking://`` URI, so the pipeline is
    executed synchronously — but a hung provider can never wedge the caller.
    A timed-out thread keeps running in the background; the queue leg stays
    idempotent and will simply skip once it finishes.
    """
    try:
        timeout = float(
            os.environ.get("KNOWLEDGE_INLINE_INGEST_TIMEOUT") or INLINE_INGEST_TIMEOUT_SECONDS
        )
    except ValueError:
        timeout = INLINE_INGEST_TIMEOUT_SECONDS
    outcome: dict[str, Any] = {}

    def _run() -> None:
        try:
            outcome["result"] = ov_ingest.ingest_version(version_id, worker_id="inline-upload")
        except Exception as exc:  # noqa: BLE001 - strict-mode failure surfaces as a field
            outcome["error"] = str(exc)[:200]

    worker = threading.Thread(target=_run, name=f"ov-inline-{version_id}", daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        return {"state": "timeout"}
    if "result" in outcome:
        return {"state": "done", **outcome["result"]}
    return {"state": "failed", "error": outcome.get("error", "")}


@router.post(
    "/api/v1/admin/knowledge/upload",
    summary="注册上传的知识资产（multipart 文件 / JSON 直录），强制 license 来源并入 ingest 队列",
    response_model=KnowledgeUploadResponse,
    response_model_exclude_unset=True,
)
async def upload_knowledge_asset(
    request: Request,
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.OPS)),
):
    """Register an uploaded asset; the license source is mandatory (C11)."""
    if _is_multipart(request):
        return await _register_multipart_asset(request, actor)
    return await _register_direct_asset(request, actor)


def _auto_publish_version(version_id: str, actor: ActorContext) -> bool:
    """Ops one-click publish: approve + whitelist inside the upload request.

    Spec 15 T1.1: only ``ops`` (the super admin) may bypass the manual review
    queue. Plain uploaders asking for ``auto_publish`` are silently ignored —
    redline #4 (no self review) keeps standing for them.
    """
    review = service.add_review(
        version_id=version_id,
        reviewer_id=actor.user_id,
        decision="approved",
        comment="auto_publish by ops super admin",
        school_id=actor.school_id,
        publish_status=PublishStatus.PUBLISHED.value,
    )
    service.record_audit(
        action="knowledge_auto_published",
        actor_id=actor.user_id,
        target_type="knowledge_version",
        target_id=hash_text(version_id),
        detail={"review_id": review["id"], "via": "assets_upload_auto_publish"},
        school_id=actor.school_id,
    )
    return True


def _also_publish_to_catalog(body: dict[str, Any]) -> str | None:
    """Mirror the stored media file into ``media_catalog_items`` (one file, two consumers)."""
    storage = body.get("storage") or {}
    cos_key = str(storage.get("key") or "")
    if not cos_key:
        return None
    title = str(body.get("title") or "未命名素材")
    duration = int(body.get("media_duration_sec") or 0)
    if body.get("catalog_section") == catalog_service.SECTION_AUDIO:
        item = catalog_service.create_audio_item(
            title_zh=title,
            title_en=title,
            duration_sec=max(1, duration),
            cos_key=cos_key,
        )
    else:
        item = catalog_service.create_video_item(
            category_code=str(body.get("category_code") or DEFAULT_CATALOG_CATEGORY),
            title_zh=title,
            title_en=title,
            duration_sec=max(1, duration),
            cos_key=cos_key,
        )
    return str(item["id"])


@router.post(
    "/api/v1/admin/knowledge/assets/upload",
    summary="上传知识资产并即时入库 OpenViking（ops 可 auto_publish 直发白名单；媒体可一鱼两吃同步进家长端内容库）",
    response_model=KnowledgeAssetUploadResponse,
    response_model_exclude_unset=True,
)
async def upload_knowledge_asset_inline(
    request: Request,
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.OPS)),
):
    """Upload + inline ingest: no manual tick needed before the review queue.

    The multipart transport runs one ``ov_ingest.ingest_version`` leg in a
    bounded thread before responding; the JSON transport registers an
    already-parsed resource and reports ``inline_ingest="deferred"``. The
    ingest queue entry stays in place (idempotent run_key), so a timed-out or
    failed inline attempt is still retried by the worker.

    Spec 15 T1.1 switches (multipart only):
    - ``auto_publish``  ops super admin lands the version straight into the
      publish whitelist (``publish_status=published``); uploaders are ignored.
    - ``also_publish_catalog`` + ``catalog_section`` + ``category_code`` mirror
      the same stored file into ``media_catalog_items`` so parents can watch or
      listen immediately while the AI learns from it.
    """
    if _is_multipart(request):
        body = await _register_multipart_asset(request, actor)
        ingest = _inline_ingest_with_timeout(str(body["version_id"]))
        version = service.get_version(str(body["version_id"]))
        if version:
            body["parse_status"] = version["parse_status"]
            body["publish_status"] = version["publish_status"]
            body["ov_resource_uri"] = ingest.get("ov_resource_uri") or version.get("ov_resource_uri") or ""
        body["ov_mode"] = ingest.get("ov_mode")
        body["ov_degraded"] = ingest.get("ov_degraded")
        body["inline_ingest"] = ingest["state"]

        auto_publish_ok = False
        if body.get("auto_publish_requested") and actor.role == UserRole.OPS:
            version_after = service.get_version(str(body["version_id"]))
            if version_after and version_after.get("parse_status") == service.READY:
                auto_publish_ok = _auto_publish_version(str(body["version_id"]), actor)
        body["auto_published"] = auto_publish_ok
        if auto_publish_ok:
            body["publish_status"] = PublishStatus.PUBLISHED.value

        catalog_item_id = None
        if body.get("also_publish_catalog"):
            catalog_item_id = _also_publish_to_catalog(body)
        body["catalog_item_id"] = catalog_item_id
        return body
    body = await _register_direct_asset(request, actor)
    body["inline_ingest"] = "deferred"
    return body


class KnowledgePipelineResponse(BaseModel):
    """4-stage upload pipeline state machine for the new upload center page."""

    version_id: str
    stage: str  # uploaded / transcribing / structuring / ingested_ov / published / failed
    transcript_chars: int
    ov_resource_uri: str
    ov_mode: str
    publish_status: str
    preview_markdown: str
    catalog_item_id: str | None = None


def _pipeline_stage(version: dict[str, Any]) -> str:
    """Map parse/publish statuses onto the upload-center 4-stage machine."""
    if version.get("parse_status") == service.FAILED:
        return "failed"
    if version.get("publish_status") == PublishStatus.PUBLISHED.value:
        return "published"
    if version.get("parse_status") == service.READY and version.get("ov_resource_uri"):
        return "ingested_ov"
    if version.get("parse_status") == service.TRANSCRIBING:
        return "transcribing"
    if version.get("parse_status") == service.PARSING:
        return "structuring"
    return "uploaded"


def _ov_mode_for_version(version: dict[str, Any]) -> str:
    """Real ``ov_mode`` from the ingest audit; fall back to the URI shape."""
    detail = service.latest_ingest_detail(str(version["id"]))
    mode = str(detail.get("ov_mode") or "")
    if mode:
        return mode
    uri = version.get("ov_resource_uri") or ""
    if uri.startswith("local://"):
        return "local"
    if uri.startswith("viking://"):
        return "selfhosted"
    return "cloud" if uri else ""


@router.get(
    "/api/v1/admin/knowledge/versions/{version_id}/pipeline",
    summary="新版上传中心 4 阶段流水线状态机：uploaded/transcribing/structuring/ingested_ov/published/failed",
    response_model=KnowledgePipelineResponse,
    response_model_exclude_unset=True,
)
def knowledge_version_pipeline(
    version_id: str,
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.REVIEWER, UserRole.OPS)),
):
    """Poll target for the upload page: stage, transcript size, OV URI, catalog id."""
    version = service.get_version(version_id)
    if version is None:
        raise HTTPException(status_code=404, detail={"code": "VERSION_NOT_FOUND"})
    catalog_item_id = None
    if version.get("asset_type") in MEDIA_ASSET_TYPES:
        item = catalog_service.find_item_by_cos_key(version.get("storage_key") or "")
        catalog_item_id = str(item["id"]) if item else None
    preview = version.get("extracted_preview") or ""
    return {
        "version_id": version["id"],
        "stage": _pipeline_stage(version),
        "transcript_chars": len(preview),
        "ov_resource_uri": version.get("ov_resource_uri") or "",
        "ov_mode": _ov_mode_for_version(version),
        "publish_status": version["publish_status"],
        "preview_markdown": preview[:MAX_PREVIEW_CHARS],
        "catalog_item_id": catalog_item_id,
    }


@router.get(
    "/api/v1/admin/knowledge/versions",
    summary="后台版本列表：scope=mine 仅本人上传，scope=all 为审核视角",
    response_model=KnowledgeVersionListResponse,
)
def list_knowledge_versions(
    scope: str = "mine",
    publish_status: str | None = None,
    parse_status: str | None = None,
    limit: int = 100,
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.REVIEWER, UserRole.OPS)),
):
    """Backoffice listing: ``scope=mine`` for uploaders, ``scope=all`` for reviewers."""
    uploader_filter = actor.user_id if scope != "all" else None
    versions = service.list_versions(
        uploader_id=uploader_filter,
        publish_status=publish_status or None,
        parse_status=parse_status or None,
        limit=max(1, min(limit, 200)),
    )
    titles = service.asset_titles([v["asset_id"] for v in versions])
    items = [
        {
            "version_id": v["id"],
            "asset_id": v["asset_id"],
            "title": titles.get(v["asset_id"], ""),
            "asset_type": v["asset_type"],
            "version_no": v.get("version_no"),
            "parse_status": v["parse_status"],
            "publish_status": v["publish_status"],
            "license_source": v["license_source"],
            "ov_resource_uri": v.get("ov_resource_uri") or "",
            "checksum_sha256": v.get("checksum_sha256") or "",
            "uploader_id": v["uploader_id"],
            "created_at": v["created_at"],
        }
        for v in versions
    ]
    return {"versions": items, "count": len(items), "scope": "all" if uploader_filter is None else "mine"}


@router.get(
    "/api/v1/admin/knowledge/versions/{version_id}/preview",
    summary="审核侧版本预览 + 完整审核历史（老→新）",
    response_model=KnowledgePreviewResponse,
    response_model_exclude_unset=True,
)
def preview_knowledge_version(
    version_id: str,
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.REVIEWER, UserRole.OPS)),
):
    """Review-side preview plus the full decision history for this version."""
    version = service.get_version(version_id)
    if version is None:
        raise HTTPException(status_code=404, detail={"code": "VERSION_NOT_FOUND"})
    titles = service.asset_titles([version["asset_id"]])
    return {
        "version_id": version["id"],
        "asset_id": version["asset_id"],
        "title": titles.get(version["asset_id"], ""),
        "asset_type": version["asset_type"],
        "license_source": version["license_source"],
        "parse_status": version["parse_status"],
        "publish_status": version["publish_status"],
        "ov_resource_uri": version.get("ov_resource_uri") or "",
        "extracted_preview": version.get("extracted_preview") or "",
        "uploader_id": version["uploader_id"],
        "checksum_sha256": version.get("checksum_sha256") or "",
        "storage_key": version.get("storage_key") or "",
        "created_at": version["created_at"],
        "reviews": service.list_reviews(version_id),
    }


@router.post(
    "/api/v1/admin/knowledge/jobs/tick",
    summary="内联执行一条排队中的 ingest/删除任务（手动 tick / 重试），队列空时 job 为 null",
    response_model=KnowledgeTickResponse,
    response_model_exclude_unset=True,
)
def tick_knowledge_jobs(
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.REVIEWER, UserRole.OPS)),
):
    """Run exactly one queued ingest/delete job inline.

    The production deployment drives the same queue from a worker process; this
    endpoint keeps the backoffice loop usable (upload -> parse -> review) without
    waiting for that scheduler, and doubles as a manual retry button.
    """
    result = job_queue.process_pending_once(f"admin:{actor.user_id}")
    return {"job": result, "pending": job_queue.pending_count()}


@router.post(
    "/api/v1/admin/knowledge/versions/{version_id}/review",
    summary="审核决定（approved/rejected/unpublished），强制审核人与上传人分离",
    response_model=KnowledgeReviewDecisionResponse,
)
def review_knowledge_version(
    version_id: str,
    req: KnowledgeReviewRequest,
    actor: ActorContext = Depends(require_roles(UserRole.REVIEWER, UserRole.OPS)),
):
    """Enforce separation of duties: reviewer_id != uploader_id (D-3)."""
    version = service.get_version(version_id)
    if not version:
        raise HTTPException(status_code=404, detail={"code": "VERSION_NOT_FOUND"})
    if req.decision not in REVIEW_DECISIONS:
        raise HTTPException(status_code=400, detail={"code": "INVALID_DECISION"})
    if version.get("parse_status") != service.READY:
        # A version that never finished parsing has no knowledge URI, so approval
        # would silently publish something the brain can never retrieve.
        raise HTTPException(
            status_code=400,
            detail={"code": "VERSION_NOT_READY", "parse_status": version.get("parse_status")},
        )
    if version["uploader_id"] == actor.user_id:
        raise HTTPException(
            status_code=403,
            detail={"code": "SELF_APPROVAL_FORBIDDEN"},
        )
    next_status = REVIEW_DECISIONS[req.decision]
    review = service.add_review(
        version_id=version_id,
        reviewer_id=actor.user_id,
        decision=req.decision,
        comment=req.comment,
        school_id=actor.school_id,
        # Status + review land in one transaction: unpublish exits the whitelist
        # synchronously, satisfying the <= 60s SLA before the response returns.
        publish_status=next_status,
    )
    service.record_audit(
        action=f"knowledge_{req.decision}",
        actor_id=actor.user_id,
        target_type="knowledge_version",
        target_id=hash_text(version_id),
        detail={"decision": req.decision, "comment_fp": hash_text(req.comment or "")},
        school_id=actor.school_id,
    )

    ov_delete_queued = False
    ov_job_id = ""
    if req.decision in ("rejected", "unpublished"):
        # The whitelist is already updated; the remote delete is async best-effort.
        # rejected also dequeues the remote copy (Spec 15 fix): a denied version is
        # never going live, so leaving its vector resource behind is an orphan.
        ov_job_id = job_queue.enqueue(
            job_queue.JOB_OV_DELETE,
            {"version_id": version_id, "ov_resource_uri": version.get("ov_resource_uri") or ""},
            run_key=f"ovdel:{version_id}:{utc_now_iso()}",
            school_id=actor.school_id,
        )
        ov_delete_queued = True

    return {
        "version_id": version_id,
        "publish_status": next_status,
        "review_id": review["id"],
        "in_brain_whitelist": (version.get("ov_resource_uri") or "") in service.published_uris(),
        "ov_delete_queued": ov_delete_queued,
        "ov_delete_job_id": ov_job_id,
    }


@router.get(
    "/api/v1/internal/knowledge/whitelist",
    summary="brain 检索器消费的已发布版本 OV URI 白名单",
    response_model=KnowledgeWhitelistResponse,
)
def get_published_whitelist():
    """Consumed by the brain retriever so draft/unpublished docs are never retrieved."""
    uris = service.published_uris()
    return {"published_uris": uris, "count": len(uris)}


@router.post(
    "/api/v1/internal/knowledge/search",
    summary="brain 本地兜底检索：仅在已发布版本上做关键词打分，查询原文不落日志",
    response_model=KnowledgeSearchResponse,
)
def search_published_knowledge(req: InternalSearchRequest):
    """Local fallback retrieval for the brain: published versions only.

    The query text is never logged; only its sha256 fingerprint is echoed so the
    call stays traceable without leaking user content.
    """
    hits = service.search_published(req.query, req.limit)
    return {"hits": hits, "count": len(hits), "query_fp": hash_text(req.query)}


@router.post(
    "/api/v1/admin/knowledge/test-search",
    summary="管理后台：OpenViking 实时检索测试框（返回命中片段、来源、白名单状态与耗时）",
)
def admin_test_search(
    req: InternalSearchRequest,
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.REVIEWER, UserRole.OPS)),
):
    """Live knowledge retrieval tester for the Admin Knowledge Workbench."""
    import os
    import time
    import httpx

    t0 = time.time()
    query = req.query.strip()
    if not query:
        raise HTTPException(status_code=400, detail={"code": "EMPTY_QUERY"})
    whitelist = set(service.published_uris())
    # Spec 16 M-B1: the 18 preset core parenting books live in the self-host
    # OpenViking without passing through the publish whitelist, so a bare
    # ``uri in whitelist`` check wrongly flags every one of them red. Anything
    # under the preset ``parenting-books`` namespace is whitelisted by design.
    preset_prefix = "viking://resources/parenting-books/"
    ov_base = _selfhost_ov_base()
    hits: list[dict[str, Any]] = []
    backend = "local_published"
    try:
        r = httpx.post(
            f"{ov_base}/api/v1/search/search",
            json={"query": query[:200], "limit": max(1, min(req.limit, 10))},
            timeout=4.0,
        )
        if r.status_code == 200:
            raw = (r.json().get("result") or {}).get("resources") or []
            for h in raw:
                uri = str(h.get("uri") or "")
                abstract = str(h.get("abstract") or "").strip()
                if uri.endswith((".abstract.md", ".overview.md")) or len(abstract) < 20:
                    continue
                hits.append(
                    {
                        "title": uri.rsplit("/", 1)[-1],
                        "uri": uri,
                        "snippet": abstract[:300],
                        "score": h.get("score"),
                        "in_whitelist": uri.startswith(preset_prefix)
                        or (uri in whitelist if whitelist else True),
                    }
                )
            if hits:
                backend = "openviking_selfhosted"
    except Exception:
        pass
    if not hits:
        for h in service.search_published(query, req.limit):
            hits.append(
                {
                    "title": h.get("title") or h.get("version_id") or "published",
                    "uri": h.get("ov_resource_uri") or "",
                    "snippet": str(h.get("snippet") or h.get("excerpt") or "")[:300],
                    "score": h.get("score"),
                    "in_whitelist": True,
                }
            )
    return {
        "hits": hits[: max(1, min(req.limit, 10))],
        "count": len(hits),
        "latency_ms": int((time.time() - t0) * 1000),
        "backend": backend,
        "query_fp": hash_text(query),
    }


@router.get(
    "/api/v1/admin/knowledge/ov-books",
    summary="管理后台：自建知识库书架（服务端转调，浏览器不再直连知识库）",
)
def admin_list_ov_books(
    uri: str = "viking://resources/parenting-books/",
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.REVIEWER, UserRole.OPS)),
):
    """Server-side shelf listing.

    The gateway used to expose OpenViking at ``/openviking-api/*`` so the admin
    shelf could call ``fs/ls`` straight from the browser. That route is gone;
    this endpoint is the only way in, behind the admin JWT and role gate.
    """
    import httpx

    target = uri.strip()
    if (
        not target.startswith(OV_SHELF_URI_PREFIX)
        or len(target) > OV_SHELF_URI_MAX_LEN
        or any(ch in target for ch in " ?#\r\n")
        or ".." in target.split("/")
    ):
        raise HTTPException(status_code=400, detail={"code": "INVALID_URI"})
    try:
        r = httpx.get(
            f"{_selfhost_ov_base()}/api/v1/fs/ls", params={"uri": target}, timeout=4.0
        )
        r.raise_for_status()
        raw = r.json().get("result") or []
    except Exception:
        # Never leak provider errors or URIs to the caller or the log.
        raise HTTPException(status_code=502, detail={"code": "OV_UNAVAILABLE"}) from None
    entries: list[dict[str, Any]] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or not item.get("isDir"):
            continue
        entries.append(
            {
                "uri": str(item.get("uri") or ""),
                "abstract": str(item.get("abstract") or ""),
                "updated_at": str(item.get("modTime") or ""),
            }
        )
    return {"uri": target, "entries": entries, "count": len(entries)}
