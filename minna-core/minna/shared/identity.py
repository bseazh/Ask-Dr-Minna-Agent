"""Identity & token-revocation helpers shared by every domain (Spec 01/02).

Routers and the dependency layer never branch on a store backend: users come
from the ``users`` table and revocation rides the ``token_invalid_before``
watermark (the memory-mode jti registry was retired in Phase 4).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from minna.db.session import get_session_factory


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def lookup_user(user_id: str) -> dict[str, Any] | None:
    """Load a user row as a plain dict."""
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


def register_token_jti(jti: str, user_id: str) -> None:
    """No-op kept for call-site compatibility.

    Stateless revocation uses ``users.token_invalid_before``; per-jti tracking
    only ever existed for the retired memory backend.
    """
    return None


def revoke_all_user_tokens(user_id: str) -> None:
    """Revoke every active token of the user by moving the watermark to now."""
    from minna.db.models import User

    with get_session_factory()() as session:
        row = session.get(User, user_id)
        if row is not None:
            row.token_invalid_before = utcnow()
            session.commit()


def token_is_revoked(claims: dict[str, Any], user_row: dict[str, Any] | None) -> bool:
    """A token dies when the user's watermark moved past its ``iat``."""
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
    return False
