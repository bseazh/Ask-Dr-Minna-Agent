"""Domain 2: Parent Home Catalog & Toolbox (M3)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from minna.shared.contracts import ActorContext
from minna.shared.deps import get_store, require_consented_parent
from minna.shared.store import StateStore

router = APIRouter(tags=["domain:catalog"])


@router.get("/api/v1/catalog/home")
def get_home_catalog(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Return home screen sections: 8 video categories, audio list, toolbox, and balance."""
    published = [item for item in store.catalog_items if item.get("is_published")]
    return {
        "user_id": actor.user_id,
        "school_id": actor.school_id,
        "remaining_seconds": store.get_balance_seconds(actor.user_id),
        "billing_rule_copy_zh": "每月 20 分钟面对面交流，从你第一次开口说话才开始计时。",
        "video_library": [i for i in published if i["section"] == "video_library"],
        "audio_calm": [i for i in published if i["section"] == "audio_calm"],
        "toolbox": [i for i in published if i["section"] == "toolbox"],
    }


@router.get("/api/v1/catalog/items/{item_id}/play-url")
def get_signed_play_url(
    item_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Issue a short-lived signed COS playback/download URL (skeleton mock)."""
    item = next((i for i in store.catalog_items if i["id"] == item_id and i["is_published"]), None)
    if not item:
        raise HTTPException(status_code=404, detail={"code": "CATALOG_ITEM_NOT_FOUND"})
    return {
        "item_id": item_id,
        "play_url": f"https://cos.ap-guangzhou.myqcloud.com/signed/{item['cos_key']}?exp=900",
        "printable_url": (
            f"https://cos.ap-guangzhou.myqcloud.com/signed/{item['printable_cos_key']}?exp=900"
            if item.get("printable_cos_key")
            else None
        ),
        "expires_in_sec": 900,
    }
