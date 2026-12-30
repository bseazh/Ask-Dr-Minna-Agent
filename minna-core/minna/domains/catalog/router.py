"""Domain 2: Parent Home Catalog & Toolbox (M3, Spec 04).

Browse is always free: nothing in this router writes ``minute_ledger`` and the
only balance call is the read-only ``resolve_balance_seconds`` seam shared with
the sessions/ledger domains.

Endpoints:
- ``GET /api/v1/catalog/home``                       -> 3 blocks + balance
- ``GET /api/v1/catalog/items/{id}/play-url``        -> 15-min signed link(s)
- ``GET /api/v1/catalog/media``                      -> local streaming endpoint
  consumed by the signed link (header-free, HMAC + expiry checked).
"""
from __future__ import annotations

import mimetypes
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from minna.domains.catalog import recommender, service, video_ingest
from minna.domains.catalog.signing import (
    PLAY_URL_TTL_SECONDS,
    resolve_local_media_path,
    s3_delete_object,
    s3_upload_file,
    sign_media_url,
    storage_backend_mode,
    verify_media_signature,
)
from minna.shared.contracts import ActorContext, UserRole
from minna.shared.deps import get_current_actor, get_store, require_consented_parent, require_roles
from minna.shared.ledger import resolve_balance_seconds
from minna.shared.store import StateStore, new_id

router = APIRouter(tags=["domain:catalog"])

# Spec 13 T1.2: streaming upload budgets per content type (1MB chunked writes).
STREAM_CHUNK_BYTES = 1024 * 1024
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".m4v"}
VIDEO_MAX_BYTES = 200 * 1024 * 1024
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg"}
AUDIO_MAX_BYTES = 100 * 1024 * 1024
PRINTABLE_EXTS = {".pdf", ".png", ".jpg"}
PRINTABLE_MAX_BYTES = 50 * 1024 * 1024


async def _stream_save(
    upload: UploadFile,
    *,
    allowed_exts: set[str],
    max_bytes: int,
    storage_prefix: str,
    unsupported_code: str,
    too_large_code: str,
) -> tuple[str, int]:
    """Validate extension, then stream to local storage in 1MB chunks.

    Oversized or empty uploads never leave a partial file behind: the target is
    unlinked before the HTTP error is raised, and the storage key is returned
    only for a fully written payload.
    """
    ext = Path(upload.filename or "").suffix.lower()
    if ext not in allowed_exts:
        raise HTTPException(status_code=400, detail={"code": unsupported_code})
    storage_key = f"{storage_prefix}/{new_id('cat')}{ext}"
    dest = resolve_local_media_path(storage_key)
    dest.parent.mkdir(parents=True, exist_ok=True)

    total_bytes = 0
    try:
        with dest.open("wb") as out:
            while True:
                chunk = await upload.read(STREAM_CHUNK_BYTES)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise HTTPException(status_code=413, detail={"code": too_large_code})
                out.write(chunk)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise
    if total_bytes == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail={"code": "FILE_EMPTY"})
    return storage_key, total_bytes


class CatalogItemPublic(BaseModel):
    """Public catalog item shape (storage keys and publish state never leak).

    Spec 16 M-C1: ``cover_url`` is a signed 15-min link (None when the row has
    no cover), ``summary_zh`` / ``summary_en`` are the 30-char course blurbs.
    """

    id: str
    section: str
    category_code: str
    category_label_zh: str
    title_zh: str
    title_en: str
    duration_sec: int
    sort_order: int
    has_printable: bool
    cover_url: str | None = None
    summary_zh: str = ""
    summary_en: str = ""


class HomeCatalogResponse(BaseModel):
    user_id: str
    school_id: str
    remaining_seconds: int
    billing_rule_copy_zh: str
    billing_rule_note_zh: str
    video_category_order: list[str]
    video_library: list[CatalogItemPublic]
    audio_calm: list[CatalogItemPublic]
    toolbox: list[CatalogItemPublic]


class SignedPlayUrlResponse(BaseModel):
    item_id: str
    section: str | None = None
    play_url: str
    printable_url: str | None = None
    expires_in_sec: int
    expires_at: str
    storage_backend: str


class VideoRecommendRequest(BaseModel):
    session_id: str | None = None
    conversation_id: str | None = None
    query: str | None = None
    locale: str = "zh-CN"
    voice_language: str | None = None
    limit: int = 3


class RecommendedVideoItem(BaseModel):
    id: str
    title_zh: str
    title_tw: str
    title_en: str
    category_code: str
    duration_seconds: int
    language: str
    language_fallback: bool
    reason: str
    cover_url: str | None = None
    play_url: str


class VideoRecommendResponse(BaseModel):
    items: list[RecommendedVideoItem]
    query_summary: str


@router.post(
    "/api/v1/catalog/recommend",
    summary="通话后相关视频推荐（三层混合召回 + 跨语种普通话兜底 + fail-closed）",
    response_model=VideoRecommendResponse,
)
def recommend_catalog_videos(
    body: VideoRecommendRequest,
    actor: ActorContext = Depends(get_current_actor),
):
    """Recommend 0-3 relevant Dr. Minna videos based on the parent's session or query."""
    return recommender.recommend_videos(
        user_id=actor.user_id,
        school_id=actor.school_id,
        session_id=body.session_id,
        conversation_id=body.conversation_id,
        query=body.query,
        locale=body.locale,
        voice_language=body.voice_language,
        limit=body.limit,
    )


@router.get(
    "/api/v1/catalog/home",
    summary="家长首页三大内容块（视频/安抚音频/工具箱）+ 余额与计费文案",
    response_model=HomeCatalogResponse,
)
def get_home_catalog(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Return home screen sections: 8 video categories, audio list, toolbox, and balance."""
    service.ensure_catalog_seed(actor.school_id)
    sections = service.grouped_home_sections(actor.school_id, media_user_id=actor.user_id)
    return {
        "user_id": actor.user_id,
        "school_id": actor.school_id,
        "remaining_seconds": resolve_balance_seconds(actor.user_id, store),
        "billing_rule_copy_zh": service.BILLING_RULE_COPY_ZH,
        "billing_rule_note_zh": service.BILLING_RULE_NOTE_ZH,
        "video_category_order": list(service.VIDEO_CATEGORY_ORDER),
        "video_library": sections[service.SECTION_VIDEO],
        "audio_calm": sections[service.SECTION_AUDIO],
        "toolbox": sections[service.SECTION_TOOLBOX],
    }


def _signed_link(storage_key: str | None, user_id: str) -> str | None:
    return sign_media_url(storage_key, user_id, PLAY_URL_TTL_SECONDS)


@router.get(
    "/api/v1/catalog/items/{item_id}/play-url",
    summary="签发 15 分钟有效的播放链接（工具类附带可打印 PDF 链接）",
    response_model=SignedPlayUrlResponse,
)
def get_signed_play_url(
    item_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Issue a 15-minute signed playback URL (and printable PDF URL for tools)."""
    service.ensure_catalog_seed(actor.school_id)
    item = service.get_published_item(item_id, actor.school_id)
    if not item:
        raise HTTPException(status_code=404, detail={"code": "CATALOG_ITEM_NOT_FOUND"})
    if not item.get("cos_key"):
        raise HTTPException(status_code=404, detail={"code": "CATALOG_MEDIA_NOT_READY"})

    exp = int(time.time()) + PLAY_URL_TTL_SECONDS
    return {
        "item_id": item["id"],
        "section": item.get("section"),
        "play_url": _signed_link(item.get("cos_key"), actor.user_id),
        "printable_url": _signed_link(item.get("printable_cos_key"), actor.user_id),
        "expires_in_sec": PLAY_URL_TTL_SECONDS,
        "expires_at": datetime.fromtimestamp(exp, tz=timezone.utc).isoformat(),
        "storage_backend": storage_backend_mode(),
    }


@router.get(
    "/api/v1/catalog/media",
    summary="本地媒体流式端点：凭 HMAC 签名 (key,uid,exp,sig) 免 header 访问，返回文件字节流",
)
def stream_signed_media(key: str, uid: str, exp: int, sig: str):
    """Stream a local storage file for a valid, unexpired signature.

    Deliberately bearer-token-free: ``<video>``/``<audio>``/``<a download>`` tags
    cannot send headers, so the HMAC token bound to (key, uid, exp) is the
    credential. Path containment is enforced against the storage root.
    """
    if not verify_media_signature(key, uid, exp, sig):
        expired = exp > 0 and int(exp) < int(time.time())
        code = "MEDIA_LINK_EXPIRED" if expired else "MEDIA_LINK_INVALID"
        raise HTTPException(status_code=403, detail={"code": code})

    try:
        path: Path = resolve_local_media_path(key)
    except PermissionError:
        raise HTTPException(status_code=403, detail={"code": "MEDIA_PATH_FORBIDDEN"}) from None
    if not path.is_file():
        raise HTTPException(status_code=404, detail={"code": "MEDIA_FILE_NOT_FOUND"})

    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    # Inline disposition keeps <video>/<audio> streaming instead of triggering a
    # download dialog; the PDF download button relies on the `download` attribute.
    return FileResponse(path, media_type=media_type, filename=path.name, content_disposition_type="inline")


async def _stream_save_temp(
    upload: UploadFile,
    *,
    allowed_exts: set[str],
    max_bytes: int,
    dest_dir: Path,
    unsupported_code: str,
    too_large_code: str,
) -> tuple[Path, str, int]:
    """Stream an upload to a temporary file, enforcing extension, size, and non-empty checks."""
    ext = Path(upload.filename or "").suffix.lower()
    if ext not in allowed_exts:
        raise HTTPException(status_code=400, detail={"code": unsupported_code})
    dest = dest_dir / f"upload{ext}"
    total_bytes = 0
    try:
        with dest.open("wb") as out:
            while True:
                chunk = await upload.read(STREAM_CHUNK_BYTES)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise HTTPException(status_code=413, detail={"code": too_large_code})
                out.write(chunk)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise
    if total_bytes == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail={"code": "FILE_EMPTY"})
    return dest, ext, total_bytes


@router.post(
    "/api/v1/admin/catalog/videos",
    summary="管理后台：流式上传教学视频（别名路由）",
)
@router.post(
    "/api/v1/admin/catalog/videos/upload",
    summary="管理后台：流式上传教学视频 MP4/MOV（支持 200MB 大文件，S3 + 自动 ASR/Markdown/向量入库）",
)
async def upload_catalog_video(
    file: UploadFile = File(...),
    category_code: str = Form("emotion_behavior"),
    title_zh: str = Form("育儿示范视频"),
    title_en: str = Form("Parenting Video"),
    duration_sec: int = Form(180),
    auto_ingest: bool = Form(True),
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.OPS)),
):
    """Stream-save an uploaded video (S3 + ffprobe + poster + auto-ingest, or local fallback)."""
    backend = storage_backend_mode()
    upload_id = new_id("cat")
    cover_key: str | None = None
    ingest_result: dict = {
        "asr_status": "skipped",
        "markdown_summary": "",
        "recommend_scenarios": [],
        "embedding_indexed": False,
        "title_zh": title_zh,
        "title_en": title_en,
        "summary_zh": "",
        "summary_en": "",
    }

    if backend == "s3":
        with tempfile.TemporaryDirectory(prefix="minna_vid_up_") as tmp_str:
            tmp_dir = Path(tmp_str)
            local_path, ext, total_bytes = await _stream_save_temp(
                file,
                allowed_exts=VIDEO_EXTS,
                max_bytes=VIDEO_MAX_BYTES,
                dest_dir=tmp_dir,
                unsupported_code="UNSUPPORTED_VIDEO_FORMAT",
                too_large_code="VIDEO_TOO_LARGE",
            )
            final_path = local_path
            final_ext = ext
            if ext == ".mov":
                mp4_path = tmp_dir / f"{upload_id}.mp4"
                if video_ingest.transcode_mov_to_mp4(local_path, mp4_path):
                    final_path = mp4_path
                    final_ext = ".mp4"
                    total_bytes = final_path.stat().st_size

            probed = video_ingest.probe_video_duration(final_path)
            if probed:
                duration_sec = probed

            storage_key = f"uploads/videos/{upload_id}{final_ext}"
            content_type = "video/mp4" if final_ext == ".mp4" else (mimetypes.guess_type(final_path.name)[0] or "video/mp4")
            s3_upload_file(final_path, storage_key, content_type=content_type)

            poster_path = tmp_dir / f"{upload_id}.jpg"
            if video_ingest.extract_poster_jpeg(final_path, poster_path):
                poster_key = f"uploads/_posters/{upload_id}.jpg"
                s3_upload_file(poster_path, poster_key, content_type="image/jpeg")
                cover_key = poster_key

            if auto_ingest:
                ingest_result = video_ingest.run_video_auto_ingest(
                    video_id=upload_id,
                    local_video_path=final_path,
                    s3_key=storage_key,
                    poster_s3_key=cover_key,
                    filename=file.filename or f"{upload_id}{final_ext}",
                    category_code=category_code,
                    title_zh=title_zh,
                    title_en=title_en,
                    duration_sec=duration_sec,
                    tmp_dir=tmp_dir,
                )
    else:
        storage_key, total_bytes = await _stream_save(
            file,
            allowed_exts=VIDEO_EXTS,
            max_bytes=VIDEO_MAX_BYTES,
            storage_prefix="catalog/videos",
            unsupported_code="UNSUPPORTED_VIDEO_FORMAT",
            too_large_code="VIDEO_TOO_LARGE",
        )

    final_title_zh = title_zh.strip() if title_zh and title_zh.strip() != "育儿示范视频" else (ingest_result.get("title_zh") or title_zh)
    final_title_en = title_en.strip() if title_en and title_en.strip() != "Parenting Video" else (ingest_result.get("title_en") or title_en)
    item = service.create_video_item(
        category_code=category_code,
        title_zh=final_title_zh,
        title_en=final_title_en,
        duration_sec=duration_sec,
        cos_key=storage_key,
        cover_key=cover_key,
        summary_zh=ingest_result.get("summary_zh") or "",
        summary_en=ingest_result.get("summary_en") or "",
        school_id=actor.school_id,
        uploader_id=actor.user_id,
        item_id=upload_id,
    )
    return {
        "uploaded": True,
        "bytes": total_bytes,
        "item": service.serialize_item(item, media_user_id=actor.user_id),
        "review_status": item.get("review_status"),
        "play_url": _signed_link(storage_key, actor.user_id),
        "poster_url": _signed_link(cover_key, actor.user_id) if cover_key else None,
        "s3_key": storage_key if backend == "s3" else None,
        "storage_backend": backend,
        "asr_status": ingest_result.get("asr_status"),
        "markdown_summary": ingest_result.get("markdown_summary"),
        "recommend_scenarios": ingest_result.get("recommend_scenarios") or [],
        "embedding_indexed": bool(ingest_result.get("embedding_indexed")),
    }


@router.post(
    "/api/v1/admin/catalog/audio/upload",
    summary="管理后台：流式上传放松音频（「给疲惫的你」，100MB 上限），进入待审核队列",
)
async def upload_catalog_audio(
    file: UploadFile = File(...),
    title_zh: str = Form(...),
    title_en: str = Form(""),
    duration_sec: int = Form(180),
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.OPS)),
):
    """Stream-save a calm audio (1MB chunks) and queue it for review."""
    storage_key, total_bytes = await _stream_save(
        file,
        allowed_exts=AUDIO_EXTS,
        max_bytes=AUDIO_MAX_BYTES,
        storage_prefix="catalog/audio",
        unsupported_code="UNSUPPORTED_AUDIO_FORMAT",
        too_large_code="AUDIO_TOO_LARGE",
    )
    item = service.create_audio_item(
        title_zh=title_zh,
        title_en=title_en,
        duration_sec=duration_sec,
        cos_key=storage_key,
        school_id=actor.school_id,
        uploader_id=actor.user_id,
    )
    return {
        "uploaded": True,
        "bytes": total_bytes,
        "item": service.serialize_item(item),
        "review_status": item.get("review_status"),
        "play_url": _signed_link(storage_key, actor.user_id),
    }


@router.post(
    "/api/v1/admin/catalog/toolbox/upload",
    summary="管理后台：上传工具箱条目（可打印 PDF 必选 + 演示视频可选），进入待审核队列",
)
async def upload_catalog_toolbox(
    printable_file: UploadFile = File(...),
    demo_file: UploadFile | None = File(None),
    title_zh: str = Form(...),
    title_en: str = Form(""),
    duration_sec: int = Form(150),
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.OPS)),
):
    """Stream-save a printable (mandatory) plus optional demo video, queue for review."""
    printable_key, printable_bytes = await _stream_save(
        printable_file,
        allowed_exts=PRINTABLE_EXTS,
        max_bytes=PRINTABLE_MAX_BYTES,
        storage_prefix="catalog/tools",
        unsupported_code="UNSUPPORTED_PRINTABLE_FORMAT",
        too_large_code="PRINTABLE_TOO_LARGE",
    )
    demo_key = ""
    demo_bytes = 0
    if demo_file is not None and (demo_file.filename or "").strip():
        demo_key, demo_bytes = await _stream_save(
            demo_file,
            allowed_exts=VIDEO_EXTS,
            max_bytes=VIDEO_MAX_BYTES,
            storage_prefix="catalog/tools/demo",
            unsupported_code="UNSUPPORTED_DEMO_FORMAT",
            too_large_code="DEMO_TOO_LARGE",
        )
    item = service.create_toolbox_item(
        title_zh=title_zh,
        title_en=title_en,
        duration_sec=duration_sec,
        cos_key=demo_key,
        printable_cos_key=printable_key,
        school_id=actor.school_id,
        uploader_id=actor.user_id,
    )
    return {
        "uploaded": True,
        "bytes": printable_bytes + demo_bytes,
        "item": service.serialize_item(item),
        "review_status": item.get("review_status"),
        "demo_play_url": _signed_link(demo_key, actor.user_id) if demo_key else None,
        "printable_url": _signed_link(printable_key, actor.user_id),
    }


@router.get(
    "/api/v1/admin/catalog/items",
    summary="管理后台：全站内容总表（section + 审核状态筛选 + 签名预览 URL；默认只列已发布）",
)
def list_admin_catalog_items(
    section: str = "all",
    status: str = "published",
    limit: int = 200,
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.REVIEWER, UserRole.OPS)),
):
    """Backoffice inventory with signed preview URLs.

    ``status=published``（默认）keeps the legacy parent-visible view;
    ``status=pending_review|approved|rejected|all`` widens it for the review
    workflow. ``all`` returns every row regardless of state.
    """
    if section not in ("all", *service.SECTION_ORDER, "article"):
        raise HTTPException(status_code=400, detail={"code": "INVALID_SECTION"})
    if status == "published":
        items = service.admin_list_items(actor.school_id)
    elif status == "all":
        items = _admin_list_all(actor.school_id)
    elif status in service.REVIEW_STATUSES:
        items = service.admin_list_items(actor.school_id, review_status=status)
    else:
        raise HTTPException(status_code=400, detail={"code": "INVALID_STATUS"})
    if section != "all":
        if section == "article":
            items = [item for item in items if item.get("content_type") == service.CONTENT_ARTICLE]
        else:
            items = [item for item in items if item.get("section") == section]
    items = items[: max(1, min(limit, 500))]
    entries = [_admin_entry(item, actor) for item in items]
    return {"items": entries, "count": len(entries), "section": section, "status": status}


def _admin_list_all(school_id: str | None) -> list[dict]:
    """Every catalog row for the backoffice, newest first."""
    from sqlalchemy import select

    from minna.db.models import MediaCatalogItem
    from minna.db.session import get_session_factory

    stmt = select(MediaCatalogItem)
    if school_id:
        stmt = stmt.where(
            (MediaCatalogItem.school_id == school_id) | (MediaCatalogItem.school_id.is_(None))
        )
    stmt = stmt.order_by(MediaCatalogItem.created_at.desc(), MediaCatalogItem.id.desc())
    with get_session_factory()() as session:
        return [service._row_dict(row) for row in session.execute(stmt).scalars()]


def _admin_entry(item: dict, actor: ActorContext) -> dict:
    """Serialize one backoffice row: public shape + review fields + previews."""
    entry = service.serialize_item(item, media_user_id=actor.user_id)
    entry.update(
        {
            "review_status": item.get("review_status"),
            "uploader_id": item.get("uploader_id"),
            "reviewer_id": item.get("reviewer_id"),
            "reviewed_at": item.get("reviewed_at").isoformat() if item.get("reviewed_at") else None,
            "review_comment": item.get("review_comment"),
            "self_review": item.get("self_review"),
            "content_type": item.get("content_type") or service.CONTENT_MEDIA,
            "is_published": bool(item.get("is_published")),
            "body_zh": item.get("body_zh"),
        }
    )
    entry["demo_play_url"] = _signed_link(item.get("cos_key"), actor.user_id) if item.get("cos_key") else None
    entry["printable_url"] = (
        _signed_link(item.get("printable_cos_key"), actor.user_id) if item.get("printable_cos_key") else None
    )
    return entry


@router.get(
    "/api/v1/admin/catalog/review-queue",
    summary="管理后台：待审核内容队列（视频/音频/工具/文章四类，含上传人）",
)
def list_catalog_review_queue(
    actor: ActorContext = Depends(require_roles(UserRole.REVIEWER, UserRole.OPS)),
):
    """Pending-review rows across all content kinds, oldest first (C2)."""
    items = service.list_review_queue(actor.school_id)
    return {
        "items": [_admin_entry(item, actor) for item in items],
        "count": len(items),
    }


class CatalogReviewRequest(BaseModel):
    decision: str  # approved / rejected
    comment: str = ""


@router.post(
    "/api/v1/admin/catalog/items/{item_id}/review",
    summary="管理后台：内容审核决定（approved/rejected），上传人不能审自己（超管自审留标记）",
)
def review_catalog_item(
    item_id: str,
    req: CatalogReviewRequest,
    actor: ActorContext = Depends(require_roles(UserRole.REVIEWER, UserRole.OPS)),
):
    """Approve or reject one catalog row (WP3a C1).

    Separation of duties: an uploader cannot review their own upload — except
    the ops super admin, whose decision is stamped ``self_review`` so the
    backoffice can filter it (Q-16).
    """
    if req.decision not in (service.REVIEW_APPROVED, service.REVIEW_REJECTED):
        raise HTTPException(status_code=400, detail={"code": "INVALID_DECISION"})
    item = service.get_item(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "CATALOG_ITEM_NOT_FOUND"})
    if item.get("uploader_id") and item["uploader_id"] == actor.user_id and actor.role != UserRole.OPS:
        raise HTTPException(status_code=403, detail={"code": "SELF_APPROVAL_FORBIDDEN"})
    reviewed = service.review_item(
        item_id,
        reviewer_id=actor.user_id,
        decision=req.decision,
        comment=req.comment,
    )
    return {
        "reviewed": True,
        "item_id": item_id,
        "review_status": reviewed.get("review_status"),
        "is_published": bool(reviewed.get("is_published")),
        "self_review": bool(reviewed.get("self_review")),
        "reviewer_id": reviewed.get("reviewer_id"),
    }


# ---------------------------------------------------------------------------
# WP3b articles (C3/C4): backoffice editor + parent reader (Q-3 图文页)
# ---------------------------------------------------------------------------

class ArticleCreateRequest(BaseModel):
    title_zh: str
    title_en: str = ""
    summary_zh: str = ""
    summary_en: str = ""
    body_zh: str
    cover_key: str | None = None


class ArticleUpdateRequest(BaseModel):
    title_zh: str | None = None
    title_en: str | None = None
    summary_zh: str | None = None
    summary_en: str | None = None
    body_zh: str | None = None
    cover_key: str | None = None


@router.post(
    "/api/v1/admin/catalog/articles",
    summary="管理后台：新建图文文章，进入待审核队列",
)
def create_catalog_article(
    req: ArticleCreateRequest,
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.OPS)),
):
    """Create a long-form article; same pending-review gate as uploads."""
    if not req.body_zh.strip():
        raise HTTPException(status_code=400, detail={"code": "ARTICLE_BODY_REQUIRED"})
    item = service.create_article_item(
        title_zh=req.title_zh,
        title_en=req.title_en,
        summary_zh=req.summary_zh,
        summary_en=req.summary_en,
        body_zh=req.body_zh,
        cover_key=req.cover_key,
        school_id=actor.school_id,
        uploader_id=actor.user_id,
    )
    entry = _admin_entry(item, actor)
    return {"created": True, "item": entry, "review_status": entry["review_status"]}


@router.patch(
    "/api/v1/admin/catalog/articles/{item_id}",
    summary="管理后台：编辑图文文章；内容变更后重新进入待审核",
)
def update_catalog_article(
    item_id: str,
    req: ArticleUpdateRequest,
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.REVIEWER, UserRole.OPS)),
):
    """Edit an article; edits invalidate the previous approval (re-review)."""
    item = service.get_article(item_id, published_only=False)
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "CATALOG_ITEM_NOT_FOUND"})
    updated = service.update_article_item(
        item_id,
        title_zh=req.title_zh,
        title_en=req.title_en,
        summary_zh=req.summary_zh,
        summary_en=req.summary_en,
        body_zh=req.body_zh,
        cover_key=req.cover_key,
    )
    entry = _admin_entry(updated, actor)
    return {"updated": True, "item": entry, "review_status": entry["review_status"]}


@router.get(
    "/api/v1/admin/catalog/articles",
    summary="管理后台：文章全量列表（含审核状态与正文）",
)
def list_admin_articles(
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.REVIEWER, UserRole.OPS)),
):
    """Full article inventory for the editor page."""
    items = service.list_articles(actor.school_id, published_only=False)
    return {"items": [_admin_entry(item, actor) for item in items], "count": len(items)}


@router.get(
    "/api/v1/catalog/articles",
    summary="家长端：已发布的文章列表（不含正文，按时间倒序）",
)
def list_parent_articles(
    actor: ActorContext = Depends(require_consented_parent),
):
    """Parent-side article list: approved+published rows, no bodies."""
    items = service.list_articles(actor.school_id, published_only=True)
    entries = []
    for item in items:
        entry = service.serialize_item(item, media_user_id=actor.user_id)
        entries.append(entry)
    return {"articles": entries, "count": len(entries)}


@router.get(
    "/api/v1/catalog/articles/{item_id}",
    summary="家长端：文章详情（含正文段落）",
)
def get_parent_article(
    item_id: str,
    actor: ActorContext = Depends(require_consented_parent),
):
    """One approved+published article with its body; others 404."""
    item = service.get_article(item_id, published_only=True)
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "CATALOG_ITEM_NOT_FOUND"})
    entry = service.serialize_item(item, media_user_id=actor.user_id)
    entry["body_zh"] = item.get("body_zh") or ""
    return {"article": entry}


@router.get(
    "/api/v1/admin/catalog/items/{item_id}/download-url",
    summary="管理后台：签发 15 分钟有效的附件下载链接（S3 Content-Disposition: attachment）",
)
def get_admin_catalog_download_url(
    item_id: str,
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.REVIEWER, UserRole.OPS)),
):
    """Issue a 15-minute presigned download URL for a catalog item's media file."""
    item = service.get_item(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "CATALOG_ITEM_NOT_FOUND"})
    storage_key = item.get("cos_key") or item.get("printable_cos_key")
    if not storage_key:
        raise HTTPException(status_code=404, detail={"code": "CATALOG_MEDIA_NOT_READY"})
    filename = Path(storage_key).name or f"{item_id}.mp4"
    url = sign_media_url(storage_key, actor.user_id, PLAY_URL_TTL_SECONDS, download_filename=filename)
    return {
        "download_url": url,
        "filename": filename,
        "expires_in_sec": PLAY_URL_TTL_SECONDS,
    }


@router.delete(
    "/api/v1/admin/catalog/items/{item_id}",
    summary="管理后台：下架或硬删除目录条目（同步移除推荐索引与 uploads/ 下的 S3 对象）",
)
def takedown_catalog_item(
    item_id: str,
    hard: bool = False,
    actor: ActorContext = Depends(require_roles(UserRole.OPS, UserRole.REVIEWER)),
):
    """Unpublish (default) or hard-delete (hard=true / ops) a catalog row and sync recommender."""
    item = service.get_item(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "CATALOG_ITEM_NOT_FOUND"})
    cos_key = str(item.get("cos_key") or "")
    cover_key = str(item.get("cover_key") or "")
    if hard and actor.role == UserRole.OPS:
        service.delete_item(item_id)
        if cos_key.startswith("uploads/"):
            s3_delete_object(cos_key)
        if cover_key.startswith("uploads/"):
            s3_delete_object(cover_key)
        video_ingest.remove_video_from_catalog_files(item_id)
    else:
        service.unpublish_item(item_id)
        recommender.invalidate_cache()
    return {
        "deleted": True,
        "taken_down": True,
        "item_id": item_id,
        "section": item.get("section"),
        "title_zh": item.get("title_zh"),
        "is_published": False,
    }
