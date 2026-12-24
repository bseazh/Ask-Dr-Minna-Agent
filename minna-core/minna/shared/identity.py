"""Identity & token-revocation helpers shared by every domain (Spec 01/02).

Routers and the dependency layer never branch on a store backend: users come
from the ``users`` table and revocation rides the ``token_invalid_before``
watermark (the memory-mode jti registry was retired in Phase 4).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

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
            "nickname": row.nickname,
            "status": row.status,
            "token_invalid_before": row.token_invalid_before,
        }


def deletion_block_reason(user_id: str) -> str | None:
    """D-F14-2 (ruling R5): why this account must be refused, or ``None``.

    - ``"ACCOUNT_DELETED"`` — the tombstone state: ``users.status == 'deleted'``
      (set once the executed purge is done; Task 10 wires that writer, the
      check itself lives here so every path shares one rule);
    - ``"ACCOUNT_DELETING"`` — an accepted (or already drained) parent
      delete-request exists: accepted-but-not-executed today, ``purged``
      covered for the window between the purge and the tombstone flip;
    - otherwise ``None`` — including submitted-but-not-accepted requests and
      anything export-shaped, which must never lock a parent out.

    Queried by ``user_id`` only: staff accounts never carry parent requests
    and are never tombstoned, so no role branch is needed here.
    """
    from minna.db.models import DeletionRequest, User

    with get_session_factory()() as session:
        row = session.get(User, user_id)
        if row is not None and row.status == "deleted":
            return "ACCOUNT_DELETED"
        blocked = session.execute(
            select(DeletionRequest.id)
            .where(
                DeletionRequest.user_id == user_id,
                DeletionRequest.trigger == "parent_request",
                DeletionRequest.request_type == "delete",
                DeletionRequest.status.in_(("accepted", "purged")),
            )
            .limit(1)
        ).scalar()
        return "ACCOUNT_DELETING" if blocked is not None else None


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
