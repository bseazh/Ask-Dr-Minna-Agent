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

from fastapi import APIRouter, Depends, HTTPException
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
from minna.shared.contracts import ActorContext
from minna.shared.deps import get_store, require_consented_parent
from minna.shared.ledger import resolve_balance_seconds
from minna.shared.store import StateStore

router = APIRouter(tags=["domain:catalog"])


class CatalogItemPublic(BaseModel):
    """Public catalog item shape (storage keys and publish state never leak)."""

    id: str
    section: str
    category_code: str
    category_label_zh: str
    title_zh: str
    title_en: str
    duration_sec: int
    sort_order: int
    has_printable: bool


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
    sections = service.grouped_home_sections(actor.school_id)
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
