"""Short-lived signed media links for catalog playback/download (Spec 04 Step 2).

Dual-mode, selected by ``STORAGE_BACKEND`` at call time:

- ``local`` (default) -> HMAC-SHA256 token bound to (storage_key, user_id, exp)
  consumed by ``GET /api/v1/catalog/media``. The browser hits this URL directly
  from ``<video>`` / ``<audio>`` / ``<a download>`` tags, so it must stay
  header-free: the signature *is* the credential.
- ``cos``   -> real Tencent COS XML-API presigned GET URL (Spec 04 redline #3:
  originals live in private storage and are only reachable through a 15-minute
  link). Degrades to ``local`` automatically when COS_* env is missing.

Links never touch the minute ledger: browsing is always free (Spec 04 redline).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

PLAY_URL_TTL_SECONDS = 900  # Spec 04: 15 minutes, fixed contract.

_DEFAULT_SIGNING_SECRET = "minna-dev-media-signing-secret"
_LOCAL_STORAGE_ROOT = "/tmp/minna_storage"


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def signing_secret() -> str:
    return _env("MINNA_MEDIA_SIGNING_SECRET", _DEFAULT_SIGNING_SECRET)


def storage_backend_mode() -> str:
    """``cos`` only when selected *and* fully credentialed, else ``local``."""
    if _env("STORAGE_BACKEND", "local") != "cos":
        return "local"
    if _env("COS_BUCKET") and _env("COS_SECRET_ID") and _env("COS_SECRET_KEY"):
        return "cos"
    return "local"


# ---------------------------------------------------------------------------
# Local mode: HMAC token + /catalog/media endpoint pair
# ---------------------------------------------------------------------------

def _signature(storage_key: str, user_id: str, exp: int) -> str:
    payload = f"{storage_key}\n{user_id}\n{exp}".encode("utf-8")
    return hmac.new(signing_secret().encode("utf-8"), payload, hashlib.sha256).hexdigest()


def issue_media_signature(storage_key: str, user_id: str, ttl: int = PLAY_URL_TTL_SECONDS) -> dict[str, Any]:
    """Return the query payload consumed by ``GET /api/v1/catalog/media``."""
    exp = int(time.time()) + max(1, int(ttl))
    return {"key": storage_key, "uid": user_id, "exp": exp, "sig": _signature(storage_key, user_id, exp)}


def expired_media_signature(storage_key: str, user_id: str, age_seconds: int = 60) -> dict[str, Any]:
    """Correctly signed but already-expired payload (drives the 403 branch in tests)."""
    exp = int(time.time()) - abs(int(age_seconds))
    return {"key": storage_key, "uid": user_id, "exp": exp, "sig": _signature(storage_key, user_id, exp)}


def verify_media_signature(storage_key: str, user_id: str, exp: int, sig: str) -> bool:
    """Constant-time check of expiry + signature; unknown-shaped input -> False."""
    if not sig or not user_id or exp <= 0:
        return False
    if int(exp) < int(time.time()):
        return False
    return hmac.compare_digest(_signature(storage_key, user_id, int(exp)), sig)


def local_media_url(storage_key: str, user_id: str, ttl: int = PLAY_URL_TTL_SECONDS) -> str:
    """Root-relative signed URL; clients prepend their business-api base."""
    signed = issue_media_signature(storage_key, user_id, ttl)
    query = urlencode({"key": signed["key"], "uid": signed["uid"], "exp": signed["exp"], "sig": signed["sig"]})
    return f"/api/v1/catalog/media?{query}"


def local_storage_root() -> Path:
    return Path(_env("MINNA_STORAGE_LOCAL_DIR", _LOCAL_STORAGE_ROOT)).resolve()


def resolve_local_media_path(storage_key: str) -> Path:
    """Resolve a storage key inside the local root, refusing any escape.

    Raises ``PermissionError`` when the key would leave the storage root
    (directory traversal, absolute path, symlink escape) so the router can map
    it to 403.
    """
    root = local_storage_root()
    if "\x00" in storage_key or "\\" in storage_key:
        raise PermissionError("storage key contains forbidden characters")
    if storage_key.startswith("/"):
        # Absolute keys are never issued by play-url; treat them as traversal.
        raise PermissionError("absolute storage keys are rejected")
    candidate = (root / storage_key.lstrip("/")).resolve()
    root_str = str(root)
    if candidate != root and not str(candidate).startswith(root_str + os.sep):
        raise PermissionError("storage key escapes storage root")
    return candidate


# ---------------------------------------------------------------------------
# COS mode: XML-API presigned GET (no SDK dependency, same wire format)
# ---------------------------------------------------------------------------

def _sha1_hex(value: str) -> str:
    return hashlib.sha1(value.encode("utf-8")).hexdigest()


def cos_presigned_get_url(storage_key: str, ttl: int = PLAY_URL_TTL_SECONDS) -> str:
    """Build a COS presigned download URL with the official sha1 signature scheme."""
    bucket = _env("COS_BUCKET")
    secret_id = _env("COS_SECRET_ID")
    secret_key = _env("COS_SECRET_KEY")
    region = _env("COS_REGION", "ap-guangzhou")
    now = int(time.time())
    key_time = f"{now};{now + max(1, int(ttl))}"
    # COS canonical request: method, uri-path, params, headers (empty lists here).
    sign_string = f"get\n/{quote(storage_key)}\n\n\n"
    string_to_sign = f"sha1\n{key_time}\n{_sha1_hex(sign_string)}\n"
    signature = hmac.new(secret_key.encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha1).hexdigest()
    query = urlencode(
        {
            "q-sign-algorithm": "sha1",
            "q-ak": secret_id,
            "q-sign-time": key_time,
            "q-key-time": key_time,
            "q-header-list": "",
            "q-url-param-list": "",
            "q-signature": signature,
        }
    )
    return f"https://{bucket}.cos.{region}.myqcloud.com/{quote(storage_key)}?{query}"
