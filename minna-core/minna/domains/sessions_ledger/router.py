"""Domain 4: Sessions, Queue & Append-Only Minute Ledger (M4/M5/M6/M9).

Explicitly models the 3-stage ladder:
  L1_TEXT (pure text Q&A) -> L2_WEB_VOICE (web voice chat) -> L3_DIGITAL_HUMAN (Baidu 2D avatar).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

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


class SessionAdmitRequest(BaseModel):
    mode: InteractionStage = InteractionStage.L3_DIGITAL_HUMAN
    language: str = "zh-CN"


class TextTurnRequest(BaseModel):
    message: str


class SessionFinishRequest(BaseModel):
    billable_seconds: int = 0
    end_reason: str = "user_hangup"


@router.post("/api/v1/sessions/admit")
def admit_session(
    req: SessionAdmitRequest,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Admit L1 text / L2 voice / L3 digital human session with real queue & balance check."""
    balance = store.get_balance_seconds(actor.user_id)
    if req.mode == InteractionStage.L3_DIGITAL_HUMAN:
        if balance <= 0:
            return {
                "status": SessionStatus.DEGRADED_AUDIO.value,
                "remaining_seconds": 0,
                "suggested_action": "continue_audio_chat",
                "copy_zh": AUDIO_CONTINUE_COPY,
            }
        active = store.active_avatar_sessions()
        # Prevent duplicate session initiation by the same user.
        if any(s["user_id"] == actor.user_id for s in active):
            raise HTTPException(status_code=409, detail={"code": "DUPLICATE_ACTIVE_SESSION"})
        if len(active) >= store.max_concurrent_avatar:
            if actor.user_id not in store.session_queue:
                store.session_queue.append(actor.user_id)
            pos = store.session_queue.index(actor.user_id) + 1
            return {
                "status": SessionStatus.QUEUED.value,
                "queue_position": pos,
                "remaining_seconds": balance,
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


@router.post("/api/v1/sessions/{session_id}/first-utterance")
def mark_first_utterance(
    session_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Billing timer starts ONLY on the parent's first spoken utterance (M4/M6)."""
    s = store.sessions.get(session_id)
    if not s or s["user_id"] != actor.user_id:
        raise HTTPException(status_code=404, detail={"code": "SESSION_NOT_FOUND"})
    if s["first_utterance_at"] is None:
        s["first_utterance_at"] = utc_now_iso()
    s["status"] = SessionStatus.ACTIVE.value
    s["timer_running"] = s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value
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
    s = store.sessions.get(session_id)
    if not s or s["user_id"] != actor.user_id:
        raise HTTPException(status_code=404, detail={"code": "SESSION_NOT_FOUND"})
    s["status"] = SessionStatus.PAUSED.value
    s["timer_running"] = False
    return {"session_id": session_id, "status": s["status"], "timer_running": False}


@router.post("/api/v1/sessions/{session_id}/resume")
def resume_timer(
    session_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    s = store.sessions.get(session_id)
    if not s or s["user_id"] != actor.user_id:
        raise HTTPException(status_code=404, detail={"code": "SESSION_NOT_FOUND"})
    s["status"] = SessionStatus.ACTIVE.value
    s["timer_running"] = s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value
    return {"session_id": session_id, "status": s["status"], "timer_running": s["timer_running"]}


@router.post("/api/v1/sessions/{session_id}/tick")
def tick_session_usage(
    session_id: str,
    elapsed_seconds: int,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Evaluate 2-minute spoken reminder and zero-balance audio fallback."""
    s = store.sessions.get(session_id)
    if not s or s["user_id"] != actor.user_id:
        raise HTTPException(status_code=404, detail={"code": "SESSION_NOT_FOUND"})
    balance = store.get_balance_seconds(actor.user_id)
    projected_remaining = max(0, balance - elapsed_seconds)
    reminder = None
    if (
        s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value
        and 0 < projected_remaining <= TWO_MINUTE_WARNING_SECONDS
        and not s["warning_2min_sent"]
    ):
        s["warning_2min_sent"] = True
        reminder = TWO_MINUTE_REMINDER_COPY
    degrade_to_audio = (
        s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value and projected_remaining == 0
    )
    if degrade_to_audio:
        s["status"] = SessionStatus.DEGRADED_AUDIO.value
        s["timer_running"] = False
    return {
        "session_id": session_id,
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
    """End session and write an idempotent append-only ledger deduction (M6)."""
    s = store.sessions.get(session_id)
    if not s or s["user_id"] != actor.user_id:
        raise HTTPException(status_code=404, detail={"code": "SESSION_NOT_FOUND"})
    s["status"] = SessionStatus.ENDED.value
    s["timer_running"] = False
    s["ended_at"] = utc_now_iso()
    deduct = req.billable_seconds if s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value else 0
    s["billable_seconds"] = deduct
    ledger_row = None
    if deduct > 0:
        ledger_row = store.append_ledger(
            user_id=actor.user_id,
            school_id=actor.school_id,
            delta_seconds=-deduct,
            event_type="session_deduct",
            ref_id=session_id,
            idempotency_key=f"session_deduct:{session_id}",
        )
    return {
        "session_id": session_id,
        "status": s["status"],
        "deducted_seconds": deduct,
        "remaining_seconds": store.get_balance_seconds(actor.user_id),
        "ledger_entry_id": ledger_row["id"] if ledger_row else None,
    }


@router.get("/api/v1/ledger/me")
def get_my_ledger(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    entries = [e for e in store.minute_ledger if e["user_id"] == actor.user_id]
    return {
        "remaining_seconds": store.get_balance_seconds(actor.user_id),
        "entries": entries,
    }
