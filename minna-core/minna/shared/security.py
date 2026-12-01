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


def jwt_secret() -> str:
    # Dev-only fallback; RFC 7518 requires >=32 bytes for HS256 so local runs and
    # tests stay free of PyJWT InsecureKeyLengthWarning. Production must override
    # MINNA_JWT_SECRET via the private dir env files.
    return os.environ.get("MINNA_JWT_SECRET", "dev-secret-ask-dr-minna-0123456789abcdef")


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
