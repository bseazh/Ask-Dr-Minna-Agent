"""Short-lived signed media links for catalog playback/download (Spec 04 Step 2).

Multi-backend, selected by ``STORAGE_BACKEND`` (or ``MINNA_MEDIA_STORAGE``) at call time:

- ``local`` (default) -> HMAC-SHA256 token bound to (storage_key, user_id, exp)
  consumed by ``GET /api/v1/catalog/media``. The browser hits this URL directly
  from ``<video>`` / ``<audio>`` / ``<a download>`` tags, so it must stay
  header-free: the signature *is* the credential.
- ``cos``   -> real Tencent COS XML-API presigned GET URL (Spec 04 redline #3:
  originals live in private storage and are only reachable through a 15-minute
  link). Degrades to ``local`` automatically when COS_* env is missing.
- ``s3``    -> real AWS S3 SigV4 (``AWS4-HMAC-SHA256``) presigned GET URL
  (pure-Python stdlib, no boto3 required, default region ``ap-east-1``).
  Degrades to ``local`` automatically when S3_* / AWS_* creds are missing.

Links never touch the minute ledger: browsing is always free (Spec 04 redline).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time
from datetime import datetime, timezone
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


def _s3_credentials() -> tuple[str, str, str, str, str]:
    bucket = _env("S3_BUCKET")
    region = _env("S3_REGION") or _env("AWS_REGION") or "ap-east-1"
    access_key = _env("S3_ACCESS_KEY_ID") or _env("AWS_ACCESS_KEY_ID")
    secret_key = _env("S3_SECRET_ACCESS_KEY") or _env("AWS_SECRET_ACCESS_KEY")
    session_token = _env("S3_SESSION_TOKEN") or _env("AWS_SESSION_TOKEN")
    return bucket, region, access_key, secret_key, session_token


def _boto3_available() -> bool:
    try:
        import boto3  # noqa: F401
        return True
    except ImportError:
        return False


def storage_backend_mode() -> str:
    """``s3`` or ``cos`` only when selected *and* usable, else ``local``."""
    requested = (_env("STORAGE_BACKEND") or _env("MINNA_MEDIA_STORAGE") or "local").lower()
    if requested == "s3":
        bucket, _region, access_key, secret_key, _token = _s3_credentials()
        if bucket and ((access_key and secret_key) or _boto3_available()):
            return "s3"
        return "local"
    if requested == "cos":
        if _env("COS_BUCKET") and _env("COS_SECRET_ID") and _env("COS_SECRET_KEY"):
            return "cos"
        return "local"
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


# ---------------------------------------------------------------------------
# S3 mode: AWS Signature Version 4 presigned GET (pure Python, no boto3)
# ---------------------------------------------------------------------------

def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _s3_signing_key(secret_key: str, date_stamp: str, region: str, service: str = "s3") -> bytes:
    k_date = _hmac_sha256(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    return _hmac_sha256(k_service, "aws4_request")


def _s3_client():
    import boto3
    from botocore.config import Config

    _bucket, region, access_key, secret_key, session_token = _s3_credentials()
    kwargs: dict[str, Any] = {
        "region_name": region,
        "endpoint_url": f"https://s3.{region}.amazonaws.com",
        "config": Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
    }
    if access_key and secret_key:
        kwargs["aws_access_key_id"] = access_key
        kwargs["aws_secret_access_key"] = secret_key
        if session_token:
            kwargs["aws_session_token"] = session_token
    return boto3.client("s3", **kwargs)


def s3_upload_file(local_path: Path, storage_key: str, content_type: str = "application/octet-stream") -> str:
    """Upload a local file to S3_BUCKET using EC2 IAM role or configured keys."""
    bucket, _region, _ak, _sk, _st = _s3_credentials()
    if not bucket:
        raise RuntimeError("S3_BUCKET is not configured")
    clean_key = storage_key.lstrip("/")
    client = _s3_client()
    client.upload_file(
        str(local_path),
        bucket,
        clean_key,
        ExtraArgs={"ContentType": content_type},
    )
    return clean_key


def s3_delete_object(storage_key: str) -> bool:
    """Delete an S3 object ONLY under the ``uploads/`` prefix (keeps ``raw/`` archive immutable)."""
    clean_key = (storage_key or "").lstrip("/")
    if not clean_key.startswith("uploads/"):
        return False
    bucket, _region, _ak, _sk, _st = _s3_credentials()
    if not bucket or not _boto3_available():
        return False
    try:
        client = _s3_client()
        client.delete_object(Bucket=bucket, Key=clean_key)
        return True
    except Exception:
        return False


def s3_presigned_get_url(
    storage_key: str,
    ttl: int = PLAY_URL_TTL_SECONDS,
    *,
    now: datetime | None = None,
    download_filename: str | None = None,
) -> str:
    """Build an AWS S3 SigV4 presigned GET URL.

    Uses ``boto3`` with the regional virtual-hosted endpoint (required for opt-in
    regions like ``ap-east-1``) when static keys are absent so EC2 IAM instance
    profiles (IMDSv2) work automatically with zero static secrets; falls back to
    pure-Python stdlib SigV4 when static keys are configured or ``boto3`` is not
    installed.
    """
    bucket, region, access_key, secret_key, session_token = _s3_credentials()
    expires = max(1, min(604800, int(ttl)))
    clean_key = storage_key.lstrip("/")

    # Prefer boto3 when no static env keys are provided (EC2 IAM role / IMDSv2).
    if now is None and (not access_key or not secret_key) and _boto3_available():
        client = _s3_client()
        params: dict[str, Any] = {"Bucket": bucket, "Key": clean_key}
        if download_filename:
            safe_name = download_filename.replace('"', "")
            params["ResponseContentDisposition"] = f'attachment; filename="{safe_name}"'
        return client.generate_presigned_url(
            "get_object",
            Params=params,
            ExpiresIn=expires,
        )

    ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    amz_date = ts.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = ts.strftime("%Y%m%d")

    host = f"{bucket}.s3.{region}.amazonaws.com"
    canonical_uri = "/" + quote(clean_key, safe="/-_.~")
    credential_scope = f"{date_stamp}/{region}/s3/aws4_request"

    params: list[tuple[str, str]] = [
        ("X-Amz-Algorithm", "AWS4-HMAC-SHA256"),
        ("X-Amz-Credential", f"{access_key}/{credential_scope}"),
        ("X-Amz-Date", amz_date),
        ("X-Amz-Expires", str(expires)),
        ("X-Amz-SignedHeaders", "host"),
    ]
    if download_filename:
        safe_name = download_filename.replace('"', "")
        params.append(("response-content-disposition", f'attachment; filename="{safe_name}"'))
    if session_token:
        params.append(("X-Amz-Security-Token", session_token))
    params.sort(key=lambda item: item[0])

    canonical_querystring = "&".join(
        f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}" for k, v in params
    )
    canonical_headers = f"host:{host}\n"
    canonical_request = (
        f"GET\n{canonical_uri}\n{canonical_querystring}\n"
        f"{canonical_headers}\nhost\nUNSIGNED-PAYLOAD"
    )
    request_hash = hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()
    string_to_sign = f"AWS4-HMAC-SHA256\n{amz_date}\n{credential_scope}\n{request_hash}"
    signing_key = _s3_signing_key(secret_key, date_stamp, region, "s3")
    signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    return f"https://{host}{canonical_uri}?{canonical_querystring}&X-Amz-Signature={signature}"


def sign_media_url(
    storage_key: str | None,
    user_id: str,
    ttl: int = PLAY_URL_TTL_SECONDS,
    *,
    download_filename: str | None = None,
) -> str | None:
    """Issue a signed playback/download URL using the active storage backend."""
    if not storage_key:
        return None
    mode = storage_backend_mode()
    if mode == "s3":
        return s3_presigned_get_url(storage_key, ttl, download_filename=download_filename)
    if mode == "cos":
        return cos_presigned_get_url(storage_key, ttl)
    return local_media_url(storage_key, user_id, ttl)
