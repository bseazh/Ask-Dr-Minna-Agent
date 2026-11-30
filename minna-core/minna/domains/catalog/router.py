"""Domain 2: Parent Home Catalog & Toolbox (M3).

All catalog browsing is free: no ledger write ever happens in this domain
(Spec 04 red line). Media originals stay in private storage and are only
reachable through 15-minute signed URLs.
"""
from __future__ import annotations

import io
import os
import wave
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Response

from minna.domains.catalog.seed import VIDEO_CATEGORIES, ensure_seed_catalog, ordered_video_items
from minna.domains.catalog.signing import verify_media_token
from minna.domains.catalog.storage import create_storage_adapter
from minna.shared.contracts import ActorContext
from minna.shared.deps import get_store, require_consented_parent
from minna.shared.store import StateStore

router = APIRouter(tags=["domain:catalog"])

MEDIA_ROOT_ENV = "CATALOG_MEDIA_DIR"
DEFAULT_MEDIA_ROOT = "var/catalog_media"

BILLING_RULE_COPY_ZH = (
    "每月有 20 分钟可以和 Dr Minna 的 AI 分身面对面聊。你开始说话时才计时。"
    "用完后，还可以和 AI 分身接着用语音聊。"
)
TOOLBOX_PAUSED_COPY_ZH = "面对面聊天计时已暂停。你可以慢慢看，也可以下载后打印。"


@router.get("/api/v1/catalog/home")
def get_home_catalog(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Return home sections in prototype v1.13 order: videos, audio, toolbox."""
    ensure_seed_catalog(store)
    published = [item for item in store.catalog_items if item.get("is_published")]
    videos = ordered_video_items([i for i in published if i["section"] == "video_library"])
    audio = [i for i in published if i["section"] == "audio_calm"]
    toolbox = [i for i in published if i["section"] == "toolbox"]
    video_categories = [
        {
            "category_code": cat["category_code"],
            "category_label_zh": cat["label_zh"],
            "category_label_en": cat["label_en"],
            "items": [i for i in videos if i["category_code"] == cat["category_code"]],
        }
        for cat in VIDEO_CATEGORIES
    ]
    return {
        "user_id": actor.user_id,
        "school_id": actor.school_id,
        "remaining_seconds": store.get_balance_seconds(actor.user_id),
        "billing_rule_copy_zh": BILLING_RULE_COPY_ZH,
        "toolbox_paused_copy_zh": TOOLBOX_PAUSED_COPY_ZH,
        "video_library": videos,
        "video_categories": video_categories,
        "audio_calm": audio,
        "toolbox": toolbox,
    }


@router.get("/api/v1/catalog/items/{item_id}/play-url")
def get_signed_play_url(
    item_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Issue a 15-minute signed playback/download URL (dual-mode storage).

    Browsing costs nothing: the minute ledger is never touched here (T-04-03).
    """
    ensure_seed_catalog(store)
    item = next((i for i in store.catalog_items if i["id"] == item_id and i.get("is_published")), None)
    if not item:
        raise HTTPException(status_code=404, detail={"code": "CATALOG_ITEM_NOT_FOUND"})
    resolved = create_storage_adapter().resolve(
        item_id=item_id,
        cos_key=item["cos_key"],
        printable_cos_key=item.get("printable_cos_key"),
    )
    return {
        "item_id": item_id,
        "play_url": resolved.play_url,
        "printable_url": resolved.printable_url,
        "expires_in_sec": resolved.expires_in_sec,
        "storage_backend": resolved.backend,
        "degraded": resolved.degraded,
    }


@router.get("/api/v1/catalog/media/signed/{item_id}")
def stream_signed_media(
    item_id: str,
    token: str,
    store: StateStore = Depends(get_store),
):
    """Local storage adapter endpoint: browsers play `<video src>` directly.

    Auth is carried by the HMAC token itself (signature + 900s expiry), so the
    media element needs no Authorization header.
    """
    ensure_seed_catalog(store)
    item = next((i for i in store.catalog_items if i["id"] == item_id), None)
    if not item:
        raise HTTPException(status_code=404, detail={"code": "CATALOG_ITEM_NOT_FOUND"})
    candidates = [item["cos_key"]]
    if item.get("printable_cos_key"):
        candidates.append(item["printable_cos_key"])
    matched_key = next((k for k in candidates if verify_media_token(token, k)), None)
    if not matched_key:
        raise HTTPException(status_code=403, detail={"code": "INVALID_MEDIA_TOKEN"})
    content = read_media_bytes(matched_key)
    if content is None:
        raise HTTPException(status_code=404, detail={"code": "MEDIA_NOT_READY"})
    media, content_type = content
    return Response(content=media, media_type=content_type)


def read_media_bytes(cos_key: str) -> tuple[bytes, str] | None:
    """Serve the real file when present; otherwise generate a local placeholder.

    Videos without a source file honestly report MEDIA_NOT_READY; audio and
    PDF placeholders are valid files so offline E2E can still play/download.
    """
    root = Path(os.environ.get(MEDIA_ROOT_ENV) or DEFAULT_MEDIA_ROOT)
    suffix = Path(cos_key).suffix.lower()
    candidate = (root / cos_key).resolve()
    if candidate.is_file() and str(candidate).startswith(str(root.resolve())):
        content_types = {
            ".mp4": "video/mp4",
            ".mp3": "audio/mpeg",
            ".wav": "audio/wav",
            ".pdf": "application/pdf",
        }
        return candidate.read_bytes(), content_types.get(suffix, "application/octet-stream")
    if suffix == ".pdf":
        return minimal_pdf(), "application/pdf"
    if suffix in (".mp3", ".wav"):
        return silent_wav(), "audio/wav"
    return None


def minimal_pdf() -> bytes:
    """One-page placeholder PDF so toolbox downloads work without real assets."""
    text = "Ask Dr Minna - printable placeholder (replace with real tool PDF)."
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("utf-8")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets: list[int] = []
    for idx, obj in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{idx} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref_at = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n".encode())
    out.write(b"0000000000 65535 f \n")
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF".encode()
    )
    return out.getvalue()


def silent_wav(duration_sec: float = 1.0, sample_rate: int = 8000) -> bytes:
    """Valid silent WAV so offline audio playback does not hard-fail."""
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        frames = b"\x00\x00" * int(duration_sec * sample_rate)
        wav.writeframes(frames)
    return out.getvalue()
