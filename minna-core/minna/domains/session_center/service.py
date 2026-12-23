"""Conversation open / touch / expire + memory & archive persistence.

Every function here is PostgreSQL-only (Phase 4 made the database the single
backend). Raw utterances are stored ONLY through ``append_archive_message``
into ``chat_messages`` — nothing in this module logs content, and the memory
payload carries distilled facts, never transcripts.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from minna.db.models import ChatMessage
from minna.db.session import get_engine, get_session_factory
from minna.shared.contracts import InteractionStage, SessionStatus
from minna.shared.privacy import redact_pii, redact_pii_deep
from minna.shared.store import new_id

# Same window as the brain's state-machine TTL (FR-021 / D-06): a conversation
# with no new message for 2 hours is ended; the next open starts a new one.
CONVERSATION_TTL_SECONDS = 2 * 60 * 60

# Session-archive retention (FR-022 / D-11): per-turn records are purged by
# the worker once they pass 90 days; withdrawal purges immediately.
ARCHIVE_RETENTION_DAYS = 90
MEMORY_RETENTION_SECONDS = CONVERSATION_TTL_SECONDS

# Channels (``chat_sessions.channel``): where the parent currently is. Mode
# keeps its billing meaning; the channel MOVES on a cross-channel switch.
CHANNEL_TEXT = "text"
CHANNEL_VOICE = "voice"
CHANNEL_AVATAR = "avatar"

_MODE_CHANNELS = {
    InteractionStage.L1_TEXT.value: CHANNEL_TEXT,
    InteractionStage.L2_WEB_VOICE.value: CHANNEL_VOICE,
    InteractionStage.L3_DIGITAL_HUMAN.value: CHANNEL_AVATAR,
}

# Conversation rows the center may keep alive / expire. Avatar rows are NOT
# in this set: their lifecycle (queue, promotion, billing timer) belongs to
# the admit/finish machinery and the engine hooks.
CONVERSATION_MODES = (InteractionStage.L1_TEXT.value, InteractionStage.L2_WEB_VOICE.value)
# Live conversation statuses eligible for reuse. ``ended`` rows (and queued
# rows, which belong to the avatar queue) never continue a conversation.
REUSABLE_STATUSES = (
    SessionStatus.READY.value,
    SessionStatus.ACTIVE.value,
    SessionStatus.PAUSED.value,
    SessionStatus.DEGRADED_AUDIO.value,
)


class SessionNotFoundError(LookupError):
    """The referenced conversation row does not exist (internal endpoints
    translate this into 404)."""


def channel_for_mode(mode: str) -> str:
    return _MODE_CHANNELS.get(mode, "")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# conversation open / touch / expire (FR-019)
# ---------------------------------------------------------------------------


def expire_idle_conversations(user_id: str | None = None, now: datetime | None = None) -> int:
    """End conversations idle past the 2-hour window (D-06).

    Only free text/audio conversations are swept — avatar rows are owned by
    the queue/billing machinery. Returns the number of rows ended. ``now`` is
    injectable so tests can backdate ``last_active_at`` without sleeping.
    """
    now = now or _utcnow()
    cutoff = now - timedelta(seconds=CONVERSATION_TTL_SECONDS)
    statement = text(
        "UPDATE chat_sessions SET status = :ended, end_reason = 'idle_timeout', "
        "ended_at = :now "
        "WHERE mode IN (:text, :audio) "
        "AND status NOT IN (:ended, :queued) "
        "AND COALESCE(last_active_at, created_at) < :cutoff"
    )
    params = {
        "ended": SessionStatus.ENDED.value,
        "queued": SessionStatus.QUEUED.value,
        "text": InteractionStage.L1_TEXT.value,
        "audio": InteractionStage.L2_WEB_VOICE.value,
        "cutoff": cutoff,
        "now": now,
    }
    if user_id is not None:
        statement = text(statement.text + " AND user_id = :user_id")
        params["user_id"] = user_id
    with get_engine().begin() as conn:
        result = conn.execute(statement, params)
    return int(result.rowcount or 0)


def open_conversation(
    *,
    user_id: str,
    school_id: str,
    mode: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Return the conversation to talk in: reuse within the 2-hour window,
    otherwise mint a fresh id (FR-019 / D-04).

    A conversation continues when the parent's latest free text/audio row is
    still live (not ended, not queued) and heard from within 2 hours — that
    row IS the conversation, so its id carries over and only ``channel``
    moves. Ended rows never come back: a finished call (or an idled-out
    conversation) means the next open is a NEW conversation with fresh
    billing fields. Avatar admissions never reach this function.

    Returns ``{"session_id", "status", "channel", "reused"}``.
    """
    if mode == InteractionStage.L3_DIGITAL_HUMAN.value:
        raise ValueError("avatar sessions are admitted by the queue machinery")
    now = now or _utcnow()
    expire_idle_conversations(user_id=user_id, now=now)
    channel = channel_for_mode(mode)
    cutoff = now - timedelta(seconds=CONVERSATION_TTL_SECONDS)
    with get_engine().begin() as conn:
        row = conn.execute(
            text(
                "SELECT id, status FROM chat_sessions "
                "WHERE user_id = :user_id AND mode = :mode "
                "AND status IN (:ready, :active, :paused, :degraded) "
                "AND end_reason IS NULL "
                "AND COALESCE(last_active_at, created_at) >= :cutoff "
                "ORDER BY COALESCE(last_active_at, created_at) DESC, created_at DESC "
                "LIMIT 1"
            ),
            {
                "user_id": user_id,
                "mode": mode,
                "ready": SessionStatus.READY.value,
                "active": SessionStatus.ACTIVE.value,
                "paused": SessionStatus.PAUSED.value,
                "degraded": SessionStatus.DEGRADED_AUDIO.value,
                "cutoff": cutoff,
            },
        ).first()
        if row is not None:
            session_id, status = row[0], row[1]
            conn.execute(
                text(
                    "UPDATE chat_sessions SET channel = :channel, last_active_at = :now "
                    "WHERE id = :sid"
                ),
                {"channel": channel, "now": now, "sid": session_id},
            )
            return {
                "session_id": session_id,
                "status": status,
                "channel": channel,
                "reused": True,
            }
        session_id = new_id("ses")
        conn.execute(
            text(
                "INSERT INTO chat_sessions (id, school_id, user_id, mode, status, "
                "channel, last_active_at) "
                "VALUES (:sid, :school_id, :user_id, :mode, :status, :channel, :now)"
            ),
            {
                "sid": session_id,
                "school_id": school_id,
                "user_id": user_id,
                "mode": mode,
                "status": SessionStatus.READY.value,
                "channel": channel,
                "now": now,
            },
        )
    return {"session_id": session_id, "status": SessionStatus.READY.value, "channel": channel, "reused": False}


def touch_conversation(session_id: str, now: datetime | None = None) -> None:
    """A new message or memory write keeps the conversation alive (D-06)."""
    now = now or _utcnow()
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "UPDATE chat_sessions SET last_active_at = :now "
                "WHERE id = :sid AND status NOT IN (:ended, :queued)"
            ),
            {"now": now, "sid": session_id, "ended": SessionStatus.ENDED.value, "queued": SessionStatus.QUEUED.value},
        )


def fetch_session_owner(session_id: str) -> dict[str, Any] | None:
    """The trusted identity bound to a conversation (FR-020 / D-05): callers
    that only know the session id resolve the parent here instead of trusting
    anything a client sent."""
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                "SELECT user_id, school_id, mode, channel, status "
                "FROM chat_sessions WHERE id = :sid"
            ),
            {"sid": session_id},
        ).mappings().first()
    return dict(row) if row is not None else None


# Cap on the internal transcript read (Phase 3 / D-4 brain context refill):
# the brain keeps 5000 chars online, so 200 turns is a generous ceiling.
TRANSCRIPT_MAX_TURNS = 200


def fetch_session_transcript(session_id: str) -> dict[str, Any]:
    """Phase 3 (D-4): the durable archive read back as turns, ordered by
    turn_no then insert order (a parent line before its minna reply).

    The cap keeps the NEWEST turns: the window is taken DESC and reversed in
    Python, so a conversation longer than ``TRANSCRIPT_MAX_TURNS`` serves the
    most recent ``TRANSCRIPT_MAX_TURNS`` messages (an ASC LIMIT would serve
    only the oldest ones and a refilled brain would forget the latest talk).
    Within one turn the DESC/ASC reversal preserves the parent-before-minna
    order (created_at/id tiebreak both ways).

    Read-only companion of ``append_archive_message``: the brain refills its
    online context here after a restart instead of trusting a client window.
    Returns ``{"session_id", "found", "turns": [{role, content, turn_no}]}``
    with ``found=False`` for an unknown conversation — the caller degrades to
    its own fallback, so a missing row is a payload, not an error. Content is
    served over the internal token gate only and never logged.
    """
    with get_engine().connect() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM chat_sessions WHERE id = :sid"), {"sid": session_id}
        ).first()
        rows = None
        if exists is not None:
            rows = conn.execute(
                text(
                    "SELECT role, content, turn_no FROM chat_messages "
                    "WHERE session_id = :sid AND role IN ('parent', 'minna') "
                    "ORDER BY turn_no DESC, created_at DESC, id DESC "
                    "LIMIT :limit"
                ),
                {"sid": session_id, "limit": TRANSCRIPT_MAX_TURNS},
            ).mappings().all()
    if rows is None:
        return {"session_id": session_id, "found": False, "turns": []}
    turns = [
        {
            "role": str(row["role"]),
            "content": str(row["content"] or ""),
            "turn_no": int(row["turn_no"] or 0),
        }
        for row in reversed(rows)
    ]
    return {"session_id": session_id, "found": True, "turns": turns}


# ---------------------------------------------------------------------------
# durable dialogue memory (FR-021 / D-21)
# ---------------------------------------------------------------------------


def get_memory(session_id: str) -> dict[str, Any] | None:
    """The conversation's durable memory; None when absent or expired."""
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                "SELECT stage, facts, summary, updated_at, expires_at "
                "FROM session_memory "
                "WHERE session_id = :sid AND expires_at > :now"
            ),
            {"sid": session_id, "now": _utcnow()},
        ).mappings().first()
    if row is None:
        return None
    facts = row["facts"]
    if isinstance(facts, str):
        try:
            facts = json.loads(facts)
        except ValueError:
            facts = {}
    return {
        "session_id": session_id,
        "stage": row["stage"],
        "facts": facts if isinstance(facts, dict) else {},
        "summary": row["summary"] or "",
        "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
    }


def put_memory(
    *,
    session_id: str,
    stage: str | None,
    facts: dict[str, Any],
    summary: str = "",
    ttl_seconds: int = MEMORY_RETENTION_SECONDS,
    now: datetime | None = None,
) -> None:
    """Upsert the durable memory and slide its expiry forward. The FK to
    ``chat_sessions`` means memory only exists for center-issued
    conversations; a missing row raises ``SessionNotFoundError`` (the brain
    swallows it — one-off conversations have nothing to persist). facts and
    summary are masked with the P9 rule set before they persist (D-F22-3)."""
    now = now or _utcnow()
    expires_at = now + timedelta(seconds=max(1, int(ttl_seconds)))
    owner = fetch_session_owner(session_id)
    if owner is None:
        raise SessionNotFoundError(session_id)
    try:
        with get_session_factory()() as session:
            session.execute(
                text(
                    "INSERT INTO session_memory (session_id, school_id, stage, facts, "
                    "summary, updated_at, expires_at) "
                    "VALUES (:sid, :school_id, :stage, CAST(:facts AS JSONB), :summary, :now, :expires) "
                    "ON CONFLICT (session_id) DO UPDATE SET "
                    "stage = EXCLUDED.stage, facts = EXCLUDED.facts, "
                    "summary = EXCLUDED.summary, updated_at = EXCLUDED.updated_at, "
                    "expires_at = EXCLUDED.expires_at"
                ),
                {
                    "sid": session_id,
                    "school_id": owner["school_id"],
                    "stage": stage,
                    "facts": json.dumps(redact_pii_deep(facts), ensure_ascii=False),
                    "summary": redact_pii(summary or "")[:1000],
                    "now": now,
                    "expires": expires_at,
                },
            )
            session.commit()
    except IntegrityError as exc:
        raise SessionNotFoundError(session_id) from exc
    touch_conversation(session_id, now=now)


# ---------------------------------------------------------------------------
# conversation archive (FR-022 / D-21)
# ---------------------------------------------------------------------------


def append_archive_message(
    *,
    session_id: str,
    role: str,
    content: str,
    turn_no: int | None = None,
    asr_ms: int | None = None,
    first_token_ms: int | None = None,
    tts_first_chunk_ms: int | None = None,
    total_ms: int | None = None,
    citations: dict[str, Any] | list[Any] | None = None,
    model_version: str | None = None,
    language: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Persist one conversation turn server-side (FR-022).

    The parent turn (``role='parent'``) allocates its turn number
    (``MAX(turn_no) + 1`` over the session's parent turns); the minna reply
    reuses the same number, so a turn reads as one parent line + one minna
    line. The identity stored is the session row's OWN user — the writer
    cannot attribute the turn to anyone else. A missing session row raises
    ``SessionNotFoundError`` (callers degrade per Spec: archive failures
    never break the conversation).
    """
    now = now or _utcnow()
    owner = fetch_session_owner(session_id)
    if owner is None:
        raise SessionNotFoundError(session_id)
    if role == "parent" and turn_no is None:
        with get_engine().begin() as conn:
            row = conn.execute(
                text(
                    "SELECT COALESCE(MAX(turn_no), 0) + 1 FROM chat_messages "
                    "WHERE session_id = :sid AND role = 'parent'"
                ),
                {"sid": session_id},
            ).scalar()
            turn_no = int(row or 1)
    if turn_no is None:
        raise ValueError("minna turns must carry the parent turn_no")
    # P9 (Q-8): mask personal information BEFORE the raw utterance persists —
    # this is one of the only two transcript write paths in the codebase.
    content = redact_pii(content)
    message = ChatMessage(
        id=new_id("msg"),
        school_id=owner["school_id"],
        session_id=session_id,
        user_id=owner["user_id"],
        role=role,
        content=content,
        turn_no=int(turn_no),
        asr_ms=asr_ms,
        first_token_ms=first_token_ms,
        tts_first_chunk_ms=tts_first_chunk_ms,
        total_ms=total_ms,
        citations=citations,
        model_version=model_version,
        language=language,
    )
    with get_session_factory()() as session:
        session.add(message)
        session.commit()
    touch_conversation(session_id, now=now)
    return {"message_id": message.id, "session_id": session_id, "turn_no": int(turn_no)}


# ---------------------------------------------------------------------------
# retention purge (FR-022/FR-023) — called by worker/data_purge each tick
# ---------------------------------------------------------------------------


def purge_expired_records(
    *, archive_retention_days: int = ARCHIVE_RETENTION_DAYS, now: datetime | None = None
) -> dict[str, int]:
    """Delete expired ``session_memory`` rows and archive turns older than
    the 90-day retention. Counts only — never content in logs. Memory rows
    expire exactly when ``get_memory`` stops serving them (``expires_at``
    passed), so the table never keeps dead rows past one worker tick."""
    now = now or _utcnow()
    archive_cutoff = now - timedelta(days=archive_retention_days)
    with get_engine().begin() as conn:
        memory_count = int(
            conn.execute(
                text("DELETE FROM session_memory WHERE expires_at < :cutoff"),
                {"cutoff": now},
            ).rowcount
            or 0
        )
        archive_count = int(
            conn.execute(
                text("DELETE FROM chat_messages WHERE created_at < :cutoff"),
                {"cutoff": archive_cutoff},
            ).rowcount
            or 0
        )
    return {"expired_session_memory": memory_count, "archived_messages_over_retention": archive_count}
