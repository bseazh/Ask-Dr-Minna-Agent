"""PostgreSQL branch of the sessions ladder & append-only minute ledger (Spec 05 Step 2).

Dual-mode seam: every sessions router handler branches exactly once on
``minna.db.session.is_pg_enabled()``; this module owns the postgres branch while
the legacy ``StateStore`` behaviour stays untouched (Wave 0 unit tests).

Layout notes:
- ``chat_sessions`` is read/written with parameterised SQL because Wave 2 adds
  two billing columns the initial Alembic migration predates
  (``warning_2min_sent``, ``started_at``); ``ensure_schema`` creates them with
  ``ADD COLUMN IF NOT EXISTS`` so it stays a no-op once the Wave 3 migration
  lands. ``timer_running`` is deliberately *not* stored: the state machine makes
  ``status = active AND mode = avatar_video`` the only billing state, so it is
  derived on read and always matches the in-memory store's values.
- ``chat_messages`` / ``minute_ledger`` go through the ORM models.
- The ledger stays append-only: ``append_session_deduct`` is keyed by
  ``session_deduct:<session_id>`` so repeated ``finish`` callbacks never write a
  second deduction row.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from minna.db.models import ChatMessage, ChatSession, MinuteLedger
from minna.db.session import get_engine, get_session_factory
from minna.shared.contracts import InteractionStage, SessionStatus
from minna.shared.ledger import resolve_balance_seconds
from minna.shared.store import new_id

AVATAR_MODE = InteractionStage.L3_DIGITAL_HUMAN.value
# Same live set as ``StateStore.active_avatar_sessions`` so both backends count
# identical sessions for the M9 concurrency gate.
ACTIVE_AVATAR_STATUSES = ("ready", "active", "paused")

_SESSION_COLUMNS = (
    "id, school_id, user_id, mode, status, queued_position, first_utterance_at, "
    "started_at, ended_at, billable_seconds, warning_2min_sent, free_audio_offered, created_at"
)
_SESSION_SELECT = text(
    f"SELECT {_SESSION_COLUMNS} FROM chat_sessions WHERE id = :sid"
)
_UPDATABLE_COLUMNS = frozenset(
    {
        "status",
        "queued_position",
        "first_utterance_at",
        "started_at",
        "ended_at",
        "billable_seconds",
        "warning_2min_sent",
        "free_audio_offered",
    }
)

_schema_guard_done = False


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: Any) -> str | None:
    """Normalise timestamptz values to the ISO strings the memory store uses."""
    return value.isoformat() if isinstance(value, datetime) else value


def ensure_schema() -> None:
    """Additive, idempotent guard for the two billing columns Wave 2 needs."""
    global _schema_guard_done
    if _schema_guard_done:
        return
    with get_engine().begin() as conn:
        conn.exec_driver_sql(
            "ALTER TABLE chat_sessions "
            "ADD COLUMN IF NOT EXISTS warning_2min_sent BOOLEAN NOT NULL DEFAULT FALSE"
        )
        conn.exec_driver_sql(
            "ALTER TABLE chat_sessions ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ NULL"
        )
    _schema_guard_done = True


def session_from_row(row: Any) -> dict[str, Any]:
    """Map a ``chat_sessions`` row onto the memory-store session dict shape."""
    status = row["status"]
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "school_id": row["school_id"],
        "mode": row["mode"],
        "status": status,
        "queued_position": row["queued_position"],
        "timer_running": (
            status == SessionStatus.ACTIVE.value and row["mode"] == AVATAR_MODE
        ),
        "first_utterance_at": _iso(row["first_utterance_at"]),
        "started_at": _iso(row["started_at"]),
        "ended_at": _iso(row["ended_at"]),
        "billable_seconds": int(row["billable_seconds"] or 0),
        "warning_2min_sent": bool(row["warning_2min_sent"]),
        "free_audio_offered": bool(row["free_audio_offered"]),
        "created_at": _iso(row["created_at"]),
    }


# ---------------------------------------------------------------------------
# chat_sessions
# ---------------------------------------------------------------------------


def insert_session(
    *,
    session_id: str,
    school_id: str,
    user_id: str,
    mode: str,
    status: str,
) -> None:
    with get_session_factory()() as session:
        session.add(
            ChatSession(
                id=session_id,
                school_id=school_id,
                user_id=user_id,
                mode=mode,
                status=status,
            )
        )
        session.commit()


def fetch_session(session_id: str) -> dict[str, Any] | None:
    ensure_schema()
    with get_engine().connect() as conn:
        row = conn.execute(_SESSION_SELECT, {"sid": session_id}).mappings().first()
    return session_from_row(row) if row is not None else None


def update_session(session_id: str, **fields: Any) -> None:
    """Update whitelisted ``chat_sessions`` columns (incl. the Wave 2 additions)."""
    if not fields:
        return
    unknown = set(fields) - _UPDATABLE_COLUMNS
    if unknown:
        raise ValueError(f"unsupported chat_sessions columns: {sorted(unknown)}")
    assignments = ", ".join(f"{name} = :{name}" for name in fields)
    params: dict[str, Any] = dict(fields)
    params["sid"] = session_id
    with get_engine().begin() as conn:
        conn.execute(
            text(f"UPDATE chat_sessions SET {assignments} WHERE id = :sid"), params
        )


def count_active_avatar_sessions() -> int:
    ensure_schema()
    with get_engine().connect() as conn:
        return int(
            conn.execute(
                text(
                    "SELECT count(*) FROM chat_sessions "
                    "WHERE mode = :mode AND status = ANY(:statuses)"
                ),
                {"mode": AVATAR_MODE, "statuses": list(ACTIVE_AVATAR_STATUSES)},
            ).scalar_one()
        )


def user_has_active_avatar_session(user_id: str) -> bool:
    """M9 redline: one concurrent avatar session per parent."""
    ensure_schema()
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                "SELECT 1 FROM chat_sessions "
                "WHERE user_id = :uid AND mode = :mode AND status = ANY(:statuses) "
                "LIMIT 1"
            ),
            {"uid": user_id, "mode": AVATAR_MODE, "statuses": list(ACTIVE_AVATAR_STATUSES)},
        ).first()
    return row is not None


def find_active_avatar_session(user_id: str) -> dict[str, str] | None:
    """The parent's live avatar row (ready/active/paused), newest first."""
    ensure_schema()
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                "SELECT id, status FROM chat_sessions "
                "WHERE user_id = :uid AND mode = :mode AND status = ANY(:statuses) "
                "ORDER BY created_at DESC, id DESC LIMIT 1"
            ),
            {"uid": user_id, "mode": AVATAR_MODE, "statuses": list(ACTIVE_AVATAR_STATUSES)},
        ).first()
    return {"session_id": row[0], "status": row[1]} if row else None


def find_queued_session_id(user_id: str) -> str | None:
    ensure_schema()
    with get_engine().connect() as conn:
        return conn.execute(
            text(
                "SELECT id FROM chat_sessions WHERE user_id = :uid AND status = :status "
                "ORDER BY created_at LIMIT 1"
            ),
            {"uid": user_id, "status": SessionStatus.QUEUED.value},
        ).scalar_one_or_none()


def promote_queued_to_ready(session_id: str) -> bool:
    """Flip one queued row to ``ready``; False when it already left the queue.

    The status guard makes promotion idempotent: a double call (or a race with
    cancel) can never revive a row that moved on.
    """
    ensure_schema()
    with get_engine().begin() as conn:
        result = conn.execute(
            text(
                "UPDATE chat_sessions SET status = :ready, queued_position = NULL "
                "WHERE id = :sid AND status = :queued"
            ),
            {
                "ready": SessionStatus.READY.value,
                "queued": SessionStatus.QUEUED.value,
                "sid": session_id,
            },
        )
        return int(result.rowcount or 0) > 0


def oldest_queued_avatar_session_id() -> str | None:
    """FIFO head of the avatar queue (oldest first, mirroring ``queue_position``)."""
    ensure_schema()
    with get_engine().connect() as conn:
        return conn.execute(
            text(
                "SELECT id FROM chat_sessions WHERE mode = :mode AND status = :status "
                "ORDER BY created_at, id LIMIT 1"
            ),
            {"mode": AVATAR_MODE, "status": SessionStatus.QUEUED.value},
        ).scalar_one_or_none()


def cancel_queued_session(user_id: str) -> str | None:
    """End the user's oldest queued row (M4: leaving the queue is explicit).

    Returns the ended session id, or None when the parent holds no queued row.
    Without this the abandoned row would sit in ``status = 'queued'`` forever,
    inflating everyone's ``queue_position``.
    """
    session_id = find_queued_session_id(user_id)
    if session_id is None:
        return None
    update_session(
        session_id,
        status=SessionStatus.ENDED.value,
        ended_at=datetime.now(timezone.utc),
    )
    return session_id


def queue_position(session_id: str) -> int | None:
    """1-based position among queued rows, oldest first (mirrors the memory queue)."""
    ensure_schema()
    with get_engine().connect() as conn:
        ids = conn.execute(
            text(
                "SELECT id FROM chat_sessions WHERE status = :status "
                "ORDER BY created_at, id"
            ),
            {"status": SessionStatus.QUEUED.value},
        ).scalars().all()
    try:
        return list(ids).index(session_id) + 1
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# chat_messages
# ---------------------------------------------------------------------------


def insert_message(
    *,
    session_id: str,
    school_id: str,
    user_id: str,
    role: str,
    content: str,
) -> dict[str, Any]:
    message_id = new_id("msg")
    with get_session_factory()() as session:
        row = ChatMessage(
            id=message_id,
            school_id=school_id,
            session_id=session_id,
            user_id=user_id,
            role=role,
            content=content,
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return {
            "id": row.id,
            "school_id": row.school_id,
            "session_id": row.session_id,
            "user_id": row.user_id,
            "role": row.role,
            "content": row.content,
            "created_at": _iso(row.created_at),
        }


# ---------------------------------------------------------------------------
# minute_ledger (append-only)
# ---------------------------------------------------------------------------


def ledger_row_dict(row: MinuteLedger) -> dict[str, Any]:
    return {
        "id": row.id,
        "user_id": row.user_id,
        "school_id": row.school_id,
        "delta_seconds": int(row.delta_seconds),
        "balance_after_seconds": int(row.balance_after_seconds),
        "event_type": row.event_type,
        "ref_id": row.ref_id,
        "idempotency_key": row.idempotency_key,
        "created_at": _iso(row.created_at),
    }


def fetch_ledger_entry(idempotency_key: str) -> dict[str, Any] | None:
    with get_session_factory()() as session:
        row = session.execute(
            select(MinuteLedger).where(MinuteLedger.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        return ledger_row_dict(row) if row is not None else None


def append_session_deduct(
    *,
    user_id: str,
    school_id: str,
    session_id: str,
    deduct_seconds: int,
) -> dict[str, Any]:
    """Append the single hangup deduction for ``session_id`` (never twice).

    The unique ``idempotency_key`` makes a repeated ``finish`` callback return
    the original row instead of writing a second deduction.
    """
    key = f"session_deduct:{session_id}"
    existing = fetch_ledger_entry(key)
    if existing is not None:
        return existing
    balance_before = resolve_balance_seconds(user_id)
    entry = MinuteLedger(
        id=new_id("ldg"),
        school_id=school_id,
        user_id=user_id,
        delta_seconds=-deduct_seconds,
        balance_after_seconds=max(0, balance_before - deduct_seconds),
        event_type="session_deduct",
        ref_id=session_id,
        idempotency_key=key,
    )
    with get_session_factory()() as session:
        session.add(entry)
        try:
            session.commit()
        except IntegrityError:
            # A concurrent finish already claimed this idempotency key.
            session.rollback()
            raced = fetch_ledger_entry(key)
            if raced is None:
                raise
            return raced
    return ledger_row_dict(entry)


def fetch_ledger_entries(user_id: str) -> list[dict[str, Any]]:
    with get_session_factory()() as session:
        rows = session.execute(
            select(MinuteLedger)
            .where(MinuteLedger.user_id == user_id)
            .order_by(MinuteLedger.created_at, MinuteLedger.id)
        ).scalars().all()
        return [ledger_row_dict(row) for row in rows]
