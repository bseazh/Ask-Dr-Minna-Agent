"""Domain 5: Action Plans (Opt-In Memory), Return Greeting & Session Reports (M7/M8).

Redlines enforced here:
  * An action plan is written ONLY when ``opt_in_confirmed`` is true — a
    declined opt-in returns ``{saved: false}`` with zero store writes (M7 P0).
  * Plan deletion is a soft delete so the audit trail survives.
  * Session reports are produced by the async worker (``worker/report_gen.py``)
    from redacted job payloads; the hang-up path is never blocked by report
    generation.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from minna.brain.prompts import (
    RETURN_GREETING_TEMPLATE,
    build_return_visit_system_context,
)
from minna.shared.contracts import ActorContext
from minna.shared.deps import get_store, require_consented_parent
from minna.shared.store import StateStore, new_id, utc_now_iso
from minna.worker.report_gen import (
    build_report_job_from_session,
    compose_report,
    job_queue,
    run_pending_jobs,
)

router = APIRouter(tags=["domain:plans_reports"])

ACTIVE_PLAN_STATUSES = ("active", "paused")


class CreatePlanRequest(BaseModel):
    session_id: str
    title: str
    detail: str
    opt_in_confirmed: bool


class UpdatePlanRequest(BaseModel):
    title: str | None = None
    detail: str | None = None
    status: str | None = None


@router.post("/api/v1/plans")
def create_action_plan(
    req: CreatePlanRequest,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Save action plan ONLY when parent explicitly opts in (M7 P0)."""
    if not req.opt_in_confirmed:
        # Redline: declined opt-in must leave zero rows behind.
        return {"saved": False, "reason": "opt_in_not_confirmed"}
    pid = new_id("pln")
    plan = {
        "id": pid,
        "user_id": actor.user_id,
        "school_id": actor.school_id,
        "session_id": req.session_id,
        "title": req.title,
        "detail": req.detail,
        "status": "active",
        "opt_in_confirmed": True,
        "created_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
    }
    store.action_plans[pid] = plan
    return {"saved": True, "plan": plan}


@router.get("/api/v1/plans")
def list_action_plans(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    plans = [
        p
        for p in store.action_plans.values()
        if p["user_id"] == actor.user_id and p["status"] != "deleted"
    ]
    return {"plans": plans}


@router.patch("/api/v1/plans/{plan_id}")
def update_action_plan(
    plan_id: str,
    req: UpdatePlanRequest,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    plan = store.action_plans.get(plan_id)
    if not plan or plan["user_id"] != actor.user_id or plan["status"] == "deleted":
        raise HTTPException(status_code=404, detail={"code": "PLAN_NOT_FOUND"})
    if req.title is not None:
        plan["title"] = req.title
    if req.detail is not None:
        plan["detail"] = req.detail
    if req.status is not None:
        if req.status not in (*ACTIVE_PLAN_STATUSES, "done", "deleted"):
            raise HTTPException(status_code=422, detail={"code": "INVALID_PLAN_STATUS"})
        plan["status"] = req.status
    plan["updated_at"] = utc_now_iso()
    return {"plan": plan}


@router.delete("/api/v1/plans/{plan_id}")
def delete_action_plan(
    plan_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Soft delete so the audit trail survives; greeting stops using the plan."""
    plan = store.action_plans.get(plan_id)
    if not plan or plan["user_id"] != actor.user_id or plan["status"] == "deleted":
        raise HTTPException(status_code=404, detail={"code": "PLAN_NOT_FOUND"})
    plan["status"] = "deleted"
    plan["updated_at"] = utc_now_iso()
    return {"deleted": True, "plan_id": plan_id}


@router.get("/api/v1/plans/return-greeting")
def get_return_greeting(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Generate return-visit follow-up greeting from the latest saved plan (M8)."""
    active = sorted(
        (
            p
            for p in store.action_plans.values()
            if p["user_id"] == actor.user_id and p["status"] in ACTIVE_PLAN_STATUSES
        ),
        key=lambda p: p["created_at"],
    )
    if not active:
        return {"has_saved_plan": False, "greeting_zh": None}
    latest = active[-1]
    return {
        "has_saved_plan": True,
        "plan_id": latest["id"],
        "plan_title": latest["title"],
        "greeting_zh": RETURN_GREETING_TEMPLATE.format(plan_title=latest["title"]),
        "brain_context": build_return_visit_system_context(latest["title"], latest.get("detail")),
    }


@router.post("/api/v1/sessions/{session_id}/report")
def generate_session_report(
    session_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Enqueue the post-session report job and return the ready report.

    The hang-up path only enqueues; actual generation happens in the worker.
    The local adapter drains the queue synchronously so tests and dev runs
    observe the final report in the same request, while production points the
    same queue at PG + a background worker.
    """
    session = store.sessions.get(session_id)
    if not session or session["user_id"] != actor.user_id:
        raise HTTPException(status_code=404, detail={"code": "SESSION_NOT_FOUND"})

    existing = store.session_reports.get(session_id)
    if existing and existing.get("status") == "ready":
        return {**existing, "already_generated": True}

    plan_title = next(
        (
            p["title"]
            for p in store.action_plans.values()
            if p["user_id"] == actor.user_id
            and p["session_id"] == session_id
            and p["status"] in ACTIVE_PLAN_STATUSES
        ),
        None,
    )
    message_count = sum(1 for m in store.chat_messages if m.get("session_id") == session_id)
    # Pre-redacted hints only — no raw transcript ever enters the job payload.
    topic_hints = [plan_title] if plan_title else ["亲子交流"]

    job = build_report_job_from_session(
        session=session,
        message_count=message_count,
        topic_hints=topic_hints,
        plan_title=plan_title,
    )
    job_queue.enqueue(job)
    run_pending_jobs()  # local-adapter drain; no-op when queue is empty

    report = job.report or compose_report(job)  # hard fallback, queue never blocks parents
    store.session_reports[session_id] = report
    return {**report, "already_generated": False}


@router.get("/api/v1/sessions/{session_id}/report")
def get_session_report(
    session_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    report = store.session_reports.get(session_id)
    if not report or report["user_id"] != actor.user_id:
        raise HTTPException(status_code=404, detail={"code": "REPORT_NOT_FOUND"})
    return report


@router.get("/api/v1/reports")
def list_my_reports(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    reports = sorted(
        (r for r in store.session_reports.values() if r["user_id"] == actor.user_id),
        key=lambda r: r["created_at"],
        reverse=True,
    )
    return {"reports": reports}
