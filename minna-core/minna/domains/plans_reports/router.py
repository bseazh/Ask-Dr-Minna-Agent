"""Domain 5: Action Plans (Opt-In Memory), Return Greeting & Session Reports (M7/M8).

Spec 06 contracts:
- ``POST /api/v1/plans`` writes ONLY when ``opt_in_confirmed=true``; a declined
  opt-in returns ``{"saved": false}`` and performs zero writes in both backends.
- ``GET /api/v1/plans/return-greeting`` turns the newest active plan into the
  finalised follow-up line (M8).
- ``POST /api/v1/sessions/{id}/report`` enqueue-only: it inserts a ``pending``
  report row plus one queue job and returns ``{"queued": true, "report_id"}``
  immediately (hangup latency never depends on report generation).
- ``GET /api/v1/sessions/{id}/report`` answers ``pending`` / ``ready`` (the
  ready body carries the sanitized three-part summary + style verdict).

Dual-mode: handlers branch once through ``service`` /
``sessions_ledger.persistence`` so memory-mode behaviour stays byte-compatible
with the Wave 0 tests while postgres mode hits the real tables.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from minna.brain.prompts import RETURN_GREETING_TEMPLATE
from minna.db.session import is_pg_enabled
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


def _load_owned_session(
    session_id: str,
    actor: ActorContext,
    store: StateStore,
) -> dict[str, Any]:
    """404 for missing *and* foreign sessions (same rule as Domain 4)."""
    if is_pg_enabled():
        session = session_pg.fetch_session(session_id)
    else:
        session = store.sessions.get(session_id)
    if not session or session.get("user_id") != actor.user_id:
        raise HTTPException(status_code=404, detail={"code": "SESSION_NOT_FOUND"})
    return session


# ---------------------------------------------------------------------------
# Action plans (M7)
# ---------------------------------------------------------------------------


@router.post("/api/v1/plans")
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
    plan = service.create_plan(
        user_id=actor.user_id,
        school_id=actor.school_id,
        session_id=req.session_id,
        title=req.title.strip(),
        detail=req.detail,
    )
    return {"saved": True, "plan": plan}


@router.get("/api/v1/plans")
def list_action_plans(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    return {"plans": service.list_plans(actor.user_id)}


@router.patch("/api/v1/plans/{plan_id}")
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
    updated = service.update_plan(
        plan_id,
        title=req.title,
        detail=req.detail,
        status=req.status,
    )
    return {"plan": updated}


@router.delete("/api/v1/plans/{plan_id}")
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


@router.get("/api/v1/plans/return-greeting")
def get_return_greeting(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Finalised follow-up line from the newest active plan (M8)."""
    plan = service.latest_active_plan(actor.user_id)
    if not plan:
        return {"has_saved_plan": False, "greeting_zh": None}
    return {
        "has_saved_plan": True,
        "plan_id": plan["id"],
        "greeting_zh": RETURN_GREETING_TEMPLATE.format(plan_title=plan["title"]),
    }


@router.get("/api/v1/internal/plans/return-greeting")
def internal_return_greeting(user_id: str):
    """Brain-facing variant of the M8 greeting (same machine, internal network).

    The brain process has no parent JWT; it passes the (already consent-gated)
    user id it received from the chat proxy. Only the plan title and the
    finalized line leave this process — never the plan detail text.
    """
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
# Session reports (async, non-blocking)
# ---------------------------------------------------------------------------


@router.post("/api/v1/sessions/{session_id}/report")
def generate_session_report(
    session_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Trigger the post-session report: enqueue and answer at once (M8).

    Repeating the call while a report is already pending/ready returns the same
    ``report_id`` instead of queueing a duplicate job.
    """
    _load_owned_session(session_id, actor, store)
    existing = service.latest_report_for_session(session_id, actor.user_id)
    if existing and existing["report_status"] in (service.REPORT_PENDING, service.REPORT_READY):
        return {
            "queued": existing["report_status"] == service.REPORT_PENDING,
            "report_id": existing["id"],
            "session_id": session_id,
            "report_status": existing["report_status"],
        }
    report = service.create_report(
        user_id=actor.user_id,
        school_id=actor.school_id,
        session_id=session_id,
    )
    report_gen.enqueue_report_job(
        {
            "report_id": report["id"],
            "session_id": session_id,
            "user_id": actor.user_id,
        },
        run_key=f"session_report:{report['id']}",
        school_id=actor.school_id,
    )
    return {
        "queued": True,
        "report_id": report["id"],
        "session_id": session_id,
        "report_status": service.REPORT_PENDING,
    }


@router.get("/api/v1/sessions/{session_id}/report")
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


@router.get("/api/v1/reports")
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


@router.post("/api/v1/internal/reports/tick")
def tick_report_queue(
    store: StateStore = Depends(get_store),
):
    """Internal worker tick: drain exactly one queued report job.

    Unauthenticated like the other ``/api/v1/internal/*`` legs (knowledge
    whitelist/search); the response carries ids and statuses only, never report
    content.
    """
    result = report_gen.process_pending_report_once()
    if result is None:
        return {"ticked": False, "reason": "queue_empty"}
    return {"ticked": True, **result}
