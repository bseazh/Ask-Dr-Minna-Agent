"""Domain 4: Sessions, Queue & Append-Only Minute Ledger (M4/M5/M6/M9).

Explicitly models the 3-stage ladder:
  L1_TEXT (pure text Q&A) -> L2_WEB_VOICE (web voice chat) -> L3_DIGITAL_HUMAN (Baidu 2D avatar).

Wave 2 (Spec 05 Step 2): every handler persists through
``minna.domains.sessions_ledger.persistence`` (``chat_sessions`` /
``chat_messages`` / ``minute_ledger``); Phase 4 removed the in-process backend,
so PostgreSQL is the only store.
"""
from __future__ import annotations

import logging
import os
import secrets
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from minna.domains.memory_commit import service as memory_commit_service
from minna.domains.safety_admin import persistence as safety_persistence
from minna.domains.session_center import service as center
from minna.domains.sessions_ledger import persistence as pg
from minna.shared.contracts import (
    AUDIO_CONTINUE_COPY,
    TWO_MINUTE_REMINDER_COPY,
    TWO_MINUTE_WARNING_SECONDS,
    ActorContext,
    InteractionStage,
    SessionStatus,
)
from minna.shared.deps import get_store, require_consented_parent
from minna.shared.ledger import resolve_balance_seconds
from minna.shared.store import StateStore, new_id

logger = logging.getLogger("minna.sessions_ledger")
MAX_LOG_CHARS = 160


def _hash(value: str) -> str:
    """``sha256[:16]`` — the only form a session/user id may take in logs
    (same fingerprint every other module logs with, e.g. memory_commit)."""
    import hashlib

    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:16]


def _invalid_session_state(current_status: str) -> HTTPException:
    """F12 (D-F12-5 / N13 / D-F12-4): the 409 every state guard raises.

    ``current`` lets the caller see why without a second read; every guard
    raises BEFORE its ``update_session`` call, so a refused request writes no
    column at all.
    """
    return HTTPException(
        status_code=409,
        detail={"code": "INVALID_SESSION_STATE", "current": current_status},
    )


def _refuse_not_in_state(session: dict[str, Any], allowed: str) -> None:
    """Guard shape for one-way transitions (pause: ACTIVE only; resume: PAUSED only)."""
    if session["status"] != allowed:
        raise _invalid_session_state(session["status"])


def _refuse_ended(session: dict[str, Any]) -> None:
    """Guard shape for terminal-state protection (first-utterance, tick)."""
    if session["status"] == SessionStatus.ENDED.value:
        raise _invalid_session_state(session["status"])


router = APIRouter(tags=["domain:sessions_ledger"])

# Wave 2 copy, domain-local on purpose: shared/contracts.py is read-only here.
# The L2 web-voice stage is free and never touches the face-to-face ledger.
L2_FREE_NOTICE_ZH = "网页语音聊天是免费的，不会扣减面对面分钟。"
L2_FREE_NOTICE_EN = "Web voice chat is free: it never uses your face-to-face minutes."
MAX_CONCURRENT_AVATAR_ENV = "MINNA_MAX_CONCURRENT_AVATAR"
DEFAULT_MAX_CONCURRENT_AVATAR = 2


class SessionAdmitRequest(BaseModel):
    mode: InteractionStage = InteractionStage.L3_DIGITAL_HUMAN
    language: str = "zh-CN"


class TextTurnRequest(BaseModel):
    message: str


class SessionMessageRequest(BaseModel):
    """One persisted conversation turn of an L2 web-voice session (Spec 05 Step 2)."""

    role: Literal["parent", "doctor"] = "parent"
    content: str


class SessionFinishRequest(BaseModel):
    billable_seconds: int = 0
    end_reason: str = "user_hangup"


class SessionAdmitResponse(BaseModel):
    """Branch union: queued rows omit ``session_id``, degraded rows carry only the
    4 fallback keys, L2 admits add the free-notice copy. ``exclude_unset`` keeps
    each branch's exact key set."""

    session_id: str | None = None
    mode: str | None = None
    status: str
    queue_position: int | None = None
    remaining_seconds: int
    timer_started: bool | None = None
    suggested_action: str | None = None
    copy_zh: str | None = None
    free_notice_zh: str | None = None
    free_notice_en: str | None = None


class QueueStatusResponse(BaseModel):
    status: str
    session_id: str | None = None
    queue_position: int | None = None


class QueueCancelResponse(BaseModel):
    cancelled: bool
    session_id: str | None = None


class FirstUtteranceResponse(BaseModel):
    session_id: str
    status: str
    timer_running: bool
    first_utterance_at: str | None = None


class TimerStateResponse(BaseModel):
    session_id: str
    status: str
    timer_running: bool


class UsageTickResponse(BaseModel):
    session_id: str
    projected_remaining_seconds: int
    two_minute_reminder: str | None = None
    degrade_to_audio: bool
    audio_continue_copy: str | None = None
    status: str


class FinishSessionResponse(BaseModel):
    session_id: str
    status: str
    deducted_seconds: int
    remaining_seconds: int
    ledger_entry_id: str | None = None


class AppendMessageResponse(BaseModel):
    message_id: str
    session_id: str
    role: str
    content: str
    created_at: str
    persisted: bool


class LedgerEntry(BaseModel):
    id: str
    user_id: str
    school_id: str
    delta_seconds: int
    balance_after_seconds: int
    event_type: str
    ref_id: str
    idempotency_key: str
    created_at: str


class LedgerMeResponse(BaseModel):
    remaining_seconds: int
    entries: list[LedgerEntry]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _max_concurrent_avatar() -> int:
    """Injectable M9 concurrency cap: env override wins, else the built-in default."""
    raw = os.environ.get(MAX_CONCURRENT_AVATAR_ENV, "").strip()
    if raw.isdigit():
        return int(raw)
    return DEFAULT_MAX_CONCURRENT_AVATAR


def _maybe_promote_next_queued_pg() -> str | None:
    """Advance the FIFO queue head after an L3 hangup frees a slot (PR #20 increment).

    G-19 (P6): promotion re-runs the pilot admission gate — a paused or
    expired school's queued parent stays queued instead of sneaking into a
    live session through this back door (they never re-hit ``admit_session``).
    """
    if pg.count_active_avatar_sessions() >= _max_concurrent_avatar():
        return None
    head = pg.oldest_queued_avatar_session_id()
    if head is None:
        return None
    owner = center.fetch_session_owner(head)
    if owner is not None:
        gate = safety_persistence.pilot_admission_error(str(owner["school_id"]))
        if gate is not None:
            return None
    return head if pg.promote_queued_to_ready(head) else None


def _load_owned_session(
    session_id: str,
    actor: ActorContext,
    store: StateStore,
) -> dict[str, Any]:
    """Load a session the caller owns; 404 for missing *and* foreign sessions."""
    session = pg.fetch_session(session_id)
    if not session or session["user_id"] != actor.user_id:
        raise HTTPException(status_code=404, detail={"code": "SESSION_NOT_FOUND"})
    return session


def _ensure_period_topup(user_id: str) -> None:
    """C-1 lazy backstop: apply the registration-period top-up if a boundary passed.

    Best effort by contract: the worker beat re-runs the same idempotent grant
    (``grant:{uid}:period:{n}``) on its next 30s tick, so a failure here costs
    at most a one-beat display delay — it never turns a parent call into a 500.
    """
    try:
        pg.ensure_registration_period_grant(user_id)
    except Exception as exc:  # noqa: BLE001 - the beat is the safety net
        logger.warning(
            "period topup failed user_hash=%s reason=%s",
            _hash(user_id), str(exc)[:MAX_LOG_CHARS],
        )




@router.post(
    "/api/v1/sessions/admit",
    summary="进入 L1 文本/L2 语音/L3 数字人会话：带余额校验、M9 并发排队与降级",
    response_model=SessionAdmitResponse,
    response_model_exclude_unset=True,
)
def admit_session(
    req: SessionAdmitRequest,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Admit L1 text / L2 voice / L3 digital human session with real queue & balance check."""
    # P6 (Q-5): a paused or out-of-window school cannot start NEW
    # conversations; anything already in flight is untouched (this gate only
    # runs at admit time — message sending on live sessions never re-checks).
    pilot_block = safety_persistence.pilot_admission_error(actor.school_id)
    if pilot_block is not None:
        raise HTTPException(status_code=403, detail={"code": pilot_block})
    # C-1: a period boundary crossed since the last visit tops the balance up
    # before the admit reads it (idempotent; the worker beat is the safety net).
    _ensure_period_topup(actor.user_id)
    balance = resolve_balance_seconds(actor.user_id, store)
    if req.mode == InteractionStage.L3_DIGITAL_HUMAN:
        if balance <= 0:
            return {
                "status": SessionStatus.DEGRADED_AUDIO.value,
                "remaining_seconds": 0,
                "suggested_action": "continue_audio_chat",
                "copy_zh": AUDIO_CONTINUE_COPY,
            }
        # One transaction decides duplicate / queue / promotion / admission, so
        # concurrent admits can never oversubscribe the cap.
        sid = new_id("ses")
        outcome, decided_id, queue_position = pg.admit_avatar_session(
            user_id=actor.user_id,
            school_id=actor.school_id,
            session_id=sid,
            max_concurrent=_max_concurrent_avatar(),
            mode=InteractionStage.L3_DIGITAL_HUMAN.value,
        )
        if outcome == pg.ADMIT_DUPLICATE:
            raise HTTPException(status_code=409, detail={"code": "DUPLICATE_ACTIVE_SESSION"})
        if outcome == pg.ADMIT_QUEUED:
            return {
                "session_id": decided_id,
                "status": SessionStatus.QUEUED.value,
                "queue_position": queue_position,
                "remaining_seconds": balance,
            }
        if outcome in (pg.ADMIT_PROMOTED, pg.ADMIT_READY):
            return {
                "session_id": decided_id,
                "mode": InteractionStage.L3_DIGITAL_HUMAN.value,
                "status": SessionStatus.READY.value,
                "remaining_seconds": balance,
                "timer_started": False,
            }

    # FR-019 / D-04: free text/audio conversations come from the session
    # center — within the 2-hour window the parent's ongoing conversation is
    # reused (its id travels across channel switches), otherwise a fresh id
    # is minted here. Avatar admissions never take this path.
    conversation = center.open_conversation(
        user_id=actor.user_id,
        school_id=actor.school_id,
        mode=req.mode.value,
    )
    response = {
        "session_id": conversation["session_id"],
        "mode": req.mode.value,
        "status": conversation["status"],
        "remaining_seconds": balance,
        "timer_started": False,
    }
    if req.mode == InteractionStage.L2_WEB_VOICE:
        response["free_notice_zh"] = L2_FREE_NOTICE_ZH
        response["free_notice_en"] = L2_FREE_NOTICE_EN
    return response


@router.get(
    "/api/v1/sessions/queue/me",
    summary="排队页轮询：当前家长自己的排队/活跃会话状态与晋升后的 session_id",
    response_model=QueueStatusResponse,
)
def get_my_queue_status(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """PR #20 increment: the queue page's poll endpoint.

    ``admit`` alone cannot tell a promoted parent what happens next — the
    finish hook already flipped their row to ``ready``, so a re-admit would
    trip M9's ``DUPLICATE_ACTIVE_SESSION``. This returns the parent's own
    queue state (with the promoted session id) so the page can hand off
    without forking a second session.
    """
    queued_sid = pg.find_queued_session_id(actor.user_id)
    if queued_sid is not None:
        return {
            "status": SessionStatus.QUEUED.value,
            "session_id": queued_sid,
            "queue_position": pg.queue_position(queued_sid),
        }
    live = pg.find_active_avatar_session(actor.user_id)
    if live is not None:
        return {
            "status": live["status"],
            "session_id": live["session_id"],
            "queue_position": None,
        }
    return {"status": "none", "session_id": None, "queue_position": None}


@router.post(
    "/api/v1/sessions/queue/cancel",
    summary="家长显式退出 L3 排队：结束 queued 行/移除内存队列槽",
    response_model=QueueCancelResponse,
)
def cancel_my_queue_entry(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """M4 (PR #20 increment): leaving the L3 queue is explicit.

    Ends the parent's queued ``chat_sessions`` row; otherwise the abandoned
    entry inflates everyone else's queue position forever.
    """
    session_id = pg.cancel_queued_session(actor.user_id)
    return {"cancelled": session_id is not None, "session_id": session_id}


@router.post(
    "/api/v1/sessions/{session_id}/first-utterance",
    summary="家长首次发言时启动计费计时器（仅 L3 真正计时），会话转 active",
    response_model=FirstUtteranceResponse,
)
def mark_first_utterance(
    session_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Billing timer starts ONLY on the parent's first spoken utterance (M4/M6)."""
    s = _load_owned_session(session_id, actor, store)
    _refuse_ended(s)  # D-F12-4: an ended session is never resurrected to active
    updates: dict[str, Any] = {"status": SessionStatus.ACTIVE.value}
    if s["first_utterance_at"] is None:
        now = _utcnow()
        updates["first_utterance_at"] = now
        updates["started_at"] = now
    pg.update_session(session_id, **updates)
    s = pg.fetch_session(session_id) or s
    timer_running = s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value and (
        s["status"] == SessionStatus.ACTIVE.value
    )
    return {
        "session_id": session_id,
        "status": s["status"],
        "timer_running": timer_running,
        "first_utterance_at": s["first_utterance_at"],
    }


@router.post(
    "/api/v1/sessions/{session_id}/pause",
    summary="工具箱演示/下载 PDF 期间暂停计费计时器",
    response_model=TimerStateResponse,
)
def pause_timer(
    session_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Pause billing timer while parent watches a tool demo or downloads a PDF (M6)."""
    s = _load_owned_session(session_id, actor, store)
    _refuse_not_in_state(s, SessionStatus.ACTIVE.value)  # D-F12-5/N13: pause only from ACTIVE
    pg.update_session(session_id, status=SessionStatus.PAUSED.value)
    s = pg.fetch_session(session_id) or s
    return {"session_id": session_id, "status": s["status"], "timer_running": False}


@router.post(
    "/api/v1/sessions/{session_id}/resume",
    summary="从工具箱返回后恢复计费计时器",
    response_model=TimerStateResponse,
)
def resume_timer(
    session_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    s = _load_owned_session(session_id, actor, store)
    _refuse_not_in_state(s, SessionStatus.PAUSED.value)  # D-F12-5: resume only from PAUSED
    pg.update_session(session_id, status=SessionStatus.ACTIVE.value)
    s = pg.fetch_session(session_id) or s
    return {"session_id": session_id, "status": s["status"], "timer_running": s["timer_running"]}


def _evaluate_usage_tick(
    session: dict[str, Any], user_id: str, elapsed_seconds: int, store: StateStore
) -> dict[str, Any]:
    """Single source of the 2-minute reminder / zero-balance degrade decision.

    The parent-facing tick (browser, until Phase 6 removes duration reporting)
    and the Phase 6 internal tick (voice-agent, FR-027) both land here, so the
    reminder copy and the ``warning_2min_sent`` latch can never diverge
    between the two reporters.
    """
    _refuse_ended(session)  # D-F12-4 (tick half): no reminder/degrade write on an ENDED session
    # C-1: top the parent up first, so a boundary crossed since the last visit
    # never fakes a two-minute warning or a zero-balance degrade. (Kept behind
    # the ended guard: a refused tick still writes nothing at all.)
    _ensure_period_topup(user_id)
    balance = resolve_balance_seconds(user_id, store)
    projected_remaining = max(0, balance - max(0, elapsed_seconds))
    reminder = None
    if (
        session["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value
        and 0 < projected_remaining <= TWO_MINUTE_WARNING_SECONDS
        and not session["warning_2min_sent"]
    ):
        reminder = TWO_MINUTE_REMINDER_COPY
    degrade_to_audio = (
        session["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value and projected_remaining == 0
    )
    status_value = session["status"]
    if reminder or degrade_to_audio:
        updates: dict[str, Any] = {}
        if reminder:
            updates["warning_2min_sent"] = True
        if degrade_to_audio:
            updates["status"] = SessionStatus.DEGRADED_AUDIO.value
            updates["free_audio_offered"] = True
        if updates:
            pg.update_session(session["id"], **updates)
        status_value = updates.get("status", session["status"])
    return {
        "session_id": session["id"],
        "projected_remaining_seconds": projected_remaining,
        "two_minute_reminder": reminder,
        "degrade_to_audio": degrade_to_audio,
        "audio_continue_copy": AUDIO_CONTINUE_COPY if degrade_to_audio else None,
        "status": status_value,
    }


def _enqueue_memory_commit_best_effort(
    session_id: str, user_id: str | None, school_id: str | None
) -> None:
    """Queue a long-term-memory commit for a conversation being ended.

    Phase 2 (Spec D-6): best effort by contract — any failure is logged with a
    reason code and swallowed, because the ended-session backfill sweep
    re-queues a missed commit on the next worker tick anyway.
    """
    try:
        memory_commit_service.enqueue_commit(
            session_id, reason_code=memory_commit_service.REASON_EXPLICIT_FINISH,
            user_id=user_id, school_id=school_id,
        )
    except Exception as exc:  # noqa: BLE001 - commit trigger must not break billing
        logger.warning(
            "memory_commit enqueue failed session_hash=%s reason=%s",
            _hash(session_id), str(exc)[:MAX_LOG_CHARS],
        )


@router.post(
    "/api/v1/sessions/{session_id}/tick",
    summary="上报已用秒数：评估 2 分钟语音提醒与零余额降级到免费语音",
    response_model=UsageTickResponse,
)
def tick_session_usage(
    session_id: str,
    elapsed_seconds: int,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Evaluate 2-minute spoken reminder and zero-balance audio fallback."""
    s = _load_owned_session(session_id, actor, store)
    return _evaluate_usage_tick(s, actor.user_id, elapsed_seconds, store)


def _finish_echo_stored(
    s: dict[str, Any], user_id: str, store: StateStore
) -> dict[str, Any]:
    """D-F12-3: the already-ENDED answer — the database's facts, not the caller's.

    A repeated finish is a pure read for ``chat_sessions``: no column is
    rewritten (``ended_at`` / ``billable_seconds`` / ``end_reason`` stay as the
    first finish left them) and the response carries the stored
    ``billable_seconds``. The ledger entry is the single idempotent row keyed
    ``session_deduct:<id>``: once it exists ``append_session_deduct`` returns it
    untouched; in the narrow window where the first finish has ended the
    session but not yet committed its row, it deterministically lands that same
    row (same key, stored delta) so a concurrent retry never answers ``None``
    (``test_concurrent_finish_deducts_exactly_once`` pins this). Stored
    billable 0 (free stages / N10 negatives) never writes a row.
    """
    if s["billable_seconds"] > 0:
        ledger_row = pg.append_session_deduct(
            user_id=user_id,
            school_id=s["school_id"],
            session_id=s["id"],
            deduct_seconds=s["billable_seconds"],
        )
    else:
        ledger_row = pg.fetch_ledger_entry(f"session_deduct:{s['id']}")
    return {
        "session_id": s["id"],
        "status": SessionStatus.ENDED.value,
        "deducted_seconds": s["billable_seconds"],
        "remaining_seconds": resolve_balance_seconds(user_id, store),
        "ledger_entry_id": ledger_row["id"] if ledger_row else None,
    }


@router.post(
    "/api/v1/sessions/{session_id}/finish",
    summary="结束会话并写幂等 append-only 扣费账（L1/L2 免费，扣 0 不写账）",
    response_model=FinishSessionResponse,
)
def finish_session(
    session_id: str,
    req: SessionFinishRequest,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """End session and write an idempotent append-only ledger deduction (M6).

    L1_TEXT / L2_WEB_VOICE are free: they deduct 0 and never write a ledger row.
    """
    s = _load_owned_session(session_id, actor, store)
    # C-1: a period boundary crossed during the session tops up before the
    # deduction (and before the already-ended echo reads the balance).
    _ensure_period_topup(actor.user_id)
    if s["status"] == SessionStatus.ENDED.value:  # D-F12-3: echo stored state, write nothing
        return _finish_echo_stored(s, actor.user_id, store)
    deduct = req.billable_seconds if s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value else 0
    ledger_row: dict[str, Any] | None = None
    # Phase 2 (Spec D-6, trigger 1): an explicit finish is a commit trigger.
    # Best effort — an enqueue failure never blocks the billing path (the
    # ended-session backfill sweep catches a missed commit on the next tick).
    _enqueue_memory_commit_best_effort(session_id, actor.user_id, actor.school_id)
    pg.update_session(
        session_id,
        status=SessionStatus.ENDED.value,
        ended_at=_utcnow(),
        billable_seconds=deduct,
        # FR-019: WHY the conversation ended decides whether the next admit
        # continues it (ended conversations never continue).
        end_reason=req.end_reason,
    )
    if deduct > 0:
        ledger_row = pg.append_session_deduct(
            user_id=actor.user_id,
            school_id=actor.school_id,
            session_id=session_id,
            deduct_seconds=deduct,
        )
    # The freed avatar slot serves the FIFO queue head (PR #20 increment).
    if s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value:
        _maybe_promote_next_queued_pg()
    return {
        "session_id": session_id,
        "status": SessionStatus.ENDED.value,
        "deducted_seconds": deduct,
        "remaining_seconds": resolve_balance_seconds(actor.user_id, store),
        "ledger_entry_id": ledger_row["id"] if ledger_row else None,
    }


@router.post(
    "/api/v1/sessions/{session_id}/messages",
    summary="持久化 L2 网页语音的一轮对话（家长问/医生答）",
    response_model=AppendMessageResponse,
)
def append_session_message(
    session_id: str,
    req: SessionMessageRequest,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Persist one L2 web-voice turn (parent question / doctor answer).

    Wave 2 seam for the web-voice page: both sides land in ``chat_messages`` so
    the Spec 02 consent-withdrawal cascade can purge the transcript and Wave 3
    can replay the session history.
    """
    content = req.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail={"code": "EMPTY_MESSAGE"})
    _load_owned_session(session_id, actor, store)
    persisted = pg.insert_message(
        session_id=session_id,
        school_id=actor.school_id,
        user_id=actor.user_id,
        role=req.role,
        content=content,
    )
    # FR-019/D-06: a persisted turn keeps the conversation alive.
    center.touch_conversation(session_id)
    message_id = persisted["id"]
    created_at = persisted["created_at"]
    return {
        "message_id": message_id,
        "session_id": session_id,
        "role": req.role,
        "content": content,
        "created_at": created_at,
        "persisted": True,
    }


@router.get(
    "/api/v1/ledger/me",
    summary="查询本人分钟账本：余额与 append-only 流水（仅限本人）",
    response_model=LedgerMeResponse,
)
def get_my_ledger(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    entries = pg.fetch_ledger_entries(actor.user_id)
    return {
        "remaining_seconds": resolve_balance_seconds(actor.user_id, store),
        "entries": entries,
    }


# ---------------------------------------------------------------------------
# Wave 3 (Spec 05 Step 3): internal callbacks fired by the Go engine hooks.
#
# The cv-engine orchestrator mirrors its session lifecycle onto this ledger:
#   ① session admitted   -> POST /api/v1/internal/sessions/admit
#   ② parent first ASR   -> POST /api/v1/internal/sessions/{id}/first-utterance
#   ③ toolbox pause/resume -> .../pause | .../resume
#   ④ teardown           -> .../finish (real billable_seconds, idempotent)
#
# Auth is a shared secret in the ``X-Internal-Token`` header compared against
# ``MINNA_CORE_INTERNAL_TOKEN``. Unset/empty means the internal surface is
# disabled entirely: callers get 503 INTERNAL_AUTH_DISABLED instead of any
# business behaviour, so a misconfigured deployment can never bypass the
# parent JWT wall. ``session_id`` is the *engine-side* session id and becomes
# the ledger row id, which keeps exactly one deduction per L3 call.
#
# The state machine reuses the same service functions as the parent endpoints
# (memory: ``store``; postgres: ``persistence``), so finish keeps the identical
# idempotent semantics: repeated callbacks return the original ledger row and
# never write a second ``session_deduct`` entry.
# ---------------------------------------------------------------------------

INTERNAL_TOKEN_ENV = "MINNA_CORE_INTERNAL_TOKEN"


class InternalAdmitRequest(BaseModel):
    session_id: str
    user_id: str
    school_id: str = "sz_pilot"
    mode: InteractionStage = InteractionStage.L3_DIGITAL_HUMAN
    language: str = "zh-CN"


class InternalSessionRequest(BaseModel):
    session_id: str
    user_id: str


class InternalFinishRequest(InternalSessionRequest):
    billable_seconds: int = 0
    end_reason: str = "engine_teardown"


class InternalTickRequest(InternalSessionRequest):
    """Phase 6 (FR-027): the voice-agent reports elapsed on its own clock —
    the browser stops reporting duration entirely."""
    elapsed_seconds: int = 0


def require_internal_token(
    x_internal_token: str | None = Header(default=None, alias="X-Internal-Token"),
) -> None:
    """Shared-secret gate for the engine callback surface (Spec 05 Step 3)."""
    expected = os.environ.get(INTERNAL_TOKEN_ENV, "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail={"code": "INTERNAL_AUTH_DISABLED"})
    supplied = x_internal_token or ""
    if not secrets.compare_digest(expected, supplied):
        raise HTTPException(status_code=401, detail={"code": "INTERNAL_AUTH_INVALID"})


def _load_internal_session(
    session_id: str,
    user_id: str,
    store: StateStore,
) -> dict[str, Any]:
    """Load an engine-created session owned by ``user_id``; 404 otherwise."""
    session = pg.fetch_session(session_id)
    if not session or session["user_id"] != user_id:
        raise HTTPException(status_code=404, detail={"code": "INTERNAL_SESSION_NOT_FOUND"})
    return session


def _internal_session_payload(
    session: dict[str, Any],
    user_id: str,
    store: StateStore,
) -> dict[str, Any]:
    """Admit response shaped like the parent endpoint (ready/timer not started)."""
    return {
        "session_id": session["id"],
        "mode": session["mode"],
        "status": session["status"],
        "remaining_seconds": resolve_balance_seconds(user_id, store),
        "timer_started": False,
    }




@router.post(
    "/api/v1/internal/sessions/admit",
    summary="引擎侧 admit：同队列/余额门禁，用引擎 session id 作行 id，幂等",
    response_model=SessionAdmitResponse,
    response_model_exclude_unset=True,
)
def internal_admit_session(
    req: InternalAdmitRequest,
    _token: None = Depends(require_internal_token),
    store: StateStore = Depends(get_store),
):
    """Engine-side admit: same queue/balance gates, engine id as the row id."""
    # N1: the engine hook is a second door into the same rooms, so it runs
    # the SAME pilot admission gate as the parent admit (P6/Q-5), with the
    # SAME refusal shape (403 + {"code": ...}) — a paused or out-of-window
    # school cannot start NEW conversations through either door, and the
    # engine can explain the refusal exactly the way the parent app does.
    pilot_block = safety_persistence.pilot_admission_error(req.school_id)
    if pilot_block is not None:
        raise HTTPException(status_code=403, detail={"code": pilot_block})
    existing = pg.fetch_session(req.session_id)
    if existing:
        # Idempotent re-admit of the same engine session (hook retries, restarts).
        if existing["status"] == SessionStatus.QUEUED.value:
            position = pg.queue_position(req.session_id)
            return {
                "session_id": req.session_id,
                "status": SessionStatus.QUEUED.value,
                "queue_position": position,
                "remaining_seconds": resolve_balance_seconds(req.user_id, store),
            }
        return _internal_session_payload(existing, req.user_id, store)

    balance = resolve_balance_seconds(req.user_id, store)
    if req.mode == InteractionStage.L3_DIGITAL_HUMAN:
        if balance <= 0:
            return {
                "status": SessionStatus.DEGRADED_AUDIO.value,
                "remaining_seconds": 0,
                "suggested_action": "continue_audio_chat",
                "copy_zh": AUDIO_CONTINUE_COPY,
            }
        # Same atomic decision as the parent-facing admit, but the engine's own
        # session id is always the row id (no queue reuse, no promotion).
        outcome, decided_id, queue_position = pg.admit_avatar_session(
            user_id=req.user_id,
            school_id=req.school_id,
            session_id=req.session_id,
            max_concurrent=_max_concurrent_avatar(),
            mode=InteractionStage.L3_DIGITAL_HUMAN.value,
            reuse_queued=False,
            promote_own=False,
        )
        if outcome == pg.ADMIT_DUPLICATE:
            raise HTTPException(status_code=409, detail={"code": "DUPLICATE_ACTIVE_SESSION"})
        if outcome == pg.ADMIT_QUEUED:
            return {
                "session_id": decided_id or req.session_id,
                "status": SessionStatus.QUEUED.value,
                "queue_position": queue_position,
                "remaining_seconds": balance,
            }
        # ADMIT_READY already inserted the row inside the locked transaction.
        session = pg.fetch_session(req.session_id) or {
            "id": req.session_id,
            "mode": req.mode.value,
            "status": SessionStatus.READY.value,
        }
        return _internal_session_payload(session, req.user_id, store)

    pg.insert_session(
        session_id=req.session_id,
        school_id=req.school_id,
        user_id=req.user_id,
        mode=req.mode.value,
        status=SessionStatus.READY.value,
    )
    session = pg.fetch_session(req.session_id) or {
        "id": req.session_id,
        "mode": req.mode.value,
        "status": SessionStatus.READY.value,
    }
    return _internal_session_payload(session, req.user_id, store)


@router.post(
    "/api/v1/internal/sessions/{session_id}/first-utterance",
    summary="引擎 hook ②：家长首个有效 ASR 结果启动计费计时器",
    response_model=FirstUtteranceResponse,
)
def internal_first_utterance(
    session_id: str,
    req: InternalSessionRequest,
    _token: None = Depends(require_internal_token),
    store: StateStore = Depends(get_store),
):
    """Engine hook ②: the parent's first valid ASR result starts the timer."""
    s = _load_internal_session(session_id, req.user_id, store)
    _refuse_ended(s)  # D-F12-4: an ended session is never resurrected to active
    updates: dict[str, Any] = {"status": SessionStatus.ACTIVE.value}
    if s["first_utterance_at"] is None:
        now = _utcnow()
        updates["first_utterance_at"] = now
        updates["started_at"] = now
    pg.update_session(session_id, **updates)
    s = pg.fetch_session(session_id) or s
    timer_running = s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value and (
        s["status"] == SessionStatus.ACTIVE.value
    )
    return {
        "session_id": session_id,
        "status": s["status"],
        "timer_running": timer_running,
        "first_utterance_at": s["first_utterance_at"],
    }


@router.post(
    "/api/v1/internal/sessions/{session_id}/pause",
    summary="引擎 hook ③ pause：工具箱演示/PDF 挂起计费计时器",
    response_model=TimerStateResponse,
)
def internal_pause_timer(
    session_id: str,
    req: InternalSessionRequest,
    _token: None = Depends(require_internal_token),
    store: StateStore = Depends(get_store),
):
    """Engine hook ③ (pause): toolbox demo/PDF suspends the billing timer."""
    s = _load_internal_session(session_id, req.user_id, store)
    _refuse_not_in_state(s, SessionStatus.ACTIVE.value)  # D-F12-5/N13: pause only from ACTIVE
    pg.update_session(session_id, status=SessionStatus.PAUSED.value)
    s = pg.fetch_session(session_id) or s
    return {"session_id": session_id, "status": s["status"], "timer_running": False}


@router.post(
    "/api/v1/internal/sessions/{session_id}/resume",
    summary="引擎 hook ③ resume：离开工具箱，计时器恢复",
    response_model=TimerStateResponse,
)
def internal_resume_timer(
    session_id: str,
    req: InternalSessionRequest,
    _token: None = Depends(require_internal_token),
    store: StateStore = Depends(get_store),
):
    """Engine hook ③ (resume): back from the toolbox, timer runs again."""
    s = _load_internal_session(session_id, req.user_id, store)
    _refuse_not_in_state(s, SessionStatus.PAUSED.value)  # D-F12-5: resume only from PAUSED
    pg.update_session(session_id, status=SessionStatus.ACTIVE.value)
    s = pg.fetch_session(session_id) or s
    return {"session_id": session_id, "status": s["status"], "timer_running": s["timer_running"]}


@router.post(
    "/api/v1/internal/sessions/{session_id}/finish",
    summary="引擎 hook ④ teardown：结算真实 billable_seconds，幂等只扣一次",
    response_model=FinishSessionResponse,
)
def internal_finish_session(
    session_id: str,
    req: InternalFinishRequest,
    _token: None = Depends(require_internal_token),
    store: StateStore = Depends(get_store),
):
    """Engine hook ④: teardown settles the real billable seconds, once.

    Same idempotent contract as the parent finish: the append-only ledger is
    keyed by ``session_deduct:<session_id>`` so retries, the 300s idle teardown
    and a manual hangup racing each other still deduct exactly once.
    """
    s = _load_internal_session(session_id, req.user_id, store)
    # C-1: same lazy top-up as the parent finish (boundary crossed during the
    # engine session lands before the deduction and the echo's balance read).
    _ensure_period_topup(req.user_id)
    if s["status"] == SessionStatus.ENDED.value:  # D-F12-3: echo stored state, write nothing
        return _finish_echo_stored(s, req.user_id, store)
    deduct = req.billable_seconds if s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value else 0
    ledger_row: dict[str, Any] | None = None
    # Phase 2 (Spec D-6, trigger 2): same best-effort commit trigger as the
    # parent-facing finish; failures are swallowed (never block the engine
    # hook, the backfill sweep is the safety net).
    _enqueue_memory_commit_best_effort(session_id, req.user_id, s["school_id"])
    pg.update_session(
        session_id,
        status=SessionStatus.ENDED.value,
        ended_at=_utcnow(),
        billable_seconds=deduct,
        end_reason=req.end_reason,
    )
    if deduct > 0:
        ledger_row = pg.append_session_deduct(
            user_id=req.user_id,
            school_id=s["school_id"],
            session_id=session_id,
            deduct_seconds=deduct,
        )
    # Engine-hook teardown frees the slot too — same FIFO promotion.
    if s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value:
        _maybe_promote_next_queued_pg()
    return {
        "session_id": session_id,
        "status": SessionStatus.ENDED.value,
        "deducted_seconds": deduct,
        "remaining_seconds": resolve_balance_seconds(req.user_id, store),
        "ledger_entry_id": ledger_row["id"] if ledger_row else None,
    }


@router.post(
    "/api/v1/internal/sessions/{session_id}/tick",
    summary="语音接待程序 hook ②.5：上报已用秒数，评估 2 分钟提醒与零余额降级",
    response_model=UsageTickResponse,
)
def internal_tick_session_usage(
    session_id: str,
    req: InternalTickRequest,
    _token: None = Depends(require_internal_token),
    store: StateStore = Depends(get_store),
):
    """Voice-agent usage tick (Phase 6 / FR-027 + FR-028).

    The browser no longer reports duration: the voice-agent reports elapsed
    seconds on its own billing clock and the SAME decision block as the
    parent-facing tick answers with the two-minute reminder verdict and the
    zero-balance degrade flag. Reminder copy and the ``warning_2min_sent``
    latch stay single-sourced in minna-core (D-20: fixed copy never drifts).
    """
    s = _load_internal_session(session_id, req.user_id, store)
    return _evaluate_usage_tick(s, req.user_id, req.elapsed_seconds, store)
