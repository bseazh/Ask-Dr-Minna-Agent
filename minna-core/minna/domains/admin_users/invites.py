"""School invite codes (WP2 step 6 / spec A9-4, A9-5).

The invite code is the proof-of-school at registration: 8 unambiguous
characters (``23456789ABCDEFGHJKLMNPQRSTUVWXYZ`` — no 0/O/1/I), generated with
``secrets``, compared case-insensitively. A school holds exactly one ``active``
code at a time; creating a new one retires the previous code by disabling it,
and used-out or disabled codes stay as records forever.

Redeem is one atomic conditional UPDATE inside the caller's transaction
(``used_count < max_uses`` AND active AND not expired), so concurrent
registrations can never oversubscribe the quota: PostgreSQL's row lock
serialises the increments and exactly ``max_uses`` of them win. A 0-rowcount
redeem re-reads the row to classify the rejection into
``INVALID_INVITE_CODE`` / ``INVITE_EXPIRED`` / ``INVITE_EXHAUSTED``.

Logs carry nothing but codes' hashes — never a parent's phone or password.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select, update

from minna.db.models import SchoolInvite
from minna.db.session import get_session_factory
from minna.domains.auth_consent.service import ServiceError
from minna.shared.store import new_id

CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
CODE_LENGTH = 8
STATUS_ACTIVE = "active"
STATUS_DISABLED = "disabled"

# Bounded retries only to make a code collision provably impossible; with
# 32^8 (~1.1e12) codes the expected collisions are nil.
_CODE_ATTEMPTS = 10


def generate_invite_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def normalize_code(raw_code: str) -> str:
    """Codes compare case-insensitively and ignore surrounding whitespace."""
    return (raw_code or "").strip().upper()


def create_invite(
    store,
    *,
    school_id: str,
    max_uses: int,
    ttl_days: int = 30,
    created_by: str | None = None,
) -> dict[str, Any]:
    """Create the school's new active code; any previously active one retires."""
    if max_uses < 1:
        raise ServiceError(400, "INVALID_INVITE_QUOTA")
    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=ttl_days) if ttl_days else None
    )
    with get_session_factory()() as db:
        # One active code per school: retire the old one in the same transaction.
        db.execute(
            update(SchoolInvite)
            .where(
                SchoolInvite.school_id == school_id,
                SchoolInvite.status == STATUS_ACTIVE,
            )
            .values(status=STATUS_DISABLED)
        )
        code = generate_invite_code()
        for _ in range(_CODE_ATTEMPTS):
            taken = db.scalar(select(SchoolInvite.id).where(SchoolInvite.code == code))
            if taken is None:
                break
            code = generate_invite_code()
        else:
            raise ServiceError(500, "INVITE_CODE_GENERATION_FAILED")
        row = SchoolInvite(
            id=new_id("inv"),
            school_id=school_id,
            code=code,
            max_uses=max_uses,
            used_count=0,
            expires_at=expires_at,
            status=STATUS_ACTIVE,
            created_by=created_by,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _to_dict(row)


def disable_invite(store, code: str) -> dict[str, Any]:
    """Stop a code from being redeemable; the row stays as the record."""
    with get_session_factory()() as db:
        row = db.scalar(
            select(SchoolInvite).where(SchoolInvite.code == normalize_code(code))
        )
        if row is None:
            raise ServiceError(404, "INVITE_NOT_FOUND")
        row.status = STATUS_DISABLED
        db.commit()
        db.refresh(row)
        return _to_dict(row)


def list_invites(school_id: str | None = None) -> list[dict[str, Any]]:
    """All codes (newest first), optionally scoped to one school."""
    with get_session_factory()() as db:
        stmt = select(SchoolInvite).order_by(SchoolInvite.created_at.desc())
        if school_id:
            stmt = stmt.where(SchoolInvite.school_id == school_id)
        return [_to_dict(row) for row in db.scalars(stmt).all()]


def get_active_invite(school_id: str) -> dict[str, Any] | None:
    """The school's current active code, or ``None`` when none is in use."""
    with get_session_factory()() as db:
        row = db.scalar(
            select(SchoolInvite)
            .where(
                SchoolInvite.school_id == school_id,
                SchoolInvite.status == STATUS_ACTIVE,
            )
            .order_by(SchoolInvite.created_at.desc())
            .limit(1)
        )
        return _to_dict(row) if row is not None else None


def list_redeemed_users(invite_id: str) -> list[dict[str, Any]]:
    """Accounts admitted by one invite (S1: masked phones, never the E.164)."""
    from minna.db.models import User
    from minna.domains.auth_consent.service import mask_phone_e164

    with get_session_factory()() as db:
        rows = db.scalars(select(User).where(User.invite_id == invite_id)).all()
        return [
            {
                "user_id": u.id,
                "phone_masked": mask_phone_e164(u.phone_e164),
                "role": u.role,
                "status": u.status,
                "created_at": u.created_at.isoformat() if u.created_at else None,
            }
            for u in rows
        ]


def redeem_invite(db, raw_code: str) -> SchoolInvite:
    """Consume one quota slot atomically inside the caller's transaction.

    The conditional UPDATE either hands out exactly one slot (rowcount 1) or
    nothing; the classification re-read only runs on the failure path. The
    caller commits, so the redeemed slot and the created user row succeed or
    roll back together — a failed registration never burns a quota slot.
    """
    code = normalize_code(raw_code)
    result = db.execute(
        update(SchoolInvite)
        .where(
            SchoolInvite.code == code,
            SchoolInvite.status == STATUS_ACTIVE,
            SchoolInvite.expires_at.is_(None)
            | (SchoolInvite.expires_at > func.now()),
            SchoolInvite.used_count < SchoolInvite.max_uses,
        )
        .values(used_count=SchoolInvite.used_count + 1)
    )
    row = db.scalar(select(SchoolInvite).where(SchoolInvite.code == code))
    if result.rowcount == 1 and row is not None:
        return row
    if row is None:
        raise ServiceError(400, "INVALID_INVITE_CODE")
    expires_at = row.expires_at
    if expires_at is not None:
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= datetime.now(timezone.utc):
            raise ServiceError(400, "INVITE_EXPIRED")
    # Exhausted or disabled — both mean "this school has no quota left on
    # this code", so they share one rejection (plan 第 7 节).
    raise ServiceError(400, "INVITE_EXHAUSTED")


def _to_dict(row: SchoolInvite) -> dict[str, Any]:
    return {
        "id": row.id,
        "school_id": row.school_id,
        "code": row.code,
        "max_uses": row.max_uses,
        "used_count": row.used_count,
        "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        "status": row.status,
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }
