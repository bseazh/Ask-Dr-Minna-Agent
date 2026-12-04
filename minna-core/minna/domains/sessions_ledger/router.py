"""Domain 4: Sessions, Queue & Append-Only Minute Ledger (M4/M5/M6/M9).

Explicitly models the 3-stage ladder:
  L1_TEXT (pure text Q&A) -> L2_WEB_VOICE (web voice chat) -> L3_DIGITAL_HUMAN (Baidu 2D avatar).

Wave 2 (Spec 05 Step 2): every handler now branches exactly once on
``minna.db.session.is_pg_enabled()`` and persists through
``minna.domains.sessions_ledger.persistence`` (``chat_sessions`` /
``chat_messages`` / ``minute_ledger``) while the memory-mode ``StateStore``
behaviour stays byte-for-byte identical.
"""
from __future__ import annotations

import os
import secrets
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from minna.db.session import is_pg_enabled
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
from minna.shared.store import StateStore, default_store, new_id, utc_now_iso

router = APIRouter(tags=["domain:sessions_ledger"])

# Wave 2 copy, domain-local on purpose: shared/contracts.py is read-only here.
# The L2 web-voice stage is free and never touches the face-to-face ledger.
L2_FREE_NOTICE_ZH = "网页语音聊天是免费的，不会扣减面对面分钟。"
L2_FREE_NOTICE_EN = "Web voice chat is free: it never uses your face-to-face minutes."
MAX_CONCURRENT_AVATAR_ENV = "MINNA_MAX_CONCURRENT_AVATAR"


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


class SessionReportTurn(BaseModel):
    """One transcript line the client accumulated in memory (Wave 13)."""

    role: Literal["parent", "doctor"] = "parent"
    text: str


class SessionReportRequest(BaseModel):
    language: str = "zh-CN"
    duration_seconds: int = 0
    transcript: list[SessionReportTurn] = []


class SessionReportResponse(BaseModel):
    report: str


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


def _max_concurrent_avatar(store: StateStore) -> int:
    """Injectable M9 concurrency cap: env override wins, else the store default."""
    raw = os.environ.get(MAX_CONCURRENT_AVATAR_ENV, "").strip()
    if raw.isdigit():
        return int(raw)
    return store.max_concurrent_avatar


def _promote_own_queued_pg(actor: ActorContext, balance: int) -> dict[str, Any] | None:
    """A free slot first serves this parent's own queued row (PR #20 increment).

    Re-polling the queue via ``admit`` must *drain* it — promoting the existing
    ``chat_sessions`` row keeps the same session id — instead of forking a fresh
    READY session and leaving the old row orphaned in ``queued`` forever.
    """
    queued_sid = pg.find_queued_session_id(actor.user_id)
    if queued_sid is None or not pg.promote_queued_to_ready(queued_sid):
        return None
    return {
        "session_id": queued_sid,
        "mode": InteractionStage.L3_DIGITAL_HUMAN.value,
        "status": SessionStatus.READY.value,
        "remaining_seconds": balance,
        "timer_started": False,
    }


def _maybe_promote_next_queued_pg() -> str | None:
    """Advance the FIFO queue head after an L3 hangup frees a slot (PR #20 increment)."""
    if pg.count_active_avatar_sessions() >= _max_concurrent_avatar(default_store):
        return None
    head = pg.oldest_queued_avatar_session_id()
    if head is None:
        return None
    return head if pg.promote_queued_to_ready(head) else None


def _load_owned_session(
    session_id: str,
    actor: ActorContext,
    store: StateStore,
) -> dict[str, Any]:
    """Load a session the caller owns; 404 for missing *and* foreign sessions."""
    if is_pg_enabled():
        session = pg.fetch_session(session_id)
    else:
        session = store.sessions.get(session_id)
    if not session or session["user_id"] != actor.user_id:
        raise HTTPException(status_code=404, detail={"code": "SESSION_NOT_FOUND"})
    return session


def _admit_queued_pg(actor: ActorContext, balance: int) -> dict[str, Any]:
    """Insert a queued ``chat_sessions`` row so the M9 slot survives restarts."""
    session_id = pg.find_queued_session_id(actor.user_id)
    if session_id is None:
        session_id = new_id("ses")
        pg.insert_session(
            session_id=session_id,
            school_id=actor.school_id,
            user_id=actor.user_id,
            mode=InteractionStage.L3_DIGITAL_HUMAN.value,
            status=SessionStatus.QUEUED.value,
        )
        position = pg.queue_position(session_id)
        if position is not None:
            pg.update_session(session_id, queued_position=position)
    return {
        "session_id": session_id,
        "status": SessionStatus.QUEUED.value,
        "queue_position": pg.queue_position(session_id),
        "remaining_seconds": balance,
    }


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
    use_pg = is_pg_enabled()
    balance = resolve_balance_seconds(actor.user_id, store)
    memory_gate: dict[str, Any] | None = None
    if req.mode == InteractionStage.L3_DIGITAL_HUMAN:
        if balance <= 0:
            return {
                "status": SessionStatus.DEGRADED_AUDIO.value,
                "remaining_seconds": 0,
                "suggested_action": "continue_audio_chat",
                "copy_zh": AUDIO_CONTINUE_COPY,
            }
        if use_pg:
            # Real queueing counts chat_sessions rows, not in-process state.
            if pg.user_has_active_avatar_session(actor.user_id):
                raise HTTPException(status_code=409, detail={"code": "DUPLICATE_ACTIVE_SESSION"})
            active_count = pg.count_active_avatar_sessions()
            if active_count >= _max_concurrent_avatar(store):
                return _admit_queued_pg(actor, balance)
            # Slot is free: PG drains the parent's own queued row (same id).
            promoted = _promote_own_queued_pg(actor, balance)
            if promoted is not None:
                return promoted
        else:
            # Memory backend: duplicate check, cap comparison, queue append and
            # the READY insert are one atomic decision (M9, concurrency-safe).
            memory_gate = store.admit_or_queue_avatar_session(
                user_id=actor.user_id,
                school_id=actor.school_id,
                mode=req.mode.value,
                language=req.language,
                cap=_max_concurrent_avatar(store),
            )
            if memory_gate["decision"] == "duplicate":
                raise HTTPException(status_code=409, detail={"code": "DUPLICATE_ACTIVE_SESSION"})
            if memory_gate["decision"] == "queued":
                return {
                    "status": SessionStatus.QUEUED.value,
                    "queue_position": memory_gate["queue_position"],
                    "remaining_seconds": balance,
                }

    if use_pg:
        sid = new_id("ses")
        pg.insert_session(
            session_id=sid,
            school_id=actor.school_id,
            user_id=actor.user_id,
            mode=req.mode.value,
            status=SessionStatus.READY.value,
        )
    else:
        # The atomic gate already inserted the READY session row.
        sid = memory_gate["session_id"] if memory_gate is not None else new_id("ses")
        if memory_gate is None:
            store.sessions[sid] = {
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
    response = {
        "session_id": sid,
        "mode": req.mode.value,
        "status": SessionStatus.READY.value,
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
    if is_pg_enabled():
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

    if actor.user_id in store.session_queue:
        return {
            "status": SessionStatus.QUEUED.value,
            "session_id": None,
            "queue_position": store.session_queue.index(actor.user_id) + 1,
        }
    live = next(
        (s for s in store.active_avatar_sessions() if s["user_id"] == actor.user_id),
        None,
    )
    if live is not None:
        return {"status": live["status"], "session_id": live["id"], "queue_position": None}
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

    Ends the parent's queued ``chat_sessions`` row (PG) or drops the
    ``session_queue`` slot (memory); otherwise the abandoned entry inflates
    everyone else's queue position forever.
    """
    if is_pg_enabled():
        session_id = pg.cancel_queued_session(actor.user_id)
        cancelled = session_id is not None
    else:
        session_id = None
        cancelled = actor.user_id in store.session_queue
        if cancelled:
            store.session_queue.remove(actor.user_id)
    return {"cancelled": cancelled, "session_id": session_id}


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
    if is_pg_enabled():
        updates: dict[str, Any] = {"status": SessionStatus.ACTIVE.value}
        if s["first_utterance_at"] is None:
            now = _utcnow()
            updates["first_utterance_at"] = now
            updates["started_at"] = now
        pg.update_session(session_id, **updates)
        s = pg.fetch_session(session_id) or s
    else:
        if s["first_utterance_at"] is None:
            s["first_utterance_at"] = utc_now_iso()
        s["status"] = SessionStatus.ACTIVE.value
        s["timer_running"] = s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value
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
    "/api/v1/sessions/{session_id}/report",
    summary="挂断后依据内存通话记录生成周博士三段式小结（零服务端落库）",
    response_model=SessionReportResponse,
)
async def generate_session_report(
    session_id: str,
    req: SessionReportRequest,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Wave 13: 前端把内存 transcript 直发过来, 必经 Brain 出小结。

    记录不落库 (前端刷新即丢是设计使然); 少于 2 轮直接 400, Brain 不可用转 503。
    """
    from minna.domains.voice.service import VoiceServiceError, summarize_session_report

    _load_owned_session(session_id, actor, store)
    lines = [
        ("家长: " if turn.role == "parent" else "周博士: ") + turn.text.strip()
        for turn in req.transcript
        if turn.text.strip()
    ]
    if len(lines) < 2:
        raise HTTPException(status_code=400, detail={"code": "REPORT_TRANSCRIPT_TOO_SHORT"})
    try:
        report = await summarize_session_report(
            lines,
            language=req.language,
            session_id=session_id,
            duration_seconds=req.duration_seconds,
        )
    except VoiceServiceError as exc:
        if str(exc) == "BRAIN_NOT_CONFIGURED":
            raise HTTPException(status_code=503, detail={"code": "BRAIN_NOT_CONFIGURED"}) from None
        raise HTTPException(status_code=503, detail={"code": "BRAIN_UNAVAILABLE"}) from None
    return SessionReportResponse(report=report)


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
    if is_pg_enabled():
        pg.update_session(session_id, status=SessionStatus.PAUSED.value)
        s = pg.fetch_session(session_id) or s
    else:
        s["status"] = SessionStatus.PAUSED.value
        s["timer_running"] = False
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
    if is_pg_enabled():
        pg.update_session(session_id, status=SessionStatus.ACTIVE.value)
        s = pg.fetch_session(session_id) or s
    else:
        s["status"] = SessionStatus.ACTIVE.value
        s["timer_running"] = s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value
    return {"session_id": session_id, "status": s["status"], "timer_running": s["timer_running"]}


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
    balance = resolve_balance_seconds(actor.user_id, store)
    projected_remaining = max(0, balance - elapsed_seconds)
    reminder = None
    if (
        s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value
        and 0 < projected_remaining <= TWO_MINUTE_WARNING_SECONDS
        and not s["warning_2min_sent"]
    ):
        reminder = TWO_MINUTE_REMINDER_COPY
    degrade_to_audio = (
        s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value and projected_remaining == 0
    )
    status_value = s["status"]
    if reminder or degrade_to_audio:
        if is_pg_enabled():
            updates: dict[str, Any] = {}
            if reminder:
                updates["warning_2min_sent"] = True
            if degrade_to_audio:
                updates["status"] = SessionStatus.DEGRADED_AUDIO.value
                updates["free_audio_offered"] = True
            if updates:
                pg.update_session(session_id, **updates)
            status_value = updates.get("status", s["status"])
        else:
            if reminder:
                s["warning_2min_sent"] = True
            if degrade_to_audio:
                status_value = SessionStatus.DEGRADED_AUDIO.value
                s["status"] = SessionStatus.DEGRADED_AUDIO.value
                s["timer_running"] = False
    return {
        "session_id": session_id,
        "projected_remaining_seconds": projected_remaining,
        "two_minute_reminder": reminder,
        "degrade_to_audio": degrade_to_audio,
        "audio_continue_copy": AUDIO_CONTINUE_COPY if degrade_to_audio else None,
        "status": status_value,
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
    deduct = req.billable_seconds if s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value else 0
    ledger_row: dict[str, Any] | None = None
    if is_pg_enabled():
        pg.update_session(
            session_id,
            status=SessionStatus.ENDED.value,
            ended_at=_utcnow(),
            billable_seconds=deduct,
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
    else:
        s["status"] = SessionStatus.ENDED.value
        s["timer_running"] = False
        s["ended_at"] = utc_now_iso()
        s["billable_seconds"] = deduct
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
    if is_pg_enabled():
        persisted = pg.insert_message(
            session_id=session_id,
            school_id=actor.school_id,
            user_id=actor.user_id,
            role=req.role,
            content=content,
        )
        message_id = persisted["id"]
        created_at = persisted["created_at"]
    else:
        message_id = new_id("msg")
        created_at = utc_now_iso()
        store.chat_messages.append(
            {
                "id": message_id,
                "school_id": actor.school_id,
                "session_id": session_id,
                "user_id": actor.user_id,
                "role": req.role,
                "content": content,
                "created_at": created_at,
            }
        )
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
    if is_pg_enabled():
        entries = pg.fetch_ledger_entries(actor.user_id)
    else:
        entries = [e for e in store.minute_ledger if e["user_id"] == actor.user_id]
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
    if is_pg_enabled():
        session = pg.fetch_session(session_id)
    else:
        session = store.sessions.get(session_id)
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


def _internal_admit_queued_pg(req: InternalAdmitRequest, balance: int) -> dict[str, Any]:
    """Insert a queued ``chat_sessions`` row keyed by the engine session id."""
    pg.insert_session(
        session_id=req.session_id,
        school_id=req.school_id,
        user_id=req.user_id,
        mode=InteractionStage.L3_DIGITAL_HUMAN.value,
        status=SessionStatus.QUEUED.value,
    )
    position = pg.queue_position(req.session_id)
    if position is not None:
        pg.update_session(req.session_id, queued_position=position)
    return {
        "session_id": req.session_id,
        "status": SessionStatus.QUEUED.value,
        "queue_position": position,
        "remaining_seconds": balance,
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
    use_pg = is_pg_enabled()
    existing = pg.fetch_session(req.session_id) if use_pg else store.sessions.get(req.session_id)
    if existing:
        # Idempotent re-admit of the same engine session (hook retries, restarts).
        if existing["status"] == SessionStatus.QUEUED.value:
            position = pg.queue_position(req.session_id) if use_pg else None
            return {
                "session_id": req.session_id,
                "status": SessionStatus.QUEUED.value,
                "queue_position": position,
                "remaining_seconds": resolve_balance_seconds(req.user_id, store),
            }
        return _internal_session_payload(existing, req.user_id, store)

    balance = resolve_balance_seconds(req.user_id, store)
    memory_gate: dict[str, Any] | None = None
    if req.mode == InteractionStage.L3_DIGITAL_HUMAN:
        if balance <= 0:
            return {
                "status": SessionStatus.DEGRADED_AUDIO.value,
                "remaining_seconds": 0,
                "suggested_action": "continue_audio_chat",
                "copy_zh": AUDIO_CONTINUE_COPY,
            }
        if use_pg:
            if pg.user_has_active_avatar_session(req.user_id):
                raise HTTPException(status_code=409, detail={"code": "DUPLICATE_ACTIVE_SESSION"})
            active_count = pg.count_active_avatar_sessions()
            if active_count >= _max_concurrent_avatar(store):
                return _internal_admit_queued_pg(req, balance)
        else:
            # Same atomic gate as the parent surface: duplicate check, cap and
            # queue/insert share one critical section keyed by the engine id.
            memory_gate = store.admit_or_queue_avatar_session(
                user_id=req.user_id,
                school_id=req.school_id,
                mode=req.mode.value,
                language=req.language,
                cap=_max_concurrent_avatar(store),
                session_id=req.session_id,
            )
            if memory_gate["decision"] == "duplicate":
                raise HTTPException(status_code=409, detail={"code": "DUPLICATE_ACTIVE_SESSION"})
            if memory_gate["decision"] == "queued":
                return {
                    "session_id": req.session_id,
                    "status": SessionStatus.QUEUED.value,
                    "queue_position": memory_gate["queue_position"],
                    "remaining_seconds": balance,
                }

    if use_pg:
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
    else:
        # The atomic gate already inserted the READY session row.
        session = memory_gate["session"] if memory_gate is not None else {
            "id": req.session_id,
            "user_id": req.user_id,
            "school_id": req.school_id,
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
        if memory_gate is None:
            store.sessions[req.session_id] = session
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
    if is_pg_enabled():
        updates: dict[str, Any] = {"status": SessionStatus.ACTIVE.value}
        if s["first_utterance_at"] is None:
            now = _utcnow()
            updates["first_utterance_at"] = now
            updates["started_at"] = now
        pg.update_session(session_id, **updates)
        s = pg.fetch_session(session_id) or s
    else:
        if s["first_utterance_at"] is None:
            s["first_utterance_at"] = utc_now_iso()
        s["status"] = SessionStatus.ACTIVE.value
        s["timer_running"] = s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value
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
    if is_pg_enabled():
        pg.update_session(session_id, status=SessionStatus.PAUSED.value)
        s = pg.fetch_session(session_id) or s
    else:
        s["status"] = SessionStatus.PAUSED.value
        s["timer_running"] = False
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
    if is_pg_enabled():
        pg.update_session(session_id, status=SessionStatus.ACTIVE.value)
        s = pg.fetch_session(session_id) or s
    else:
        s["status"] = SessionStatus.ACTIVE.value
        s["timer_running"] = s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value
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
    deduct = req.billable_seconds if s["mode"] == InteractionStage.L3_DIGITAL_HUMAN.value else 0
    ledger_row: dict[str, Any] | None = None
    if is_pg_enabled():
        pg.update_session(
            session_id,
            status=SessionStatus.ENDED.value,
            ended_at=_utcnow(),
            billable_seconds=deduct,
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
    else:
        s["status"] = SessionStatus.ENDED.value
        s["timer_running"] = False
        s["ended_at"] = utc_now_iso()
        s["billable_seconds"] = deduct
        if deduct > 0:
            ledger_row = store.append_ledger(
                user_id=req.user_id,
                school_id=s["school_id"],
                delta_seconds=-deduct,
                event_type="session_deduct",
                ref_id=session_id,
                idempotency_key=f"session_deduct:{session_id}",
            )
    return {
        "session_id": session_id,
        "status": SessionStatus.ENDED.value,
        "deducted_seconds": deduct,
        "remaining_seconds": resolve_balance_seconds(req.user_id, store),
        "ledger_entry_id": ledger_row["id"] if ledger_row else None,
    }
