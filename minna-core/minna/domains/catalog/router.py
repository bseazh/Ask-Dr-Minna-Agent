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
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from minna.domains.catalog import service
from minna.domains.catalog.signing import (
    PLAY_URL_TTL_SECONDS,
    cos_presigned_get_url,
    local_media_url,
    resolve_local_media_path,
    storage_backend_mode,
    verify_media_signature,
)
from minna.shared.contracts import ActorContext, UserRole
from minna.shared.deps import get_store, require_consented_parent, require_roles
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
    if not storage_key:
        return None
    if storage_backend_mode() == "cos":
        return cos_presigned_get_url(storage_key, PLAY_URL_TTL_SECONDS)
    return local_media_url(storage_key, user_id, PLAY_URL_TTL_SECONDS)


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


@router.post(
    "/api/v1/admin/catalog/videos/upload",
    summary="管理后台：流式上传教学视频 MP4（支持 100MB+ 大文件）并立即发布到指定育儿分类",
)
async def upload_catalog_video(
    file: UploadFile = File(...),
    category_code: str = Form("emotion_behavior"),
    title_zh: str = Form("育儿示范视频"),
    title_en: str = Form("Parenting Video"),
    duration_sec: int = Form(180),
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.OPS)),
):
    """Stream-save an uploaded video to local storage and publish into the video catalog."""
    storage_key, total_bytes = await _stream_save(
        file,
        allowed_exts=VIDEO_EXTS,
        max_bytes=VIDEO_MAX_BYTES,
        storage_prefix="catalog/videos",
        unsupported_code="UNSUPPORTED_VIDEO_FORMAT",
        too_large_code="VIDEO_TOO_LARGE",
    )
    item = service.create_video_item(
        category_code=category_code,
        title_zh=title_zh,
        title_en=title_en,
        duration_sec=duration_sec,
        cos_key=storage_key,
        school_id=actor.school_id,
    )
    return {
        "uploaded": True,
        "bytes": total_bytes,
        "item": service.serialize_item(item),
        "play_url": _signed_link(storage_key, actor.user_id),
    }


@router.post(
    "/api/v1/admin/catalog/audio/upload",
    summary="管理后台：流式上传放松音频（「给疲惫的你」，100MB 上限）并立即发布",
)
async def upload_catalog_audio(
    file: UploadFile = File(...),
    title_zh: str = Form(...),
    title_en: str = Form(""),
    duration_sec: int = Form(180),
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.OPS)),
):
    """Stream-save a calm audio (1MB chunks) and publish it into audio_calm."""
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
    )
    return {
        "uploaded": True,
        "bytes": total_bytes,
        "item": service.serialize_item(item),
        "play_url": _signed_link(storage_key, actor.user_id),
    }


@router.post(
    "/api/v1/admin/catalog/toolbox/upload",
    summary="管理后台：上传工具箱条目（可打印 PDF 必选 + 演示视频可选）并立即发布",
)
async def upload_catalog_toolbox(
    printable_file: UploadFile = File(...),
    demo_file: UploadFile | None = File(None),
    title_zh: str = Form(...),
    title_en: str = Form(""),
    duration_sec: int = Form(150),
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.OPS)),
):
    """Stream-save a printable (mandatory) plus optional demo video, publish the tool."""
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
    )
    return {
        "uploaded": True,
        "bytes": printable_bytes + demo_bytes,
        "item": service.serialize_item(item),
        "demo_play_url": _signed_link(demo_key, actor.user_id) if demo_key else None,
        "printable_url": _signed_link(printable_key, actor.user_id),
    }


@router.get(
    "/api/v1/admin/catalog/items",
    summary="管理后台：全站已上传内容总表（section 筛选 + 签名预览 URL）",
)
def list_admin_catalog_items(
    section: str = "all",
    limit: int = 200,
    actor: ActorContext = Depends(require_roles(UserRole.UPLOADER, UserRole.REVIEWER, UserRole.OPS)),
):
    """Backoffice inventory of published items with signed preview URLs."""
    if section not in ("all", *service.SECTION_ORDER):
        raise HTTPException(status_code=400, detail={"code": "INVALID_SECTION"})
    items = service.list_published_items(actor.school_id)
    if section != "all":
        items = [item for item in items if item.get("section") == section]
    items = items[: max(1, min(limit, 500))]
    entries = []
    for item in items:
        entry = service.serialize_item(item, media_user_id=actor.user_id)
        entry["demo_play_url"] = _signed_link(item.get("cos_key"), actor.user_id) if item.get("cos_key") else None
        entry["printable_url"] = (
            _signed_link(item.get("printable_cos_key"), actor.user_id) if item.get("printable_cos_key") else None
        )
        entries.append(entry)
    return {"items": entries, "count": len(entries), "section": section}


@router.delete(
    "/api/v1/admin/catalog/items/{item_id}",
    summary="管理后台：下架目录条目（is_published=False，家长端立即可见下架）",
)
def takedown_catalog_item(
    item_id: str,
    actor: ActorContext = Depends(require_roles(UserRole.OPS, UserRole.REVIEWER)),
):
    """Soft takedown: published=False synchronously, before the response is written."""
    item = service.get_item(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "CATALOG_ITEM_NOT_FOUND"})
    service.unpublish_item(item_id)
    return {
        "taken_down": True,
        "item_id": item_id,
        "section": item.get("section"),
        "title_zh": item.get("title_zh"),
        "is_published": False,
    }
