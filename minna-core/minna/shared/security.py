"""JWT issuing/verification shared by auth flows and the API dependency layer.

Spec 02 Step 2 replaces opaque in-memory tokens with signed JWTs. Revocation uses
a per-user ``token_invalid_before`` watermark so no extra table is needed; the
in-memory backend keeps a jti registry so unit tests behave identically.
"""
from __future__ import annotations

import os
import time
import uuid
from typing import Any

import jwt

JWT_ALGORITHM = "HS256"
JWT_TTL_SECONDS = 12 * 3600

# FR-006 / D-13: the built-in fallback is a DEV-ONLY convenience. When the
# process claims to be production (``MINNA_ENV=production``), a default secret
# would let anyone forge parent JWTs, so startup must fail loudly instead.
# Deploy sets MINNA_ENV=production plus a real MINNA_JWT_SECRET in the private
# dir env files; the FR-007 redline check verifies both.
_DEV_JWT_SECRET = "dev-secret-ask-dr-minna-0123456789abcdef"


def is_production_env() -> bool:
    return os.environ.get("MINNA_ENV", "").strip().lower() == "production"


def jwt_secret() -> str:
    secret = os.environ.get("MINNA_JWT_SECRET", "").strip()
    if secret:
        return secret
    if is_production_env():
        raise RuntimeError(
            "MINNA_JWT_SECRET must be set when MINNA_ENV=production; "
            "the built-in dev secret is not a fallback in production"
        )
    # Dev/test fallback keeps local runs and the memory-mode test suite green;
    # RFC 7518 requires >=32 bytes for HS256 so local runs stay warning-free.
    return _DEV_JWT_SECRET


def looks_like_jwt(token: str) -> bool:
    return token.count(".") == 2


def create_access_token(user: dict[str, Any]) -> str:
    now = int(time.time())
    payload = {
        "sub": user["id"],
        "school": user.get("school_id") or "sz_pilot",
        "role": user.get("role") or "parent",
        "phone": user.get("phone_e164"),
        "consent": user.get("consent_version"),
        "iat": now,
        "exp": now + JWT_TTL_SECONDS,
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, jwt_secret(), algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any] | None:
    try:
        payload = jwt.decode(token, jwt_secret(), algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError:
        return None
    if not isinstance(payload, dict) or not payload.get("sub"):
        return None
    return payload
