"""PostgreSQL persistence for the sessions ladder & append-only minute ledger (Spec 05 Step 2).

Phase 4 made this the only backend; the routers call these functions directly.

Layout notes:
- ``chat_sessions`` is read/written with parameterised SQL; the two billing
  columns (``warning_2min_sent``, ``started_at``) are owned by the Alembic
  migrations and declared on the ORM model, so no runtime DDL happens here.
  ``timer_running`` is deliberately *not* stored: the state machine makes
  ``status = active AND mode = avatar_video`` the only billing state, so it is
  derived on read and stays consistent with every caller.
- ``chat_messages`` / ``minute_ledger`` go through the ORM models.
- The ledger stays append-only: ``append_session_deduct`` is keyed by
  ``session_deduct:<session_id>`` so repeated ``finish`` callbacks never write a
  second deduction row.
- C-1 (milestone one): ``ensure_registration_period_grant`` tops a parent back
  up to 1200s on each registration-anniversary period, keyed
  ``grant:{uid}:period:{n}``; admit/tick/finish call it lazily and the worker
  beat sweeps the parents nobody calls (``sweep_registration_period_grants``).
"""
from __future__ import annotations

import calendar
import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from minna.db.models import ChatMessage, ChatSession, MinuteLedger, User
from minna.db.session import get_engine, get_session_factory
from minna.domains.session_center.service import CHANNEL_AVATAR
from minna.shared.contracts import MONTHLY_DEFAULT_SECONDS, InteractionStage, SessionStatus
from minna.shared.ledger import resolve_balance_seconds
from minna.shared.privacy import redact_pii
from minna.shared.store import new_id

logger = logging.getLogger("minna.sessions_ledger")

AVATAR_MODE = InteractionStage.L3_DIGITAL_HUMAN.value
# Same live set as ``StateStore.active_avatar_sessions`` so both backends count
# identical sessions for the M9 concurrency gate.
ACTIVE_AVATAR_STATUSES = ("ready", "active", "paused")

_SESSION_COLUMNS = (
    "id, school_id, user_id, mode, status, queued_position, first_utterance_at, "
    "started_at, ended_at, billable_seconds, warning_2min_sent, free_audio_offered, "
    "channel, last_active_at, end_reason, created_at"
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
        # Phase 5 (FR-019): session-center conversation bookkeeping.
        "channel",
        "last_active_at",
        "end_reason",
    }
)

def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: Any) -> str | None:
    """Normalise timestamptz values to the ISO strings the memory store uses."""
    return value.isoformat() if isinstance(value, datetime) else value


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
        # Phase 5 (FR-019): session-center conversation bookkeeping.
        "channel": row["channel"],
        "last_active_at": _iso(row["last_active_at"]),
        "end_reason": row["end_reason"],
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


ADMIT_READY = "ready"
ADMIT_PROMOTED = "promoted"
ADMIT_QUEUED = "queued"
ADMIT_DUPLICATE = "duplicate"

# Transaction-scoped advisory lock. The concurrency cap is one number for the
# whole deployment, so a single key serializes every L3 admission: the
# check-then-act below can never oversubscribe. (The retired memory backend got
# this from a process-wide lock; the database needs its own.)
AVATAR_ADMISSION_LOCK_KEY = 0x6D696E6E61  # b"minna"


def admit_avatar_session(
    *,
    user_id: str,
    school_id: str,
    session_id: str,
    max_concurrent: int,
    mode: str,
    reuse_queued: bool = True,
    promote_own: bool = True,
) -> tuple[str, str | None, int | None]:
    """Decide one L3 admission atomically.

    Returns ``(outcome, session_id, queue_position)``:
    - ``duplicate``  -> the parent already holds a live avatar row (M9 redline);
    - ``queued``     -> the cap is full; the id is the parent's queued row
      (existing one reused when ``reuse_queued``, otherwise the freshly
      inserted ``session_id``);
    - ``promoted``   -> a slot was free and the parent's own queued row drained
      (only when ``promote_own``);
    - ``ready``      -> a slot was free and ``session_id`` was inserted READY.

    ``queue_position`` is written inside the locked transaction, so a burst can
    never hand two parents the same number.

    The engine-side admit passes ``reuse_queued=False, promote_own=False`` so its
    caller-supplied session id is always the row id.
    """
    active_statuses = list(ACTIVE_AVATAR_STATUSES)
    queued = SessionStatus.QUEUED.value
    ready = SessionStatus.READY.value
    with get_engine().begin() as conn:
        conn.exec_driver_sql(f"SELECT pg_advisory_xact_lock({AVATAR_ADMISSION_LOCK_KEY})")
        duplicate = conn.execute(
            text(
                "SELECT 1 FROM chat_sessions "
                "WHERE user_id = :uid AND mode = :mode AND status = ANY(:statuses) LIMIT 1"
            ),
            {"uid": user_id, "mode": mode, "statuses": active_statuses},
        ).first()
        if duplicate is not None:
            return ADMIT_DUPLICATE, None, None

        active = int(
            conn.execute(
                text(
                    "SELECT count(*) FROM chat_sessions "
                    "WHERE mode = :mode AND status = ANY(:statuses)"
                ),
                {"mode": mode, "statuses": active_statuses},
            ).scalar_one()
        )
        if active >= max_concurrent:
            existing = None
            if reuse_queued:
                existing = conn.execute(
                    text(
                        "SELECT id FROM chat_sessions WHERE user_id = :uid AND status = :queued "
                        "ORDER BY created_at LIMIT 1"
                    ),
                    {"uid": user_id, "queued": queued},
                ).scalar_one_or_none()
            if existing is not None:
                return ADMIT_QUEUED, str(existing), _queue_rank(conn, str(existing))
            conn.execute(
                text(
                    "INSERT INTO chat_sessions (id, school_id, user_id, mode, status, "
                    "channel, last_active_at) "
                    "VALUES (:sid, :school, :uid, :mode, :queued, :channel, now())"
                ),
                {
                    "sid": session_id,
                    "school": school_id,
                    "uid": user_id,
                    "mode": mode,
                    "queued": queued,
                    "channel": CHANNEL_AVATAR,
                },
            )
            # ``queued_position`` is an admission-order token, not the number we
            # report: ``created_at`` is transaction-start time, so under a burst
            # the row order and the admission order can disagree. The token is
            # assigned under the lock, which makes the reported rank (live queue
            # order) the same 1..n sequence the admit burst observed.
            conn.execute(
                text(
                    "UPDATE chat_sessions SET queued_position = ("
                    "  SELECT COALESCE(MAX(queued_position), 0) + 1 FROM chat_sessions "
                    "  WHERE status = :queued"
                    ") WHERE id = :sid"
                ),
                {"queued": queued, "sid": session_id},
            )
            return ADMIT_QUEUED, session_id, _queue_rank(conn, session_id)

        own = None
        if promote_own:
            own = conn.execute(
                text(
                    "SELECT id FROM chat_sessions WHERE user_id = :uid AND status = :queued "
                    "ORDER BY created_at LIMIT 1"
                ),
                {"uid": user_id, "queued": queued},
            ).scalar_one_or_none()
        if own is not None:
            promoted = conn.execute(
                text(
                    "UPDATE chat_sessions SET status = :ready, queued_position = NULL "
                    "WHERE id = :sid AND status = :queued"
                ),
                {"ready": ready, "sid": own, "queued": queued},
            )
            if int(promoted.rowcount or 0) > 0:
                return ADMIT_PROMOTED, str(own), None

        conn.execute(
            text(
                "INSERT INTO chat_sessions (id, school_id, user_id, mode, status, "
                "channel, last_active_at) "
                "VALUES (:sid, :school, :uid, :mode, :ready, :channel, now())"
            ),
            {
                "sid": session_id,
                "school": school_id,
                "uid": user_id,
                "mode": mode,
                "ready": ready,
                "channel": CHANNEL_AVATAR,
            },
        )
        return ADMIT_READY, session_id, None


def count_active_avatar_sessions() -> int:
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
    with get_engine().connect() as conn:
        return conn.execute(
            text(
                "SELECT id FROM chat_sessions WHERE mode = :mode AND status = :status "
                "ORDER BY queued_position NULLS LAST, created_at, id LIMIT 1"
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


def _queue_rank(conn: Any, session_id: str) -> int | None:
    """Live 1-based rank of one row among the queued rows (admission order)."""
    ids = conn.execute(
        text(
            "SELECT id FROM chat_sessions WHERE status = :status "
            "ORDER BY queued_position NULLS LAST, created_at, id"
        ),
        {"status": SessionStatus.QUEUED.value},
    ).scalars().all()
    try:
        return list(ids).index(session_id) + 1
    except ValueError:
        return None


def queue_position(session_id: str) -> int | None:
    """1-based position among the rows currently queued, in admission order.

    ``queued_position`` (assigned inside the admission lock) supplies the order;
    the reported number is the live rank, so leaving the queue closes the gap
    and the parents behind advance by one.
    """
    with get_engine().connect() as conn:
        return _queue_rank(conn, session_id)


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
    # P9 (Q-8): mask personal information BEFORE the raw utterance persists —
    # this is one of the only two transcript write paths in the codebase.
    content = redact_pii(content)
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


# ---------------------------------------------------------------------------
# C-1: registration-anniversary period reset (top back up to 1200s)
# ---------------------------------------------------------------------------


PERIOD_GRANT_EVENT = "monthly_grant_period"
PERIOD_GRANT_REF = "period_grant"
PERIOD_SWEEP_LIMIT = 200
_LOG_LIMIT = 200
# RT4: the period anchor is the registration instant's day + time-of-day read
# in +08:00 (a fixed offset — the two pilot schools both live there).
_CN_TZ = timezone(timedelta(hours=8))


def _hash_id(value: Any) -> str:
    """``sha256[:16]`` — ids reach logs only in this form (same as the router)."""
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:16]


def _cn_local(moment: datetime) -> datetime:
    """Normalize a moment to the +08:00 wall clock; naive input means UTC."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(_CN_TZ)


def _period_boundary(anchor: datetime, periods: int) -> datetime:
    """``anchor`` advanced ``periods`` calendar months, day clamped to month end.

    A 1/31 registration reaches the end of February (2/28, or 2/29 in a leap
    year) and returns to the 31st from March on — the C-1 short-month clamp.
    The time-of-day never moves.
    """
    total = anchor.year * 12 + (anchor.month - 1) + periods
    year, month_index = divmod(total, 12)
    month = month_index + 1
    day = min(anchor.day, calendar.monthrange(year, month)[1])
    return datetime(
        year, month, day,
        anchor.hour, anchor.minute, anchor.second, anchor.microsecond,
        tzinfo=anchor.tzinfo,
    )


def _crossed_period_count(created_at: datetime, now: datetime) -> int:
    """How many complete registration periods ``now`` has crossed (0 = still in
    the first period, nothing to reset). The k-th boundary falls in the
    calendar month ``anchor + k months``, so only the boundary of ``now``'s own
    month can still be later in the day than ``now``."""
    anchor = _cn_local(created_at)
    now_local = _cn_local(now)
    if now_local <= anchor:
        return 0
    months = (now_local.year - anchor.year) * 12 + (now_local.month - anchor.month)
    n = months
    if n > 0 and _period_boundary(anchor, n) > now_local:
        n -= 1
    return n


def ensure_registration_period_grant(user_id: str, *, now: datetime | None = None) -> bool:
    """C-1: top the parent back up to 1200s once a registration period passed.

    The period anchor is ``users.created_at`` read in +08:00; boundaries advance
    one calendar month at a time with short-month clamping (see
    ``_period_boundary``). ``n`` counts the complete periods ``now`` has crossed;
    the idempotency key ``grant:{uid}:period:{n}`` makes every call path (admit
    / tick / finish / worker sweep) safe to fire concurrently — a loser gets the
    IntegrityError, re-reads and yields, the same pattern as
    ``append_session_deduct``.

    Returns True only when a top-up row was appended. Only ever adds: the delta
    is ``max(0, 1200 - balance)``, so a full balance — or an operator top-up
    above 1200 — writes nothing and is never clawed back.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    with get_session_factory()() as session:
        user = session.get(User, user_id)
        if user is None or user.created_at is None:
            return False
        school_id = user.school_id
        created_at = user.created_at
    n = _crossed_period_count(created_at, now)
    if n <= 0:
        return False
    key = f"grant:{user_id}:period:{n}"
    if fetch_ledger_entry(key) is not None:
        return False
    balance = resolve_balance_seconds(user_id)
    delta = max(0, MONTHLY_DEFAULT_SECONDS - balance)
    if delta <= 0:
        return False
    entry = MinuteLedger(
        id=new_id("ldg"),
        school_id=school_id,
        user_id=user_id,
        delta_seconds=delta,
        balance_after_seconds=balance + delta,
        event_type=PERIOD_GRANT_EVENT,
        ref_id=PERIOD_GRANT_REF,
        idempotency_key=key,
    )
    with get_session_factory()() as session:
        session.add(entry)
        try:
            session.commit()
        except IntegrityError:
            # A concurrent call path claimed this period's key first.
            session.rollback()
            if fetch_ledger_entry(key) is None:
                raise
            return False
    return True


def sweep_registration_period_grants(
    *, now: datetime | None = None, limit: int = PERIOD_SWEEP_LIMIT
) -> int:
    """Worker-beat sweep: apply the period top-up for parents nobody called.

    The lazy call sites only fire when a parent admits / ticks / finishes, but
    the catalog home shows the ledger's last row to parents who may never hit
    any of those — the beat (``worker.data_purge.process_pending_once``, every
    30s) walks the oldest ``limit`` parents and tops up whoever crossed a
    boundary. One failing parent is skipped with a hash-only warning; the tick
    itself never breaks. Returns the number of rows appended.
    """
    if now is None:
        now = datetime.now(timezone.utc)
    with get_session_factory()() as session:
        user_ids = session.execute(
            select(User.id)
            .where(User.role == "parent", User.status == "active")
            .order_by(User.created_at, User.id)
            .limit(max(1, int(limit)))
        ).scalars().all()
    granted = 0
    for user_id in user_ids:
        try:
            if ensure_registration_period_grant(str(user_id), now=now):
                granted += 1
        except Exception as exc:  # noqa: BLE001 - one parent must not break the beat
            logger.warning(
                "period grant sweep failed user_hash=%s reason=%s",
                _hash_id(user_id), str(exc)[:_LOG_LIMIT],
            )
    return granted
