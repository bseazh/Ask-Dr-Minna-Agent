"""HMAC signing for short-lived (15 min) direct-play media URLs (Spec 04 red line 3).

Originals live in private storage; browsers only ever receive a signed URL
valid for `PLAY_URL_TTL_SECONDS` (900s). Stdlib-only so offline suites run.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time
from urllib.parse import quote, urlencode

SIGNING_SECRET_ENV = "CATALOG_SIGNING_SECRET"
DEV_FALLBACK_SECRET = "dev-only-media-secret"
PLAY_URL_TTL_SECONDS = 900


def _secret() -> bytes:
    return (os.environ.get(SIGNING_SECRET_ENV) or DEV_FALLBACK_SECRET).encode("utf-8")


def _signature(payload: str) -> str:
    return hmac.new(_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def sign_media_token(cos_key: str, now: float | None = None, ttl_seconds: int = PLAY_URL_TTL_SECONDS) -> str:
    """Build `<exp>.<sig>` token bound to the storage key."""
    exp = int((now if now is not None else time.time()) + ttl_seconds)
    payload = f"{exp}:{cos_key}"
    return f"{exp}.{_signature(payload)}"


def verify_media_token(token: str, cos_key: str, now: float | None = None) -> bool:
    """Constant-time check of signature and expiry for a media token."""
    try:
        exp_raw, sig = token.split(".", 1)
        exp = int(exp_raw)
    except ValueError:
        return False
    current = int(now if now is not None else time.time())
    if exp <= current:
        return False
    expected = _signature(f"{exp}:{cos_key}")
    return hmac.compare_digest(sig, expected)


def signed_play_url(item_id: str, cos_key: str, now: float | None = None) -> tuple[str, int]:
    """Return (local signed URL, expires_in_sec) for the local storage adapter."""
    ttl = PLAY_URL_TTL_SECONDS
    token = sign_media_token(cos_key, now=now, ttl_seconds=ttl)
    path = f"/api/v1/catalog/media/signed/{quote(item_id, safe='')}?{urlencode({'token': token})}"
    return path, ttl
