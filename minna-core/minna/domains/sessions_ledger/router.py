"""Domain 4: Sessions, Queue & Append-Only Minute Ledger (M4/M5/M6/M9).

Explicitly models the 3-stage ladder:
  L1_TEXT (pure text Q&A) -> L2_WEB_VOICE (web voice chat) -> L3_DIGITAL_HUMAN (Baidu 2D avatar).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from minna.domains.sessions_ledger.service import (
    ENDED_STATUS,
    QUEUED_STATUS,
    advance_meter,
    drop_from_queue,
    metered_seconds_of,
    promote_queue,
    queue_position_of,
)
from minna.shared.contracts import (
    AUDIO_CONTINUE_COPY,
    TWO_MINUTE_REMINDER_COPY,
    TWO_MINUTE_WARNING_SECONDS,
    ActorContext,
    InteractionStage,
    SessionStatus,
)
from minna.shared.deps import get_store, require_consented_parent
from minna.shared.store import StateStore, new_id, utc_now_iso

router = APIRouter(tags=["domain:sessions_ledger"])

_IDEMPOTENCY_PREFIX = "session_deduct:"


class SessionAdmitRequest(BaseModel):
    mode: InteractionStage = InteractionStage.L3_DIGITAL_HUMAN
    language: str = "zh-CN"


class TextTurnRequest(BaseModel):
    message: str


class SessionFinishRequest(BaseModel):
    billable_seconds: int = 0
    end_reason: str = "user_hangup"


def _require_owned_session(
    session_id: str, actor: ActorContext, store: StateStore
) -> dict:
    s = store.sessions.get(session_id)
    if not s or s["user_id"] != actor.user_id:
        raise HTTPException(status_code=404, detail={"code": "SESSION_NOT_FOUND"})
    return s


def _timer_should_run(session: dict) -> bool:
    """Billing runs only for L3 digital-human sessions (L1/L2 are always free)."""
    return session["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value


def _settle_deduction(
    session: dict, actor: ActorContext, store: StateStore, requested_seconds: int
) -> tuple[int, dict | None]:
    """Resolve billable seconds for a finish callback (never double-deducts).

    L1/L2 are free (red line #1). L3 prefers the engine-reported value and
    falls back to the server-side meter; the append-only ledger idempotency
    key (`session_deduct:<session_id>`) guarantees a single deduction no
    matter how many times the hangup callback replays.
    """
    if not _timer_should_run(session):
        return 0, None
    deduct = int(requested_seconds) if requested_seconds > 0 else metered_seconds_of(session)
    if deduct <= 0:
        return 0, None
    ledger_row = store.append_ledger(
        user_id=actor.user_id,
        school_id=actor.school_id,
        delta_seconds=-deduct,
        event_type="session_deduct",
        ref_id=session["id"],
        idempotency_key=f"{_IDEMPOTENCY_PREFIX}{session['id']}",
    )
    return deduct, ledger_row


@router.post("/api/v1/sessions/admit")
def admit_session(
    req: SessionAdmitRequest,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Admit L1 text / L2 voice / L3 digital human session with real queue & balance check."""
    # FIFO fairness: waiting parents are promoted into free slots before any
    # new request is served, so nobody can jump an existing queue.
    promote_queue(store)

    balance = store.get_balance_seconds(actor.user_id)
    if req.mode == InteractionStage.L3_DIGITAL_HUMAN:
        if balance <= 0:
            return {
                "status": SessionStatus.DEGRADED_AUDIO.value,
                "remaining_seconds": 0,
                "suggested_action": "continue_audio_chat",
                "copy_zh": AUDIO_CONTINUE_COPY,
            }
        # Red line #5: one concurrent avatar session per parent — queued
        # sessions count too, otherwise re-admitting would bypass the queue.
        already_engaged = any(
            s["user_id"] == actor.user_id and s["status"] != ENDED_STATUS
            for s in store.sessions.values()
            if s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value
        )
        if already_engaged:
            raise HTTPException(status_code=409, detail={"code": "DUPLICATE_ACTIVE_SESSION"})
        if len(store.active_avatar_sessions()) >= store.max_concurrent_avatar:
            sid = new_id("ses")
            store.sessions[sid] = {
                "id": sid,
                "user_id": actor.user_id,
                "school_id": actor.school_id,
                "mode": req.mode.value,
                "language": req.language,
                "status": SessionStatus.QUEUED.value,
                "timer_running": False,
                "first_utterance_at": None,
                "billable_seconds": 0,
                "metered_seconds": 0,
                "warning_2min_sent": False,
                "created_at": utc_now_iso(),
                "ended_at": None,
            }
            if actor.user_id not in store.session_queue:
                store.session_queue.append(actor.user_id)
            pos = queue_position_of(store, actor.user_id)
            return {
                "session_id": sid,
                "mode": req.mode.value,
                "status": SessionStatus.QUEUED.value,
                "queue_position": pos,
                "ahead_count": pos - 1 if pos else 0,
                "remaining_seconds": balance,
                "timer_started": False,
            }

    sid = new_id("ses")
    session = {
        "id": sid,
        "user_id": actor.user_id,
        "school_id": actor.school_id,
        "mode": req.mode.value,
        "language": req.language,
        "status": SessionStatus.READY.value,
        "timer_running": False,
        "first_utterance_at": None,
        "billable_seconds": 0,
        "metered_seconds": 0,
        "warning_2min_sent": False,
        "created_at": utc_now_iso(),
        "ended_at": None,
    }
    store.sessions[sid] = session
    return {
        "session_id": sid,
        "mode": req.mode.value,
        "status": SessionStatus.READY.value,
        "remaining_seconds": balance,
        "timer_started": False,
    }


@router.get("/api/v1/sessions/queue/me")
def get_my_queue_status(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Polling endpoint for the queue page: reports promotion the moment a slot frees up."""
    promote_queue(store)
    session = next(
        (
            s
            for s in store.sessions.values()
            if s["user_id"] == actor.user_id and s["status"] == QUEUED_STATUS
        ),
        None,
    )
    if session:
        pos = queue_position_of(store, actor.user_id)
        return {
            "session_id": session["id"],
            "status": SessionStatus.QUEUED.value,
            "queue_position": pos,
            "ahead_count": pos - 1 if pos else 0,
        }
    # Already promoted (or never queued): surface the newest live session.
    live = next(
        (
            s
            for s in reversed(list(store.sessions.values()))
            if s["user_id"] == actor.user_id and s["status"] != ENDED_STATUS
        ),
        None,
    )
    if live:
        return {"session_id": live["id"], "status": live["status"], "queue_position": None, "ahead_count": 0}
    return {"session_id": None, "status": "not_queued", "queue_position": None, "ahead_count": 0}


@router.post("/api/v1/sessions/{session_id}/cancel-queue")
def cancel_queue(
    session_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Leave the waiting queue voluntarily; frees the flow for parents behind."""
    s = _require_owned_session(session_id, actor, store)
    if s["status"] != QUEUED_STATUS:
        raise HTTPException(status_code=409, detail={"code": "SESSION_NOT_QUEUED"})
    s["status"] = SessionStatus.ENDED.value
    s["ended_at"] = utc_now_iso()
    s["end_reason"] = "queue_cancelled"
    drop_from_queue(store, actor.user_id)
    promote_queue(store)
    return {"session_id": session_id, "status": s["status"], "cancelled": True}


@router.post("/api/v1/sessions/{session_id}/first-utterance")
def mark_first_utterance(
    session_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Billing timer starts ONLY on the parent's first spoken utterance (M4/M6)."""
    s = _require_owned_session(session_id, actor, store)
    if s["status"] == QUEUED_STATUS:
        raise HTTPException(status_code=409, detail={"code": "SESSION_NOT_READY"})
    if s["first_utterance_at"] is None:
        s["first_utterance_at"] = utc_now_iso()
    s["status"] = SessionStatus.ACTIVE.value
    s["timer_running"] = _timer_should_run(s)
    return {
        "session_id": session_id,
        "status": s["status"],
        "timer_running": s["timer_running"],
        "first_utterance_at": s["first_utterance_at"],
    }


@router.post("/api/v1/sessions/{session_id}/pause")
def pause_timer(
    session_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Pause billing timer while parent watches a tool demo or downloads a PDF (M6)."""
    s = _require_owned_session(session_id, actor, store)
    s["status"] = SessionStatus.PAUSED.value
    s["timer_running"] = False
    return {"session_id": session_id, "status": s["status"], "timer_running": False}


@router.post("/api/v1/sessions/{session_id}/resume")
def resume_timer(
    session_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Manual resume only — the mic stays muted until the parent resumes."""
    s = _require_owned_session(session_id, actor, store)
    s["status"] = SessionStatus.ACTIVE.value
    s["timer_running"] = _timer_should_run(s)
    return {"session_id": session_id, "status": s["status"], "timer_running": s["timer_running"]}


@router.post("/api/v1/sessions/{session_id}/tick")
def tick_session_usage(
    session_id: str,
    elapsed_seconds: int,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Evaluate 2-minute spoken reminder and zero-balance audio fallback.

    `elapsed_seconds` is the cumulative billable seconds since the first
    utterance; the server folds it into a monotonic meter so a late or
    duplicated tick can never roll usage backwards.
    """
    s = _require_owned_session(session_id, actor, store)
    metered = advance_meter(s, elapsed_seconds)
    balance = store.get_balance_seconds(actor.user_id)
    projected_remaining = max(0, balance - metered)
    reminder = None
    if (
        _timer_should_run(s)
        and 0 < projected_remaining <= TWO_MINUTE_WARNING_SECONDS
        and not s["warning_2min_sent"]
    ):
        s["warning_2min_sent"] = True
        reminder = TWO_MINUTE_REMINDER_COPY
    degrade_to_audio = _timer_should_run(s) and projected_remaining == 0 and s["status"] != ENDED_STATUS
    if degrade_to_audio:
        s["status"] = SessionStatus.DEGRADED_AUDIO.value
        s["timer_running"] = False
    return {
        "session_id": session_id,
        "metered_seconds": metered,
        "projected_remaining_seconds": projected_remaining,
        "two_minute_reminder": reminder,
        "degrade_to_audio": degrade_to_audio,
        "audio_continue_copy": AUDIO_CONTINUE_COPY if degrade_to_audio else None,
    }


@router.post("/api/v1/sessions/{session_id}/finish")
def finish_session(
    session_id: str,
    req: SessionFinishRequest,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """End session and write an idempotent append-only ledger deduction (M6).

    Hangup callbacks may replay (engine retries, 120s reconnect window
    expiring into a 150s janitor sweep): replays return the original result
    and never append a second deduction row.
    """
    s = _require_owned_session(session_id, actor, store)
    if s["status"] == ENDED_STATUS:
        # Idempotent replay: read back what the first settle already wrote.
        return {
            "session_id": session_id,
            "status": s["status"],
            "deducted_seconds": s["billable_seconds"],
            "remaining_seconds": store.get_balance_seconds(actor.user_id),
            "ledger_entry_id": s.get("ledger_entry_id"),
            "idempotent_replay": True,
        }
    s["status"] = SessionStatus.ENDED.value
    s["timer_running"] = False
    s["ended_at"] = utc_now_iso()
    s["end_reason"] = req.end_reason
    deduct, ledger_row = _settle_deduction(s, actor, store, req.billable_seconds)
    s["billable_seconds"] = deduct
    s["ledger_entry_id"] = ledger_row["id"] if ledger_row else None
    # Freeing a slot may admit the next waiting parent.
    promote_queue(store)
    return {
        "session_id": session_id,
        "status": s["status"],
        "deducted_seconds": deduct,
        "remaining_seconds": store.get_balance_seconds(actor.user_id),
        "ledger_entry_id": s["ledger_entry_id"],
        "idempotent_replay": False,
    }


@router.get("/api/v1/ledger/me")
def get_my_ledger(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """My minute balance plus the append-only transaction history (newest first)."""
    entries = [e for e in store.minute_ledger if e["user_id"] == actor.user_id]
    return {
        "remaining_seconds": store.get_balance_seconds(actor.user_id),
        "monthly_grant_seconds": next(
            (e["delta_seconds"] for e in entries if e["event_type"] == "monthly_grant"), 0
        ),
        "entries": list(reversed(entries)),
    }
