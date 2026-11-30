"""Identity & token-revocation seam shared by every domain (Spec 01/02).

Unifies the two persistence backends so routers and the dependency layer never
branch on ``MINNA_STORE_BACKEND`` themselves:

- memory mode   -> ``StateStore`` dicts + jti revocation registry
- postgres mode -> ``users`` table + ``token_invalid_before`` watermark
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from minna.db.session import get_session_factory, is_pg_enabled
from minna.shared.store import default_store

_MEMORY_JTI_KEY = "jwt_jti_index"  # jti -> user_id inside the memory store


def _jti_index() -> dict[str, str]:
    return default_store.extra.setdefault(_MEMORY_JTI_KEY, {})


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def lookup_user(user_id: str) -> dict[str, Any] | None:
    """Load a user row as a plain dict from the active backend."""
    if is_pg_enabled():
        from minna.db.models import User

        with get_session_factory()() as session:
            row = session.get(User, user_id)
            if row is None:
                return None
            return {
                "id": row.id,
                "school_id": row.school_id,
                "phone_e164": row.phone_e164,
                "role": row.role,
                "consent_version": row.consent_version,
                "status": row.status,
                "token_invalid_before": row.token_invalid_before,
            }
    return default_store.users.get(user_id)


def register_token_jti(jti: str, user_id: str) -> None:
    """Track a JWT in memory mode so withdraw/revoke stays testable without PG."""
    _jti_index()[jti] = user_id


def revoke_all_user_tokens(user_id: str) -> None:
    """Revoke every active token of the user on the active backend."""
    if is_pg_enabled():
        from minna.db.models import User

        with get_session_factory()() as session:
            row = session.get(User, user_id)
            if row is not None:
                row.token_invalid_before = utcnow()
                session.commit()
        return
    index = _jti_index()
    for jti in [j for j, uid in index.items() if uid == user_id]:
        index.pop(jti, None)
    for tok in [t for t, uid in default_store.tokens.items() if uid == user_id]:
        default_store.tokens.pop(tok, None)


def token_is_revoked(claims: dict[str, Any], user_row: dict[str, Any] | None) -> bool:
    """A token dies when (a) its jti was revoked, or (b) user's watermark moved past iat."""
    if user_row is None:
        return True
    watermark = user_row.get("token_invalid_before")
    if watermark is not None:
        if isinstance(watermark, str):
            try:
                watermark = datetime.fromisoformat(watermark)
            except ValueError:
                watermark = None
        if watermark is not None:
            if watermark.tzinfo is None:
                watermark = watermark.replace(tzinfo=timezone.utc)
            iat = claims.get("iat")
            if iat is None:
                return True
            if datetime.fromtimestamp(int(iat), tz=timezone.utc) < watermark:
                return True
    if not is_pg_enabled():
        jti = claims.get("jti")
        index = _jti_index()
        # Memory mode: if JWTs have been issued, an unregistered jti is a revoked token.
        if jti and index and jti not in index:
            return True
    return False
