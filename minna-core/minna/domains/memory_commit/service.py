"""Async long-term-memory commit pipeline (Phase 2, Spec D-6 / D-7).

Business rules of the OpenViking long-term-memory loop live here; the gateway
(``minna.ov_gateway``) is only the anti-corruption layer in front of the
upstream instance, and the worker (``minna.worker.memory_commit``) only ticks
this module. Rules implemented:

- four commit triggers (D-6): explicit finish ×2 (wired in
  ``domains/sessions_ledger/router.py``), idle window
  (``MINNA_MEMORY_COMMIT_IDLE_SECONDS``, default 300), ended-session backfill
  and the stuck-job patrol — the last three run on every worker tick;
- idempotent enqueue: an active job for the same conversation is refreshed
  instead of duplicated, and the synced-turn watermark carries over from the
  previous commit so a re-commit only syncs NEW turns;
- cancel: a parent who switched memory off gets their pending jobs cancelled;
- switch-off vs. finish (F11 / D-F11-4): ``set_memory_enabled`` and
  ``enqueue_commit`` both take a per-parent, transaction-scoped advisory lock
  before they read or write the switch, so a finish that read "on" can never
  insert a job after a switch-off's cancel already ran — whichever wins, no
  active job is left for a parent who switched off;
- switch-off periods (F11 / D-F11-1): every stretch the per-parent switch
  spends OFF is recorded in ``parent_memory_off_periods``, and the
  ended-session backfill never queues a conversation whose ``ended_at`` falls
  inside one of its parent's ``[off_at, on_at)`` stretches — that
  conversation was deliberately not committed, not missed;
- six-item check (FC-14): a filled slot whose value only shows up in the
  parent's own words and is missing from the committed facts document is
  backfilled in a fixed format, with the child's real name removed;
- alert: every terminal failure carries a short reason code — never content,
  never a transcript line, never memory text.

Master switch: ``MINNA_LONGTERM_MEMORY_ENABLED`` (default OFF). With it off
every function here short-circuits, no row is written and no HTTP call is
made, which is what keeps the existing suites byte-for-byte unchanged.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import bindparam, text

from minna.db.session import get_engine, get_session_factory
from minna.ov_gateway import config
from minna.ov_gateway import internal_client as gateway
from minna.shared.store import new_id

logger = logging.getLogger("minna.memory_commit")
MAX_LOG_CHARS = 160

# --- job statuses -----------------------------------------------------------
STATUS_PENDING = "pending"
STATUS_ACCEPTED = "accepted"
STATUS_COMPLETED = "completed"
STATUS_SKIPPED = "skipped"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"
ACTIVE_STATUSES = (STATUS_PENDING, STATUS_ACCEPTED)

# --- reason codes (short, content-free; the only thing alerts may carry) ----
REASON_EXPLICIT_FINISH = "explicit_finish"
REASON_IDLE = "idle_timeout"
REASON_ENDED_BACKFILL = "ended_backfill"
REASON_PATROL = "patrol"
REASON_PARENT_DISABLED = "parent_disabled"
REASON_WITHDRAWN = "consent_withdrawn"
# C-3 (Task 10): the second caller of enqueue_purge_jobs_for_user — an ops
# human executing a parent's accepted delete request hard-purges the local
# rows and queues the upstream long-term-memory deletion under this code.
REASON_PARENT_REQUEST = "parent_request"
REASON_SWITCH_OFF = "master_switch_off"
REASON_ARCHIVE_FAILED = "archive_failed"
REASON_TASK_TIMEOUT = "task_timeout"
REASON_STUCK = "stuck"
REASON_UPSTREAM_UNREACHABLE = "upstream_unreachable"
REASON_PURGE_UPSTREAM_UNREACHABLE = "purge_upstream_unreachable"

# The six slots of the working memory (mirror of brain.memory.SLOT_KEYS —
# duplicated, not imported: the brain package is a separate deployable).
SLOT_TOPIC_SUBJECT = "topic_subject"
SLOT_CHILD_AGE = "child_age"
SLOT_RELATION_CONTEXT = "relation_context"
SLOT_TRIED_METHODS = "tried_methods"
SLOT_PARENT_READINESS = "parent_readiness"
SLOT_CAREGIVER_ROLE = "caregiver_role"
SLOT_KEYS: tuple[str, ...] = (
    SLOT_TOPIC_SUBJECT, SLOT_CHILD_AGE, SLOT_RELATION_CONTEXT,
    SLOT_TRIED_METHODS, SLOT_PARENT_READINESS, SLOT_CAREGIVER_ROLE,
)
# OV-P2 (Design 3.2): the topic-subject slot carries an INTERNAL 3-enum
# (child / family_relation / self_emotion) used for slot routing only. It is
# never parent-facing, so a raw enum value must never reach the committed
# profile document — the 「核心困扰」 backfill falls back to the session's
# durable core-issue fragment (the parent's own literal words) instead, and
# is skipped outright when even that carries no parent-word evidence.
_INTERNAL_TOPIC_ENUMS: frozenset[str] = frozenset(
    {"child", "family_relation", "self_emotion"}
)
SLOT_LABELS = {
    SLOT_TOPIC_SUBJECT: "核心困扰",
    SLOT_CHILD_AGE: "孩子年龄",
    SLOT_RELATION_CONTEXT: "家庭情况",
    SLOT_TRIED_METHODS: "试过的方法",
    SLOT_PARENT_READINESS: "准备程度",
    SLOT_CAREGIVER_ROLE: "主要带养人",
}

# Fixed backfill format (FC-14): one line per missing slot, prepended to the
# committed facts document. Values are already ≤30 chars (working-memory cap).
BACKFILL_LINE_TEMPLATE = "【补充】{label}：{value}"
BACKFILL_MAX_LINES = 6

# Patrol thresholds.
MAX_ATTEMPTS = 5
STUCK_AFTER_SECONDS = 180
TASK_TIMEOUT_SECONDS = 900
PENDING_BACKOFF_SECONDS = 30

# Ended-session backfill only scans recent conversations so the query stays
# bounded no matter how large the archive grows.
ENDED_LOOKBACK_DAYS = 7

# Transcript roles: only the parent's own words can evidence a slot. Assistant
# (``minna``) suggestions deliberately do NOT count as 试过的方法.
ROLE_PARENT = "parent"
ROLE_MINNA = "minna"

# Child real-name detection: 「叫/名叫/名字叫/叫做/小名」 followed by a 2-3 han
# character name. Only the parent's own words are scanned (see above).
_CHILD_NAME_RE = re.compile(
    r"(?:孩子|儿子|女儿|闺女|小子|娃)?(?:名字)?(?:叫|叫做|名叫|小名(?:叫)?)"
    r"([一-龥]{2,3})(?![一-龥])"
)
# Words that make a following 2-3 char span a common noun, not a name.
_NAME_STOPWORDS = {
    "什么", "啥", "啥子", "怎么", "怎样", "怎么样", "睡觉", "吃饭", "上学",
    "写作业", "发脾气", "哭", "闹", "老师", "同学", "幼儿园", "学校",
}


PROFILE_URI_TAIL = "memories/profile.md"


def profile_uri(parent_user_id: str) -> str:
    """URI of the parent's durable-facts document (gateway allowlist shape)."""
    return f"viking://user/{parent_user_id}/{PROFILE_URI_TAIL}"


class MemoryCommitError(Exception):
    """Terminal pipeline failure; ``reason`` is a short content-free code."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# switches (master switch off => everything below is a no-op)
# ---------------------------------------------------------------------------

def master_enabled() -> bool:
    """Deployment-wide long-term-memory switch (default OFF)."""
    return config.longterm_memory_enabled()


def memory_enabled_for_user(user_id: str) -> bool:
    """Per-parent switch; a missing row means ON (Spec D-9)."""
    with get_engine().connect() as conn:
        row = conn.execute(
            text("SELECT memory_enabled FROM parent_memory_settings WHERE user_id = :uid"),
            {"uid": user_id},
        ).scalar()
    return bool(row) if row is not None else True


def _lock_parent_memory(session: Any, user_id: str) -> None:
    """F11 (D-F11-4): serialize a parent's switch write against its enqueues.

    A transaction-scoped advisory lock on ``memory_switch:<user_id>``. It is
    released when the caller's transaction ends (commit, rollback or close),
    so a crashed or rolled-back holder can never leave it stuck. Both paths
    take it as the first statement of their transaction —
    :func:`set_memory_enabled` before it writes the switch and cancels,
    :func:`enqueue_commit` before it reads the switch. Without it a finish
    that read "on" could insert a pending job after a switch-off had already
    cancelled nothing. With it the two run in one of two serial orders and
    both end with no active job for a parent who switched off. Ids only,
    never content.
    """
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
        {"key": f"memory_switch:{user_id}"},
    )


def set_memory_enabled(user_id: str, school_id: str | None, enabled: bool) -> None:
    """Write the per-parent switch and record the switch period.

    One transaction: the switch row, its period record (F11 / D-F11-1) and the
    job cancel land together or not at all. A flip without its period record
    would let the backfill later commit the conversations that ended during
    the closed stretch; a period without the flip would exclude conversations
    the parent never turned away.

    Switching off cancels the parent's pending commit work. The per-parent
    lock (:func:`_lock_parent_memory`, F11 / D-F11-4) is taken first, so a
    conversation finishing at the same moment is either cancelled here or
    refuses to enqueue afterwards.
    """
    enabled = bool(enabled)
    now = _utcnow()
    with get_session_factory()() as session:
        _lock_parent_memory(session, user_id)
        session.execute(
            text(
                "INSERT INTO parent_memory_settings (id, school_id, user_id, memory_enabled, "
                "updated_at) VALUES (:id, :school_id, :uid, :enabled, :now) "
                "ON CONFLICT (user_id) DO UPDATE SET "
                "memory_enabled = EXCLUDED.memory_enabled, updated_at = EXCLUDED.updated_at"
            ),
            {"id": new_id("pms"), "school_id": school_id or "sz_pilot",
             "uid": user_id, "enabled": enabled, "now": now},
        )
        _record_switch_period(session, user_id, school_id, enabled, now)
        cancelled = 0 if enabled else _cancel_active_jobs(session, user_id, REASON_PARENT_DISABLED)
        session.commit()
    if cancelled:
        logger.info("memory_commit cancel user_hash=%s cancelled=%s", _hash(user_id), cancelled)


def _record_switch_period(
    session: Any, user_id: str, school_id: str | None, enabled: bool, now: datetime,
) -> None:
    """F11 (D-F11-1): keep the parent's closed stretches on record.

    Both directions first close any still-open period, so a repeated "off"
    never leaves two open rows. Switching off then opens a new period
    (``on_at IS NULL`` until the parent switches back on); switching on opens
    nothing. The half-open ``[off_at, on_at)`` is exactly what
    :func:`enqueue_ended_sessions` excludes. Runs inside the caller's
    transaction — no commit here. Ids and timestamps only, never content.
    """
    session.execute(
        text(
            "UPDATE parent_memory_off_periods SET on_at = :now "
            "WHERE user_id = :uid AND on_at IS NULL"
        ),
        {"uid": user_id, "now": now},
    )
    if enabled:
        return
    session.execute(
        text(
            "INSERT INTO parent_memory_off_periods "
            "(id, school_id, user_id, off_at, on_at, created_at) "
            "VALUES (:id, :school_id, :uid, :now, NULL, :now)"
        ),
        {"id": new_id("pmo"), "school_id": school_id or "sz_pilot",
         "uid": user_id, "now": now},
    )


def _hash(value: str) -> str:
    """``sha256[:16]`` — the only form a user/session id may take in logs."""
    import hashlib

    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:16]


_ACTIVE_BIND = bindparam("statuses", expanding=True)
_JOBS_TABLE = "memory_commit_jobs"


# ---------------------------------------------------------------------------
# transcript access (counts and role-filtered text; never logged)
# ---------------------------------------------------------------------------

def transcript_turns(session_id: str, after_watermark: int = 0) -> list[dict[str, str]]:
    """The conversation's archived turns, oldest first, past the watermark."""
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT role, content FROM chat_messages "
                "WHERE session_id = :sid ORDER BY created_at ASC, id ASC LIMIT 5000"
            ),
            {"sid": session_id},
        ).mappings().all()
    turns = [
        {"role": str(row["role"]), "content": str(row["content"] or "")}
        for row in rows
    ]
    return turns[max(0, int(after_watermark)):]


def transcript_count(session_id: str) -> int:
    """Number of archived rows (parent + minna lines) for the conversation."""
    with get_engine().connect() as conn:
        return int(conn.execute(
            text("SELECT COUNT(*) FROM chat_messages WHERE session_id = :sid"),
            {"sid": session_id},
        ).scalar() or 0)


def parent_words(session_id: str) -> str:
    """Concatenation of the parent's own lines (evidence check input)."""
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT content FROM chat_messages "
                "WHERE session_id = :sid AND role = :role ORDER BY created_at ASC, id ASC"
            ),
            {"sid": session_id, "role": ROLE_PARENT},
        ).all()
    return "\n".join(str(row[0] or "") for row in rows)


def _read_working_facts(session_id: str) -> dict:
    """The durable ``session_memory.facts`` payload of the conversation."""
    with get_engine().connect() as conn:
        row = conn.execute(
            text("SELECT facts FROM session_memory WHERE session_id = :sid"),
            {"sid": session_id},
        ).scalar()
    if not row:
        return {}
    facts = row
    if isinstance(facts, str):
        import json

        try:
            facts = json.loads(facts)
        except ValueError:
            return {}
    return facts if isinstance(facts, dict) else {}


def slot_values(session_id: str) -> dict[str, str]:
    """The six working-memory slots of the conversation (may be empty)."""
    slots = (_read_working_facts(session_id) or {}).get("slots")
    if not isinstance(slots, dict):
        return {}
    return {
        str(key): str(value).strip()
        for key, value in slots.items()
        if key in SLOT_KEYS and str(value or "").strip()
    }


def core_issue_text(session_id: str) -> str:
    """OV-P2 (Design 3.2): the session's durable core-issue fragment — a
    short LITERAL piece of the parent's own words (empty when the session
    never stated one). The 「核心困扰」 backfill falls back to it when the
    topic-subject slot only carries the internal enum."""
    value = str((_read_working_facts(session_id) or {}).get("core_issue") or "").strip()
    return value[:60]


# ---------------------------------------------------------------------------
# triggers 1+2: explicit finish (sessions_ledger) and the enqueue itself
# ---------------------------------------------------------------------------

def enqueue_commit(
    session_id: str,
    *,
    reason_code: str,
    user_id: str | None = None,
    school_id: str | None = None,
) -> dict[str, Any] | None:
    """Idempotently queue one conversation for a long-term-memory commit.

    Returns the (new or existing) job row as a dict, or ``None`` when the
    commit is not allowed: master switch off, parent memory off, or the
    conversation row is gone. The failure reason is logged as a code only.

    The parent's switch is read under the per-parent advisory lock
    (:func:`_lock_parent_memory`, F11 / D-F11-4): a switch-off racing this
    enqueue either precedes the read (nothing is inserted) or follows the
    insert and cancels the job under the same lock.
    """
    if not master_enabled():
        return None
    owner = _resolve_owner(session_id, user_id, school_id)
    if owner is None:
        logger.info("memory_commit enqueue skip session_hash=%s reason=%s",
                    _hash(session_id), "session_not_found")
        return None
    user_id = str(owner["user_id"])
    now = _utcnow()
    with get_session_factory()() as session:
        # F11 (D-F11-4): the per-parent lock comes BEFORE the switch is read,
        # and a switch-off takes the same lock before it cancels. The finish
        # therefore either inserts first and is cancelled by the switch-off
        # waiting on the lock, or reads "off" here and inserts nothing.
        _lock_parent_memory(session, user_id)
        if not memory_enabled_for_user(user_id):
            session.rollback()
            logger.info("memory_commit enqueue skip session_hash=%s reason=%s",
                        _hash(session_id), REASON_PARENT_DISABLED)
            return None
        row = session.execute(
            text(
                "SELECT id, status, synced_turns FROM memory_commit_jobs "
                "WHERE session_id = :sid AND kind = 'commit' AND status IN :statuses "
                "ORDER BY created_at DESC LIMIT 1"
            ).bindparams(bindparam("statuses", expanding=True),
                         sid=session_id, statuses=tuple(ACTIVE_STATUSES)),
        ).mappings().first()
        inserted = False
        job_id = new_id("mcj")
        if row is None:
            # Watermark: turns already pushed upstream by a previous commit of
            # the same conversation, so a re-commit only syncs the NEW turns.
            carried = session.execute(
                text(
                    "SELECT COALESCE(MAX(synced_turns), 0) FROM memory_commit_jobs "
                    "WHERE session_id = :sid AND kind = 'commit' "
                    "AND status IN ('completed', 'skipped')"
                ),
                {"sid": session_id},
            ).scalar()
            watermark = int(carried or 0)
            total = transcript_count(session_id)
            # The partial unique index on
            # (session_id) WHERE kind='commit' AND status IN ('pending','accepted')
            # is the real idempotency guarantee: the SELECT above cannot see a
            # row a concurrent enqueuer is about to commit, the insert can
            # still not double-queue.
            result = session.execute(
                text(
                    "INSERT INTO memory_commit_jobs (id, school_id, kind, session_id, user_id, "
                    "status, synced_turns, total_turns, reason_code, created_at, updated_at) "
                    "VALUES (:id, :school_id, 'commit', :sid, :uid, 'pending', :watermark, "
                    ":total, :reason, :now, :now) "
                    "ON CONFLICT (session_id) WHERE kind = 'commit' "
                    "AND status IN ('pending', 'accepted') DO NOTHING"
                ),
                {"id": job_id, "school_id": owner["school_id"] or "sz_pilot", "sid": session_id,
                 "uid": user_id, "watermark": watermark, "total": total,
                 "reason": reason_code, "now": now},
            )
            inserted = int(result.rowcount or 0) > 0
            if inserted:
                # FC-15: every parent whose words reached the pipeline gets a
                # switch row here (default ON, no commit time yet) so the
                # retention sweep can never miss one for lacking the row.
                session.execute(
                    text(
                        "INSERT INTO parent_memory_settings (id, school_id, user_id, "
                        "memory_enabled, last_commit_at, updated_at) "
                        "VALUES (:id, :school_id, :uid, TRUE, NULL, :now) "
                        "ON CONFLICT (user_id) DO UPDATE SET updated_at = EXCLUDED.updated_at"
                    ),
                    {"id": new_id("pms"), "school_id": owner["school_id"] or "sz_pilot",
                     "uid": user_id, "now": now},
                )
        if not inserted:
            # Live job already queued (read here, or won by a concurrent
            # enqueuer): refresh its debounce window instead of duplicating it.
            row = row if row is not None else session.execute(
                text(
                    "SELECT id, status, synced_turns FROM memory_commit_jobs "
                    "WHERE session_id = :sid AND kind = 'commit' AND status IN :statuses "
                    "ORDER BY created_at DESC LIMIT 1"
                ).bindparams(bindparam("statuses", expanding=True),
                             sid=session_id, statuses=tuple(ACTIVE_STATUSES)),
            ).mappings().first()
            if row is None:
                # The concurrent winner's job finished between our failed
                # insert and this read: nothing to refresh, report the miss.
                return None
            session.execute(
                text("UPDATE memory_commit_jobs SET updated_at = :now WHERE id = :id"),
                {"now": now, "id": row["id"]},
            )
            session.commit()
            return {"id": row["id"], "status": row["status"], "existing": True}
        session.commit()
    logger.info(
        "memory_commit enqueue session_hash=%s user_hash=%s job=%s reason=%s turns_new=%s",
        _hash(session_id), _hash(user_id), job_id, reason_code, max(0, total - watermark),
    )
    return {"id": job_id, "status": STATUS_PENDING, "existing": False}


def _resolve_owner(session_id: str, user_id: str | None, school_id: str | None) -> dict[str, Any] | None:
    if user_id and school_id:
        return {"user_id": user_id, "school_id": school_id}
    from minna.domains.session_center import service as session_center

    owner = session_center.fetch_session_owner(session_id)
    if not owner:
        return None
    return {
        "user_id": str(owner.get("user_id") or ""),
        "school_id": owner.get("school_id"),
    }


def has_pending_purge_job(session_id: str, user_id: str) -> bool:
    """True when a pending ``kind='purge'`` row binds this conversation to
    this parent.

    The gateway's fallback delete (local conversation row already gone) uses
    it as the cross-check: the withdrawal queue — not the caller — is what may
    nominate an owner for a conversation whose row no longer exists.
    """
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                "SELECT 1 FROM memory_commit_jobs "
                "WHERE session_id = :sid AND user_id = :uid "
                "AND kind = 'purge' AND status = 'pending' LIMIT 1"
            ),
            {"sid": session_id, "uid": user_id},
        ).first()
    return row is not None


def _cancel_active_jobs(session: Any, user_id: str, reason_code: str) -> int:
    """Cancel every active commit job of one parent inside ``session``.

    No commit here: the caller's transaction decides (``set_memory_enabled``
    commits it together with the switch row and the period record).
    """
    result = session.execute(
        text(
            "UPDATE memory_commit_jobs SET status = 'cancelled', reason_code = :reason, "
            "finished_at = :now, updated_at = :now "
            "WHERE user_id = :uid AND kind = 'commit' AND status IN :statuses"
        ).bindparams(bindparam("statuses", expanding=True), uid=user_id,
                     reason=reason_code, now=_utcnow(), statuses=tuple(ACTIVE_STATUSES)),
    )
    return int(result.rowcount or 0)


# ---------------------------------------------------------------------------
# triggers 3+4: idle window and ended-session backfill (worker tick queries)
# ---------------------------------------------------------------------------

def enqueue_idle_sessions(now: datetime | None = None, limit: int = 50) -> int:
    """Queue conversations idle past the configured window (trigger 3)."""
    if not master_enabled():
        return 0
    now = now or _utcnow()
    idle_from = now - timedelta(seconds=config.commit_idle_seconds())
    from minna.domains.session_center.service import CONVERSATION_MODES, REUSABLE_STATUSES

    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT s.id, s.user_id, s.school_id FROM chat_sessions s "
                "WHERE s.last_active_at IS NOT NULL AND s.last_active_at < :idle_from "
                "AND s.status IN :statuses AND s.mode IN :modes "
                "AND s.ended_at IS NULL "
                "AND NOT EXISTS ("
                "  SELECT 1 FROM memory_commit_jobs j "
                "  WHERE j.session_id = s.id AND j.kind = 'commit' AND j.status IN :statuses_job"
                ") ORDER BY s.last_active_at ASC LIMIT :limit"
            ).bindparams(
                bindparam("statuses", expanding=True),
                bindparam("modes", expanding=True),
                bindparam("statuses_job", expanding=True),
                idle_from=idle_from,
                statuses=tuple(REUSABLE_STATUSES),
                modes=tuple(CONVERSATION_MODES),
                statuses_job=tuple(ACTIVE_STATUSES),
                limit=max(1, int(limit)),
            ),
        ).mappings().all()
    enqueued = 0
    for row in rows:
        result = enqueue_commit(
            str(row["id"]), reason_code=REASON_IDLE,
            user_id=str(row["user_id"]), school_id=row["school_id"],
        )
        if result is not None and not result.get("existing"):
            enqueued += 1
    return enqueued


def enqueue_ended_sessions(now: datetime | None = None, limit: int = 50) -> int:
    """Queue ended conversations that never got a commit (trigger 4, the
    safety net for a missed explicit finish).

    F11 (D-F11-1): a conversation that ended while its parent had the switch
    off was deliberately not committed, not missed. It is skipped whenever its
    ``ended_at`` falls inside one of the parent's recorded ``[off_at, on_at)``
    periods — also while the switch is still off (``on_at IS NULL``). Every
    other ended conversation stays eligible, so the safety net itself is
    untouched.
    """
    if not master_enabled():
        return 0
    now = now or _utcnow()
    lookback = now - timedelta(days=ENDED_LOOKBACK_DAYS)
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT s.id, s.user_id, s.school_id FROM chat_sessions s "
                "WHERE s.ended_at IS NOT NULL AND s.ended_at > :lookback "
                "AND NOT EXISTS ("
                "  SELECT 1 FROM memory_commit_jobs j "
                "  WHERE j.session_id = s.id AND j.kind = 'commit'"
                ") "
                "AND NOT EXISTS ("
                "  SELECT 1 FROM parent_memory_off_periods p "
                "  WHERE p.user_id = s.user_id AND s.ended_at >= p.off_at "
                "  AND (p.on_at IS NULL OR s.ended_at < p.on_at)"
                ") ORDER BY s.ended_at ASC LIMIT :limit"
            ).bindparams(lookback=lookback, limit=max(1, int(limit))),
        ).mappings().all()
    enqueued = 0
    for row in rows:
        result = enqueue_commit(
            str(row["id"]), reason_code=REASON_ENDED_BACKFILL,
            user_id=str(row["user_id"]), school_id=row["school_id"],
        )
        if result is not None and not result.get("existing"):
            enqueued += 1
    return enqueued


# ---------------------------------------------------------------------------
# claim + sync + commit + poll (the worker drives these one tick at a time)
# ---------------------------------------------------------------------------

def claim_pending_jobs(limit: int = 5, worker_id: str = "memory-commit-worker") -> list[dict[str, Any]]:
    """Claim due pending jobs with ``FOR UPDATE SKIP LOCKED``.

    Claiming bumps ``attempts`` and keeps the row ``pending``: the worker
    advances it to ``accepted`` only once the upstream commit answered.
    """
    now = _utcnow()
    claimed: list[dict[str, Any]] = []
    with get_session_factory()() as session:
        rows = session.execute(
            text(
                "SELECT id, session_id, user_id, school_id, synced_turns, total_turns, attempts "
                "FROM memory_commit_jobs "
                "WHERE status = 'pending' AND kind = 'commit' "
                "AND (not_before IS NULL OR not_before <= :now) "
                "AND attempts < :max_attempts "
                "ORDER BY created_at ASC LIMIT :limit "
                "FOR UPDATE SKIP LOCKED"
            ).bindparams(now=now, max_attempts=MAX_ATTEMPTS, limit=max(1, int(limit))),
        ).mappings().all()
        for row in rows:
            session.execute(
                text("UPDATE memory_commit_jobs SET attempts = attempts + 1, updated_at = :now WHERE id = :id"),
                {"now": now, "id": row["id"]},
            )
            claimed.append(dict(row))
        session.commit()
    return claimed


def sync_and_commit_job(job: dict[str, Any]) -> dict[str, Any]:
    """Sync the not-yet-synced turns upstream, then fire the two-phase commit.

    Returns ``{"status": "accepted"|"failed", "reason_code": str}``; the job
    row is advanced accordingly. A sync/commit failure is a retryable failure
    (``not_before`` pushed forward), not an alert on its own.
    """
    session_id = str(job["session_id"])
    watermark = int(job.get("synced_turns") or 0)
    try:
        # Everything here rides the trusted gateway routes: this module runs in
        # the worker process, which never holds the OpenViking root key.
        gateway.create_session(session_id)
        turns = transcript_turns(session_id, after_watermark=watermark)
        if turns:
            gateway.add_messages(session_id, turns)
    except gateway.GatewayUnavailable as exc:
        return _defer_job(job, REASON_UPSTREAM_UNREACHABLE, detail=exc.reason)
    total = watermark + len(turns)
    if turns:
        # The batch is upstream already: pin the watermark BEFORE the commit
        # call, so a commit failure (or a crash between the two) re-syncs only
        # the still-missing tail instead of resending the accepted batch.
        _update_job(job["id"], synced_turns=total)
    try:
        handle = gateway.commit_session(session_id)
    except gateway.GatewayUnavailable as exc:
        return _defer_job(job, REASON_UPSTREAM_UNREACHABLE, detail=exc.reason)
    status = STATUS_ACCEPTED if handle.get("task_id") else STATUS_FAILED
    reason = "" if status == STATUS_ACCEPTED else REASON_ARCHIVE_FAILED
    _update_job(
        job["id"],
        status=status,
        upstream_task_id=handle.get("task_id") or None,
        archive_uri=handle.get("archive_uri") or None,
        synced_turns=total,
        total_turns=total,
        reason_code=reason,
    )
    if status == STATUS_FAILED:
        _alert("commit_rejected", job, reason)
    return {"status": status, "reason_code": reason}


def poll_accepted_jobs(limit: int = 5) -> int:
    """Advance ``accepted`` jobs whose upstream task reached a terminal state.

    Returns the number of jobs resolved (completed / skipped / failed).
    """
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT id, session_id, user_id, school_id, archive_uri, upstream_task_id, "
                "archive_retry_used FROM memory_commit_jobs "
                "WHERE status = 'accepted' AND kind = 'commit' AND upstream_task_id IS NOT NULL "
                "ORDER BY updated_at ASC LIMIT :limit"
            ),
            {"limit": max(1, int(limit))},
        ).mappings().all()
    resolved = 0
    for row in rows:
        if _resolve_accepted_job(dict(row)):
            resolved += 1
    return resolved


def _resolve_accepted_job(job: dict[str, Any]) -> bool:
    session_id = str(job["session_id"])
    try:
        state = gateway.task_status(session_id, str(job["upstream_task_id"]))
    except gateway.GatewayUnavailable as exc:
        # Transient: leave it accepted; the patrol turns it into an alert when
        # the task stays unreadable past TASK_TIMEOUT_SECONDS.
        logger.info("memory_commit poll wait job=%s reason=%s", job["id"], exc.reason)
        return False
    status = str(state.get("status") or "")
    if status not in ("completed", "failed", "skipped", "cancelled"):
        return False
    if status in ("completed", "skipped"):
        _finalize_commit(job, status, _read_commit_diff(job))
        return True
    # failed / cancelled: the archive gets exactly one retry, then the job
    # fails with a reason code (the alert), never silently.
    if not job.get("archive_retry_used"):
        retried = _retry_archive_once(job)
        if retried:
            return False
    _update_job(job["id"], status=STATUS_FAILED, reason_code=REASON_ARCHIVE_FAILED,
                finished_at=_utcnow())
    _alert("commit_failed", job, REASON_ARCHIVE_FAILED)
    return True


def _read_commit_diff(job: dict[str, Any]) -> dict[str, Any]:
    """Operation counts, memory-type keys and the touched URIs of the commit;
    never the extracted text itself."""
    archive_uri = str(job.get("archive_uri") or "")
    session_id = str(job.get("session_id") or "")
    if not archive_uri or not session_id:
        return {}
    try:
        payload = gateway.memory_diff_summary(session_id, archive_uri)
    except gateway.GatewayUnavailable as exc:
        logger.info("memory_commit diff skip job=%s reason=%s", job["id"], exc.reason)
        return {}
    return payload if isinstance(payload, dict) else {}


# Documents one reconcile may re-read for the child real-name scrub (FC-14):
# the commit only touches the four whitelisted memory types, so this bounds
# the sweep without ever being the real constraint.
MAX_SCRUB_DOCS = 20


def _scrub_committed_documents(job: dict[str, Any], uris: Any) -> int:
    """Scrub the child's real name out of the documents this commit wrote.

    The extraction can lift the name out of the parent's own words into the
    committed memories; the six-slot backfill only cleans what WE write, so
    the reconcile re-reads the diff-touched documents (their ids arrived from
    the gateway route; the contents never pass through a log line) and
    rewrites the ones that carry a name. Best effort: a document we cannot
    read skips with a reason code, an unreachable gateway ends this round.
    """
    targets = [str(uri) for uri in (uris or []) if uri][:MAX_SCRUB_DOCS]
    if not targets:
        return 0
    session_id = str(job["session_id"])
    names = _child_name_candidates(parent_words(session_id))
    if not names:
        return 0
    scrubbed = 0
    for uri in targets:
        try:
            payload = gateway.memory_file(uri, session_id)
            content = str(payload.get("content") or "") if payload.get("exists") else ""
            if not content:
                continue
            cleaned = content
            for name in names:
                cleaned = cleaned.replace(name, "孩子")
            if cleaned != content:
                gateway.write_memory(uri, cleaned, session_id)
                scrubbed += 1
                logger.info("memory_commit diff scrub job=%s doc=%s", job["id"], uri)
        except gateway.GatewayUnavailable as exc:
            if exc.status in (400, 404):
                # Not ours to read (allowlist refused) or already gone: skip
                # this document, keep the sweep going.
                logger.info("memory_commit diff scrub skip job=%s doc=%s reason=%s",
                            job["id"], uri, str(exc.reason)[:60])
                continue
            logger.warning("memory_commit diff scrub stopped job=%s doc=%s reason=%s",
                           job["id"], uri, str(exc.reason)[:60])
            break
    return scrubbed


def _finalize_commit(job: dict[str, Any], status: str, diff: dict[str, Any]) -> None:
    session_id = str(job["session_id"])
    backfilled = 0
    name_scrubbed = 0
    docs_scrubbed = 0
    if status == STATUS_COMPLETED:
        # Scrub first, backfill second: the facts document the backfill reads
        # and rewrites must already be clean, or the backfill would copy the
        # extraction's name straight back in.
        try:
            docs_scrubbed = _scrub_committed_documents(job, diff.get("changed_uris"))
        except Exception as exc:  # noqa: BLE001 - the commit stands, the scrub is best effort
            logger.info("memory_commit diff scrub skip job=%s reason=%s",
                        job["id"], str(exc)[:MAX_LOG_CHARS])
        try:
            backfilled, name_scrubbed = reconcile_six_slots(session_id, str(job["user_id"]))
        except Exception as exc:  # noqa: BLE001 - the commit stands, the check is best effort
            logger.info("memory_commit reconcile skip job=%s reason=%s",
                        job["id"], str(exc)[:MAX_LOG_CHARS])
    now = _utcnow()
    with get_session_factory()() as session:
        session.execute(
            text(
                "UPDATE memory_commit_jobs SET status = :status, reason_code = NULL, "
                "finished_at = :now, updated_at = :now, synced_turns = total_turns "
                "WHERE id = :id"
            ),
            {"status": status, "now": now, "id": job["id"]},
        )
        # FC-15: upsert, not update — a parent who never touched the switch
        # has no settings row, and a plain UPDATE would leave their committed
        # memory outside the retention sweep forever.
        session.execute(
            text(
                "INSERT INTO parent_memory_settings (id, school_id, user_id, memory_enabled, "
                "last_commit_at, updated_at) VALUES (:id, :school_id, :uid, TRUE, :now, :now) "
                "ON CONFLICT (user_id) DO UPDATE SET "
                "last_commit_at = EXCLUDED.last_commit_at, updated_at = EXCLUDED.updated_at"
            ),
            {"id": new_id("pms"), "school_id": job.get("school_id") or "sz_pilot",
             "uid": job["user_id"], "now": now},
        )
        session.commit()
    logger.info(
        "memory_commit done job=%s status=%s adds=%s updates=%s backfilled=%s "
        "name_scrubbed=%s docs_scrubbed=%s",
        job["id"], status, (diff.get("summary") or {}).get("counts", {}).get("adds", 0),
        (diff.get("summary") or {}).get("counts", {}).get("updates", 0),
        backfilled, name_scrubbed, docs_scrubbed,
    )


def _retry_archive_once(job: dict[str, Any]) -> bool:
    """One hash-bound archive retry; True when a retry task was started.

    The retry answers a NEW upstream task id: the job row must follow it, or
    every later poll would still read the dead task and judge the job failed
    no matter how the retry went.
    """
    session_id = str(job["session_id"])
    archive_uri = str(job.get("archive_uri") or "")
    archive_id = archive_uri.rstrip("/").split("/")[-1] if archive_uri else ""
    if not archive_id:
        return False
    try:
        detail = gateway.archive_detail(session_id, archive_id)
        sha = str(detail.get("messages_sha256") or "")
        if not sha:
            return False
        handle = gateway.retry_archive(session_id, archive_id, sha)
    except gateway.GatewayUnavailable as exc:
        logger.info("memory_commit retry refused job=%s reason=%s", job["id"], str(exc.reason)[:60])
        return False
    new_task_id = str(handle.get("task_id") or "")
    _update_job(job["id"], archive_retry_used=True,
                upstream_task_id=new_task_id or None)
    logger.info("memory_commit archive retry job=%s attempt=1", job["id"])
    return True


def _defer_job(job: dict[str, Any], reason_code: str, detail: str = "") -> dict[str, Any]:
    """Push the job's ``not_before`` forward; fail it after MAX_ATTEMPTS."""
    attempts = int(job.get("attempts") or 0) + 1
    now = _utcnow()
    if attempts >= MAX_ATTEMPTS:
        _update_job(job["id"], status=STATUS_FAILED, reason_code=reason_code,
                    finished_at=now)
        _alert("commit_gave_up", job, reason_code, detail=detail)
        return {"status": STATUS_FAILED, "reason_code": reason_code}
    not_before = now + timedelta(seconds=PENDING_BACKOFF_SECONDS * attempts)
    _update_job(job["id"], status=STATUS_PENDING, reason_code=reason_code, not_before=not_before)
    return {"status": STATUS_PENDING, "reason_code": reason_code}


def _update_job(job_id: str, **fields: Any) -> None:
    if not fields:
        return
    columns = {
        "status": "status", "upstream_task_id": "upstream_task_id",
        "archive_uri": "archive_uri", "synced_turns": "synced_turns",
        "total_turns": "total_turns", "archive_retry_used": "archive_retry_used",
        "attempts": "attempts",
        "reason_code": "reason_code", "not_before": "not_before",
        "finished_at": "finished_at",
    }
    assignments = []
    params: dict[str, Any] = {"id": job_id, "now": _utcnow()}
    for name, column in columns.items():
        if name in fields:
            assignments.append(f"{column} = :{name}")
            params[name] = fields[name]
    assignments.append("updated_at = :now")
    with get_session_factory()() as session:
        session.execute(
            text(f"UPDATE memory_commit_jobs SET {', '.join(assignments)} WHERE id = :id"),
            params,
        )
        session.commit()


def _alert(event: str, job: dict[str, Any], reason_code: str, detail: str = "") -> None:
    """The alert channel: reason code + ids, never content."""
    logger.warning(
        "memory_commit alert event=%s job=%s session_hash=%s user_hash=%s reason=%s detail=%s",
        event, job.get("id"), _hash(str(job.get("session_id") or "")),
        _hash(str(job.get("user_id") or "")), reason_code, str(detail)[:60],
    )


# ---------------------------------------------------------------------------
# trigger 5: stuck-job patrol (re-drive or give up with a reason code)
# ---------------------------------------------------------------------------

def patrol_stuck_jobs(now: datetime | None = None) -> dict[str, int]:
    """Re-drive stuck jobs; give up (with an alert) past MAX_ATTEMPTS.

    An ``accepted`` job past its poll deadline is checked upstream first: a
    task that is still ``running`` (or already finished) is a healthy slow
    extraction — its deadline is extended (the row's ``updated_at`` anchor) or
    it is settled, and its single archive retry is NOT burned on it.
    """
    now = now or _utcnow()
    result = {"pending_redriven": 0, "failed": 0, "task_timed_out": 0, "deadline_extended": 0}
    stuck_before = now - timedelta(seconds=STUCK_AFTER_SECONDS)
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT id, session_id, user_id, attempts FROM memory_commit_jobs "
                "WHERE kind = 'commit' AND status = 'pending' "
                "AND attempts > 0 AND updated_at < :stuck_before "
                "ORDER BY updated_at ASC LIMIT 50"
            ),
            {"stuck_before": stuck_before},
        ).mappings().all()
    for row in rows:
        attempts = int(row["attempts"] or 0)
        if attempts >= MAX_ATTEMPTS:
            _update_job(row["id"], status=STATUS_FAILED, reason_code=REASON_STUCK,
                        finished_at=now)
            _alert("commit_stuck", dict(row), REASON_STUCK)
            result["failed"] += 1
            continue
        _update_job(row["id"], status=STATUS_PENDING,
                    not_before=now + timedelta(seconds=PENDING_BACKOFF_SECONDS))
        result["pending_redriven"] += 1

    task_deadline = now - timedelta(seconds=TASK_TIMEOUT_SECONDS)
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT id, session_id, user_id, school_id, archive_uri, "
                "upstream_task_id, archive_retry_used "
                "FROM memory_commit_jobs WHERE kind = 'commit' AND status = 'accepted' "
                "AND updated_at < :deadline ORDER BY updated_at ASC LIMIT 50"
            ),
            {"deadline": task_deadline},
        ).mappings().all()
    for row in rows:
        job = dict(row)
        try:
            state = gateway.task_status(job["session_id"], str(job["upstream_task_id"]))
        except gateway.GatewayUnavailable as exc:
            logger.info("memory_commit patrol unreadable job=%s reason=%s",
                        job["id"], str(exc.reason)[:60])
            state = {}
        task_state = str(state.get("status") or "")
        if task_state in ("pending", "running"):
            # Upstream still working: push the deadline out (updated_at is the
            # patrol's anchor) instead of killing a healthy slow task.
            _touch_job(job["id"])
            result["deadline_extended"] += 1
            continue
        if task_state in ("completed", "skipped"):
            # It actually finished while the deadline passed: settle it, never
            # retry or fail a task that succeeded.
            _finalize_commit(job, task_state, _read_commit_diff(job))
            result["task_timed_out"] += 1
            continue
        # Terminal failed/cancelled — or the task is unreadable and we cannot
        # prove progress: exactly one retry, then failed with a reason code.
        if not job.get("archive_retry_used") and _retry_archive_once(job):
            result["task_timed_out"] += 1
            continue
        _update_job(job["id"], status=STATUS_FAILED, reason_code=REASON_TASK_TIMEOUT,
                    finished_at=now)
        _alert("commit_task_timeout", job, REASON_TASK_TIMEOUT)
        result["failed"] += 1
    return result


def _touch_job(job_id: str) -> None:
    """Bump ``updated_at`` (the patrol deadline anchor) without other edits."""
    with get_session_factory()() as session:
        session.execute(
            text("UPDATE memory_commit_jobs SET updated_at = :now WHERE id = :id"),
            {"now": _utcnow(), "id": job_id},
        )
        session.commit()


# ---------------------------------------------------------------------------
# six-item check (FC-14): fixed-format backfill, child real name removed
# ---------------------------------------------------------------------------

def reconcile_six_slots(session_id: str, parent_user_id: str) -> tuple[int, int]:
    """Backfill filled slots the commit missed; returns (backfilled, scrubbed).

    A slot is backfilled only when ALL of these hold:
    - the working memory has a value for it;
    - the value appears in the PARENT's own words (assistant suggestions are
      not 试过的方法 — a proposed method the parent never tried stays out);
    - the committed facts document does not carry the value yet.

    OV-P2 (Design 3.2): 「核心困扰」 additionally refuses the internal
    topic-subject enum — it falls back to the session's durable core-issue
    fragment and is skipped with ``reason=topic_subject_unverified`` when even
    that is missing or lacks parent-word evidence, so a routing enum can never
    be written into the parent's profile as if it were their words.

    The child's real name is removed from the value before it is written — and
    from the committed document the backfill reads and rewrites, so a name the
    extraction lifted into it is never copied straight back in.
    """
    slots = slot_values(session_id)
    if not slots:
        return 0, 0
    evidence = parent_words(session_id)
    core_issue = core_issue_text(session_id)
    names = _child_name_candidates(evidence)
    uri = profile_uri(parent_user_id)
    payload = gateway.memory_file(uri, session_id)
    document = str(payload.get("content") or "") if payload.get("exists") else ""
    for name in names:
        document = document.replace(name, "孩子")
    lines: list[str] = []
    scrubbed = 0
    for key in SLOT_KEYS:
        value = slots.get(key)
        if not value:
            continue
        # 试过的方法 is the one slot where assistant suggestions routinely
        # pollute the value, so it demands literal evidence in the parent's
        # own words; the other slots are the parent's own statements.
        if key == SLOT_TRIED_METHODS and value not in evidence:
            logger.info(
                "memory_commit slot skipped session_hash=%s slot=%s reason=suggestion_only",
                _hash(session_id), key,
            )
            continue
        # OV-P2 (Design 3.2): the internal topic-subject enum never reaches
        # the document. The 「核心困扰」 line falls back to the durable
        # core-issue fragment, and ONLY a value the parent literally said is
        # written — anything unverifiable is skipped with a reason code.
        if key == SLOT_TOPIC_SUBJECT and (
                value.lower() in _INTERNAL_TOPIC_ENUMS or value not in evidence):
            value = core_issue
            if (not value
                    or value.lower() in _INTERNAL_TOPIC_ENUMS
                    or value not in evidence):
                logger.info(
                    "memory_commit slot skipped session_hash=%s slot=%s "
                    "reason=topic_subject_unverified",
                    _hash(session_id), key,
                )
                continue
        cleaned, was_scrubbed = _strip_child_name(value, evidence)
        scrubbed += int(was_scrubbed)
        if cleaned in document:
            continue
        lines.append(BACKFILL_LINE_TEMPLATE.format(label=SLOT_LABELS[key], value=cleaned))
        if len(lines) >= BACKFILL_MAX_LINES:
            break
    if not lines:
        return 0, scrubbed
    body = "\n".join(lines)
    updated = f"{document.rstrip()}\n{body}\n" if document.strip() else f"{body}\n"
    gateway.write_memory(uri, updated, session_id)
    logger.info(
        "memory_commit backfill session_hash=%s slots=%s scrubbed=%s",
        _hash(session_id), len(lines), scrubbed,
    )
    return len(lines), scrubbed


def _strip_child_name(value: str, parent_words_text: str) -> tuple[str, bool]:
    """Remove the child's real name from ``value`` (replaced with 孩子)."""
    names = _child_name_candidates(parent_words_text)
    cleaned = value
    scrubbed = False
    for name in names:
        if name and name in cleaned:
            cleaned = cleaned.replace(name, "孩子")
            scrubbed = True
    return cleaned, scrubbed


def _child_name_candidates(parent_words_text: str) -> set[str]:
    candidates: set[str] = set()
    for match in _CHILD_NAME_RE.finditer(parent_words_text or ""):
        candidate = match.group(1)
        if candidate and candidate not in _NAME_STOPWORDS:
            candidates.add(candidate)
    return candidates


# ---------------------------------------------------------------------------
# consent withdrawal: deferred OpenViking purge jobs (Spec N-6)
# ---------------------------------------------------------------------------

PURGE_BACKOFF_SECONDS = 60
PURGE_BACKOFF_MAX_SECONDS = 900
# Page size of the conversation scan a withdrawal queues deletions for. The
# scan loops until exhausted: a single LIMIT here would silently drop every
# conversation past the first page out of the withdrawal.
PURGE_SESSION_PAGE_SIZE = 200


def enqueue_purge_jobs_for_user(
    user_id: str,
    school_id: str | None,
    reason_code: str = REASON_WITHDRAWN,
) -> dict[str, int]:
    """Queue the upstream deletions that follow a consent withdrawal.

    One ``kind='purge'`` job per conversation copy plus one parent-level job
    for the committed memories. These rows are DB-only (no upstream call), so
    withdrawal can never fail because OpenViking is down — the deletion itself
    is executed by :func:`process_pending_purge_jobs` and retried until it
    succeeds (Spec N-6: registered, queryable, never silent).

    Two callers: the consent withdrawal (``reason_code='consent_withdrawn'``)
    and, since C-3, the ops execution of a parent delete request
    (``reason_code='parent_request'`` — the old worker path never queued these
    at all; ``parent_requests.service.execute_delete_request`` does now).

    Called BEFORE the local purge deletes the conversation rows: the session
    ids are read from ``chat_sessions`` here.
    """
    now = _utcnow()
    session_ids: list[str] = []
    with get_engine().connect() as conn:
        offset = 0
        while True:
            rows = conn.execute(
                text(
                    "SELECT id FROM chat_sessions WHERE user_id = :uid "
                    "ORDER BY created_at ASC, id ASC LIMIT :limit OFFSET :offset"
                ),
                {"uid": user_id, "limit": PURGE_SESSION_PAGE_SIZE, "offset": offset},
            ).all()
            if not rows:
                break
            session_ids.extend(str(row[0]) for row in rows)
            if len(rows) < PURGE_SESSION_PAGE_SIZE:
                break
            offset += PURGE_SESSION_PAGE_SIZE
    jobs = 0
    with get_session_factory()() as session:
        # Stop any commit still in flight: a withdrawn parent's words must not
        # be extracted into memories after the withdrawal.
        session.execute(
            text(
                "UPDATE memory_commit_jobs SET status = 'cancelled', reason_code = :reason, "
                "finished_at = :now, updated_at = :now "
                "WHERE user_id = :uid AND kind = 'commit' AND status IN :statuses"
            ).bindparams(bindparam("statuses", expanding=True), uid=user_id,
                         reason=reason_code, now=now, statuses=tuple(ACTIVE_STATUSES)),
        )
        for session_id in session_ids:
            session.execute(
                text(
                    "INSERT INTO memory_commit_jobs (id, school_id, kind, session_id, user_id, "
                    "status, reason_code, created_at, updated_at) "
                    "VALUES (:id, :school_id, 'purge', :sid, :uid, 'pending', :reason, :now, :now)"
                ),
                {"id": new_id("mcj"), "school_id": school_id or "sz_pilot", "sid": session_id,
                 "uid": user_id, "reason": reason_code, "now": now},
            )
            jobs += 1
        # The committed memories themselves (facts document + episodic tree).
        session.execute(
            text(
                "INSERT INTO memory_commit_jobs (id, school_id, kind, session_id, user_id, "
                "status, reason_code, created_at, updated_at) "
                "VALUES (:id, :school_id, 'purge', NULL, :uid, 'pending', :reason, :now, :now)"
            ),
            {"id": new_id("mcj"), "school_id": school_id or "sz_pilot",
             "uid": user_id, "reason": reason_code, "now": now},
        )
        session.commit()
    logger.info(
        "memory_commit purge queued user_hash=%s sessions=%s reason=%s",
        _hash(user_id), jobs, reason_code,
    )
    return {"purge_jobs": jobs + 1, "session_jobs": jobs}


def process_pending_purge_jobs(limit: int = 20) -> dict[str, int]:
    """Execute pending upstream deletions; unreachable upstream retries later.

    Purge jobs never give up: a gateway failure only pushes ``not_before``
    forward and raises one alert per attempt (reason code, no content), so a
    withdrawn parent's upstream memory cannot quietly outlive the withdrawal.
    """
    now = _utcnow()
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT id, session_id, user_id, attempts FROM memory_commit_jobs "
                "WHERE kind = 'purge' AND status = 'pending' "
                "AND (not_before IS NULL OR not_before <= :now) "
                "ORDER BY created_at ASC LIMIT :limit"
            ),
            {"now": now, "limit": max(1, int(limit))},
        ).mappings().all()
    done = 0
    deferred = 0
    for row in rows:
        job = dict(row)
        session_id = job.get("session_id")
        user_id = str(job["user_id"])
        try:
            if session_id:
                # The stored owner rides along: by the time a withdrawal purge
                # runs, the local conversation row is often already gone, so
                # the gateway could not resolve the parent from it anymore.
                gateway.delete_session(str(session_id), user_id=user_id)
            else:
                gateway.delete_parent_memory(user_id)
        except gateway.GatewayUnavailable as exc:
            attempts = int(job.get("attempts") or 0) + 1
            delay = min(PURGE_BACKOFF_SECONDS * attempts, PURGE_BACKOFF_MAX_SECONDS)
            _update_job(job["id"], attempts=attempts,
                        reason_code=REASON_PURGE_UPSTREAM_UNREACHABLE,
                        not_before=now + timedelta(seconds=delay))
            _alert("purge_pending", job, REASON_PURGE_UPSTREAM_UNREACHABLE, detail=exc.reason)
            deferred += 1
            continue
        _update_job(job["id"], status=STATUS_COMPLETED, reason_code=None,
                    finished_at=_utcnow())
        done += 1
        logger.info("memory_commit purge done job=%s kind_target=%s",
                    job["id"], "session" if session_id else "memories")
    return {"purge_done": done, "purge_deferred": deferred}


# ---------------------------------------------------------------------------
# tick entry point (worker beat) + retention sweep
# ---------------------------------------------------------------------------

def process_tick(
    worker_id: str = "memory-commit-worker",
    limit: int = 5,
    budget_seconds: float | None = None,
) -> dict[str, Any]:
    """One time-boxed pass: claim → sync+commit → poll → reconcile → patrol.

    Never waits for an extraction to finish inside the tick: the commit call
    only accepts the task and every poll is a single short upstream call.
    ``budget_seconds`` caps the claim+sync+commit leg on a monotonic clock —
    once spent, the tick stops driving jobs (with one reason-code log line)
    instead of queueing more work into a slow tick; the rest waits for the
    next beat.
    """
    if not master_enabled():
        return {"enabled": False}
    deadline = None if budget_seconds is None else time.monotonic() + max(0.0, float(budget_seconds))

    def _budget_left() -> bool:
        return deadline is None or time.monotonic() < deadline

    claimed: list[dict[str, Any]] = []
    if _budget_left():
        claimed = claim_pending_jobs(limit=limit, worker_id=worker_id)
    committed = 0
    failed = 0
    for index, job in enumerate(claimed):
        if index and not _budget_left():
            logger.info("memory_commit tick budget stop worker=%s reason=tick_budget unprocessed=%s",
                        worker_id, len(claimed) - index)
            _release_unprocessed_jobs([str(item["id"]) for item in claimed[index:]])
            break
        outcome = sync_and_commit_job(job)
        if outcome["status"] == STATUS_ACCEPTED:
            committed += 1
        elif outcome["status"] == STATUS_FAILED:
            failed += 1
    polled = poll_accepted_jobs(limit=max(limit, 5))
    patrol = patrol_stuck_jobs()
    return {
        "enabled": True,
        "claimed": len(claimed),
        "committed": committed,
        "failed": failed,
        "polled": polled,
        "patrol": patrol,
    }


def _release_unprocessed_jobs(job_ids: list[str]) -> None:
    """Give back the claim-bumped attempts of jobs a budget stop never drove.

    ``claim_pending_jobs`` increments ``attempts`` when it claims; a job the
    budget never let us touch must not spend that attempt, or five slow ticks
    would fail it as ``stuck`` without a single upstream try.
    """
    if not job_ids:
        return
    with get_session_factory()() as session:
        session.execute(
            text(
                "UPDATE memory_commit_jobs SET attempts = GREATEST(attempts - 1, 0) "
                "WHERE id IN :ids"
            ).bindparams(bindparam("ids", expanding=True)),
            {"ids": tuple(job_ids)},
        )
        session.commit()


def pending_count() -> int:
    """Cheap probe for schedulers / health checks."""
    with get_engine().connect() as conn:
        return int(conn.execute(
            text("SELECT COUNT(*) FROM memory_commit_jobs WHERE status IN :statuses "
                 "AND kind = 'commit'").bindparams(bindparam("statuses", expanding=True),
                                                   statuses=tuple(ACTIVE_STATUSES)),
        ).scalar() or 0)


def retention_sweep(now: datetime | None = None) -> dict[str, Any]:
    """Delete memories older than the retention window (FC-15).

    Disabled unless ``MINNA_MEMORY_RETENTION_DAYS`` is set — the mechanism
    exists, but no deployment sweeps anything by default.
    """
    days = config.memory_retention_days()
    if days is None:
        return {"retention_days": None, "purged_parents": 0}
    now = now or _utcnow()
    cutoff = now - timedelta(days=days)
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT user_id, school_id FROM parent_memory_settings "
                "WHERE last_commit_at IS NOT NULL AND last_commit_at < :cutoff LIMIT 50"
            ),
            {"cutoff": cutoff},
        ).mappings().all()
    purged = 0
    for row in rows:
        user_id = str(row["user_id"])
        try:
            gateway.delete_parent_memory(user_id)
        except gateway.GatewayUnavailable as exc:
            logger.warning("memory_commit retention purge failed user_hash=%s reason=%s",
                           _hash(user_id), str(exc.reason)[:60])
            continue
        with get_session_factory()() as session:
            session.execute(
                text("DELETE FROM parent_memory_settings WHERE user_id = :uid"),
                {"uid": user_id},
            )
            session.commit()
        purged += 1
        logger.info("memory_commit retention purge user_hash=%s days=%s", _hash(user_id), days)
    return {"retention_days": days, "purged_parents": purged}
