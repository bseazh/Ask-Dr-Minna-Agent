"""JWT signing/verification for parent tokens (M1/M2, Spec 02 Step 2).

Tokens are HS256 JWTs with `sub` / `jti` / `exp` claims. A signed token is
still registered in the in-memory (later: PostgreSQL) token registry so that
`/consent/withdraw` can revoke every active token immediately - stateless JWT
alone cannot satisfy the revocation red line.

`AUTH_SECRET` switches the signing key without code changes; the dev default
keeps offline/local test suites runnable (dual-mode degradation rule).
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any

import jwt

AUTH_SECRET_ENV = "AUTH_SECRET"
AUTH_TTL_ENV = "AUTH_TOKEN_TTL_SECONDS"
DEV_FALLBACK_SECRET = "dev-only-secret-rotate-in-production"
DEFAULT_TTL_SECONDS = 7 * 24 * 3600


@dataclass(frozen=True)
class TokenClaims:
    user_id: str
    jti: str
    expires_at: int


def _secret() -> str:
    return os.environ.get(AUTH_SECRET_ENV) or DEV_FALLBACK_SECRET


def ttl_seconds() -> int:
    raw = os.environ.get(AUTH_TTL_ENV)
    try:
        return max(60, int(raw)) if raw else DEFAULT_TTL_SECONDS
    except ValueError:
        return DEFAULT_TTL_SECONDS


def issue_token(user_id: str, now: float | None = None) -> tuple[str, TokenClaims]:
    """Sign an HS256 JWT; returns (encoded_token, claims)."""
    issued_at = int(now if now is not None else time.time())
    expires_at = issued_at + ttl_seconds()
    claims = TokenClaims(user_id=user_id, jti=f"jti_{user_id}_{issued_at}", expires_at=expires_at)
    payload = {
        "sub": user_id,
        "jti": claims.jti,
        "iat": issued_at,
        "exp": expires_at,
        "iss": "minna-core",
    }
    encoded = jwt.encode(payload, _secret(), algorithm="HS256")
    return encoded, claims


def verify_token(token: str, now: float | None = None) -> TokenClaims:
    """Verify signature + expiry; raises jwt.PyJWTError on any failure."""
    payload: dict[str, Any] = jwt.decode(
        token,
        _secret(),
        algorithms=["HS256"],
        issuer="minna-core",
        options={"require": ["sub", "jti", "exp"]},
    )
    return TokenClaims(
        user_id=str(payload["sub"]),
        jti=str(payload["jti"]),
        expires_at=int(payload["exp"]),
    )


def is_expired(claims: TokenClaims, now: float | None = None) -> bool:
    current = int(now if now is not None else time.time())
    return claims.expires_at <= current
