"""Domain 5: Action Plans (Opt-In Memory), Return Greeting & Session Reports (M7/M8).

Spec 06 contracts:
- ``POST /api/v1/plans`` writes ONLY when ``opt_in_confirmed=true``; a declined
  opt-in returns ``{"saved": false}`` and performs zero writes in both backends.
- ``GET /api/v1/plans/return-greeting`` turns the newest active plan into the
  finalised follow-up line (M8).
- ``POST /api/v1/sessions/{id}/report`` enqueue-only: it inserts a ``pending``
  report row plus one queue job and returns ``{"queued": true, "report_id"}``
  immediately (hangup latency never depends on report generation). The same
  URL also carries the Wave 13 synchronous summary leg when the caller posts
  an explicit ``transcript`` field.
- ``GET /api/v1/sessions/{id}/report`` answers ``pending`` / ``ready`` (the
  ready body carries the sanitized three-part summary + style verdict).

Dual-mode: handlers branch once through ``service`` /
``sessions_ledger.persistence`` so memory-mode behaviour stays byte-compatible
with the Wave 0 tests while postgres mode hits the real tables.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from minna.brain.prompts import RETURN_GREETING_TEMPLATE
from minna.domains.memory_commit import service as memory_commit_service
from minna.domains.plans_reports import service
from minna.domains.sessions_ledger import persistence as session_pg
from minna.shared.contracts import ActorContext
from minna.shared.deps import get_store, require_consented_parent
from minna.shared.store import StateStore
from minna.worker import report_gen

router = APIRouter(tags=["domain:plans_reports"])


class CreatePlanRequest(BaseModel):
    session_id: str
    title: str
    detail: str
    opt_in_confirmed: bool


class UpdatePlanRequest(BaseModel):
    title: str | None = None
    detail: str | None = None
    status: str | None = None


class PlanEntry(BaseModel):
    """Full plan row; PG datetimes and memory ISO strings both serialize as ISO.

    ``session_id`` is nullable in the schema (Spec 14 T1.1 preset plans are
    seeded without a session) and must serialize as ``null`` here.
    """

    id: str
    school_id: str
    user_id: str
    session_id: str | None = None
    title: str
    detail: str
    opt_in_confirmed: bool
    status: str
    created_at: datetime
    updated_at: datetime


class CreatePlanResponse(BaseModel):
    """Declined opt-in returns only ``saved``+``reason`` (exclude_unset keeps that shape)."""

    saved: bool
    reason: str | None = None
    plan: PlanEntry | None = None


class PlanListResponse(BaseModel):
    plans: list[PlanEntry]


class UpdatePlanResponse(BaseModel):
    plan: PlanEntry


class DeletePlanResponse(BaseModel):
    deleted: bool
    plan_id: str


class ReturnGreetingResponse(BaseModel):
    has_saved_plan: bool
    plan_id: str | None = None
    greeting_zh: str | None = None


class InternalReturnGreetingResponse(BaseModel):
    has_saved_plan: bool
    plan_id: str | None = None
    plan_title: str | None = None
    greeting_zh: str | None = None


class GenerateReportResponse(BaseModel):
    """Hangup response: the summary is already generated, so it travels here.

    ``queued`` stays in the payload for the frontend contract but is always
    ``False`` now — FR-018 removed the report queue.
    """

    queued: bool = False
    report_id: str
    session_id: str
    report_status: str
    summary_zh: str | None = None
    core_concern: str | None = None
    empathy_affirmation: str | None = None
    next_step_try: str | None = None
    style_check_passed: bool = False
    style_reasons: list[str] = []


class SessionReportTurn(BaseModel):
    """One transcript line the client accumulated in memory (Wave 13)."""

    role: Literal["parent", "doctor"] = "parent"
    text: str


class SessionSummaryRequest(BaseModel):
    """Body of the Wave 13 synchronous summary leg.

    The two legs share one URL (the frontend posts both shapes to
    ``POST /sessions/{id}/report``); they are told apart by whether the
    caller explicitly sent a ``transcript`` field — ``plans.ts`` posts
    ``{}`` to trigger the async queue leg, ``sessions.ts`` posts the
    in-memory transcript to get the Dr-Zhou summary card right away.
    """

    language: str = "zh-CN"
    duration_seconds: int = 0
    transcript: list[SessionReportTurn] = []


class SessionSummaryResponse(BaseModel):
    report: str


class SessionReportResponse(BaseModel):
    """pending exposes the 6 base keys; ready/failed add the optional ones."""

    report_id: str
    session_id: str | None = None
    status: str
    report_status: str
    created_at: str | None = None
    style_check_passed: bool
    core_concern: str | None = None
    empathy_affirmation: str | None = None
    next_step_try: str | None = None
    summary_zh: str | None = None
    style_reasons: list[str] | None = None


class ReportHistoryItem(BaseModel):
    report_id: str
    session_id: str | None = None
    status: str
    core_concern: str | None = None
    empathy_affirmation: str | None = None
    next_step_try: str | None = None
    style_check_passed: bool
    created_at: str | None = None


class ReportListResponse(BaseModel):
    reports: list[ReportHistoryItem]


def _load_owned_session(
    session_id: str,
    actor: ActorContext,
    store: StateStore,
) -> dict[str, Any]:
    """404 for missing *and* foreign sessions (same rule as Domain 4)."""
    session = session_pg.fetch_session(session_id)
    if not session or session.get("user_id") != actor.user_id:
        raise HTTPException(status_code=404, detail={"code": "SESSION_NOT_FOUND"})
    return session


# ---------------------------------------------------------------------------
# Action plans (M7)
# ---------------------------------------------------------------------------


@router.post(
    "/api/v1/plans",
    summary="保存行动计划：仅 opt_in_confirmed=true 落库，拒绝时零写入",
    response_model=CreatePlanResponse,
    response_model_exclude_unset=True,
)
def create_action_plan(
    req: CreatePlanRequest,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Save an action plan ONLY after the parent explicitly opts in (M7 P0).

    Redline: a declined opt-in returns before touching either backend, so no
    ``action_plans`` row (postgres included) is ever written.
    """
    if not req.opt_in_confirmed:
        return {"saved": False, "reason": "opt_in_not_confirmed"}
    if not req.title.strip():
        raise HTTPException(status_code=400, detail={"code": "EMPTY_TITLE"})
    if len(req.title.strip()) > service.TITLE_MAX_CHARS:
        # Reject instead of silently rewriting: the column is VARCHAR(120).
        raise HTTPException(
            status_code=400,
            detail={"code": "TITLE_TOO_LONG", "max_chars": service.TITLE_MAX_CHARS},
        )
    plan = service.create_plan(
        user_id=actor.user_id,
        school_id=actor.school_id,
        session_id=req.session_id,
        title=req.title.strip(),
        detail=req.detail,
    )
    return {"saved": True, "plan": plan}


@router.get(
    "/api/v1/plans",
    summary="列出当前家长全部未删除的计划（旧→新）",
    response_model=PlanListResponse,
)
def list_action_plans(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    return {"plans": service.list_plans(actor.user_id)}


@router.patch(
    "/api/v1/plans/{plan_id}",
    summary="编辑本人计划（标题/详情/状态），他人或不存在一律 404",
    response_model=UpdatePlanResponse,
)
def update_action_plan(
    plan_id: str,
    req: UpdatePlanRequest,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Edit a plan; missing and foreign plans are indistinguishable (404)."""
    plan = service.get_plan(plan_id)
    if not plan or plan["user_id"] != actor.user_id:
        raise HTTPException(status_code=404, detail={"code": "PLAN_NOT_FOUND"})
    if req.title is not None and len(req.title.strip()) > service.TITLE_MAX_CHARS:
        raise HTTPException(
            status_code=400,
            detail={"code": "TITLE_TOO_LONG", "max_chars": service.TITLE_MAX_CHARS},
        )
    updated = service.update_plan(
        plan_id,
        title=req.title,
        detail=req.detail,
        status=req.status,
    )
    return {"plan": updated}


@router.delete(
    "/api/v1/plans/{plan_id}",
    summary="硬删除本人计划，回访话术随之立即失效",
    response_model=DeletePlanResponse,
)
def delete_action_plan(
    plan_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Delete a plan; the M8 return greeting dies with it immediately."""
    plan = service.get_plan(plan_id)
    if not plan or plan["user_id"] != actor.user_id:
        raise HTTPException(status_code=404, detail={"code": "PLAN_NOT_FOUND"})
    service.delete_plan(plan_id)
    return {"deleted": True, "plan_id": plan_id}


@router.get(
    "/api/v1/plans/return-greeting",
    summary="M8 回访话术：由最新 active 计划生成，无计划时 has_saved_plan=false",
    response_model=ReturnGreetingResponse,
    response_model_exclude_unset=True,
)
def get_return_greeting(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Finalised follow-up line from the newest active plan (M8)."""
    # G-18: the greeting follows the per-parent memory switch. With the switch
    # off the plan itself is untouched — it just stops being spoken.
    if not memory_commit_service.memory_enabled_for_user(actor.user_id):
        return {"has_saved_plan": False, "greeting_zh": None}
    plan = service.latest_active_plan(actor.user_id)
    if not plan:
        return {"has_saved_plan": False, "greeting_zh": None}
    return {
        "has_saved_plan": True,
        "plan_id": plan["id"],
        "greeting_zh": RETURN_GREETING_TEMPLATE.format(plan_title=plan["title"]),
    }


@router.get(
    "/api/v1/internal/plans/return-greeting",
    summary="brain 内部回访话术：只出计划标题与成稿，绝不外泄 plan detail",
    response_model=InternalReturnGreetingResponse,
    response_model_exclude_unset=True,
)
def internal_return_greeting(user_id: str):
    """Brain-facing variant of the M8 greeting (same machine, internal network).

    The brain process has no parent JWT; it passes the (already consent-gated)
    user id it received from the chat proxy. Only the plan title and the
    finalized line leave this process — never the plan detail text.
    """
    # G-18: same per-parent gate as the parent-facing variant.
    if not memory_commit_service.memory_enabled_for_user(user_id):
        return {"has_saved_plan": False, "plan_title": None, "greeting_zh": None}
    plan = service.latest_active_plan(user_id)
    if not plan:
        return {"has_saved_plan": False, "plan_title": None, "greeting_zh": None}
    return {
        "has_saved_plan": True,
        "plan_id": plan["id"],
        "plan_title": plan["title"],
        "greeting_zh": RETURN_GREETING_TEMPLATE.format(plan_title=plan["title"]),
    }


# ---------------------------------------------------------------------------
# Session reports (generated on the spot at hangup)
# ---------------------------------------------------------------------------


@router.post(
    "/api/v1/sessions/{session_id}/report",
    summary="会话报告：带 transcript 即经 Brain 出小结，否则挂机当场生成小结并随响应返回",
    response_model=GenerateReportResponse | SessionSummaryResponse,
)
async def generate_session_report(
    session_id: str,
    req: SessionSummaryRequest | None = None,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Two legs share this URL (the frontend posts both shapes to it).

    - Explicit ``transcript`` field (Wave 13, ``sessions.ts``): the Brain turns
      the in-memory transcript into the Dr-Zhou summary card right away —
      nothing is stored server-side, under 2 turns is a 400, Brain outage a 503.
    - No/empty body (M8, ``plans.ts``): generate the post-session report and
      return its content in this response (FR-018). Repeating the call while a
      ready report exists returns the same ``report_id`` instead of a duplicate.
    """
    _load_owned_session(session_id, actor, store)
    if req is not None and "transcript" in req.model_fields_set:
        from minna.domains.plans_reports.summary_service import VoiceServiceError, summarize_session_report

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
                school_id=actor.school_id,
            )
        except VoiceServiceError as exc:
            if str(exc) == "BRAIN_NOT_CONFIGURED":
                raise HTTPException(status_code=503, detail={"code": "BRAIN_NOT_CONFIGURED"}) from None
            raise HTTPException(status_code=503, detail={"code": "BRAIN_UNAVAILABLE"}) from None
        return SessionSummaryResponse(report=report)

    existing = service.latest_report_for_session(session_id, actor.user_id)
    if existing and existing["report_status"] == service.REPORT_READY:
        # Idempotent: a ready report is never regenerated for the same session.
        return _report_body(session_id, existing)
    report = service.create_report(
        user_id=actor.user_id,
        school_id=actor.school_id,
        session_id=session_id,
    )
    try:
        report_gen.generate_report(
            report_id=report["id"],
            session_id=session_id,
            user_id=actor.user_id,
        )
    except Exception:  # noqa: BLE001 - the hangup must never fail on reporting
        # Fall back to the soft notice; the caller still gets a 200 and a body.
        return report_gen.fail_report(report["id"], session_id)
    return _report_body(session_id, service.get_report(report["id"]) or report)


def _report_body(session_id: str, report: dict[str, Any]) -> dict[str, Any]:
    """Shape one hangup response from a report row (ready or failed)."""
    return {
        "queued": False,
        "report_id": report["id"],
        "session_id": session_id,
        "report_status": report["report_status"],
        "summary_zh": report.get("content"),
        "core_concern": report.get("core_concern"),
        "empathy_affirmation": report.get("empathy_affirmation"),
        "next_step_try": report.get("next_step_try"),
        "style_check_passed": bool(report.get("style_check_passed")),
        "style_reasons": report.get("style_reasons") or [],
    }


@router.get(
    "/api/v1/sessions/{session_id}/report",
    summary="轮询单会话报告：pending 轻量体 / ready 三段式摘要+风格判定 / failed 软提示",
    response_model=SessionReportResponse,
    response_model_exclude_unset=True,
)
def get_session_report(
    session_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Poll one report: ``pending`` while queued, structured body once ready."""
    report = service.latest_report_for_session(session_id, actor.user_id)
    if not report:
        raise HTTPException(status_code=404, detail={"code": "REPORT_NOT_FOUND"})
    body: dict[str, Any] = {
        "report_id": report["id"],
        "session_id": session_id,
        "status": report["report_status"],
        "report_status": report["report_status"],
        "created_at": report["created_at"],
        "style_check_passed": bool(report["style_check_passed"]),
    }
    if report["report_status"] == service.REPORT_READY:
        body.update(
            {
                "core_concern": report.get("core_concern"),
                "empathy_affirmation": report.get("empathy_affirmation"),
                "next_step_try": report.get("next_step_try"),
                "summary_zh": report.get("content"),
                "style_reasons": report.get("style_reasons") or [],
            }
        )
    elif report["report_status"] == service.REPORT_FAILED:
        # Soft spoken notice instead of an error surface for the parent.
        body["summary_zh"] = report.get("content")
    return body


@router.get(
    "/api/v1/reports",
    summary="家长报告历史（新→旧，PG 限 50 条），供记录页展示",
    response_model=ReportListResponse,
)
def list_session_reports(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Report history for the parent's record page (newest first)."""
    reports = service.list_reports(actor.user_id)
    return {
        "reports": [
            {
                "report_id": r["id"],
                "session_id": r["session_id"],
                "status": r["report_status"],
                "core_concern": r.get("core_concern"),
                "empathy_affirmation": r.get("empathy_affirmation"),
                "next_step_try": r.get("next_step_try"),
                "style_check_passed": bool(r["style_check_passed"]),
                "created_at": r["created_at"],
            }
            for r in reports
        ]
    }

