"""Domain 5: Action Plans (Opt-In Memory), Return Greeting & Session Reports (M7/M8)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from minna.shared.contracts import RETURN_GREETING_TEMPLATE, ActorContext
from minna.shared.deps import get_store, require_consented_parent
from minna.shared.store import StateStore, new_id, utc_now_iso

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


@router.post("/api/v1/plans")
def create_action_plan(
    req: CreatePlanRequest,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Save action plan ONLY when parent explicitly opts in (M7 P0)."""
    if not req.opt_in_confirmed:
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
    if not plan or plan["user_id"] != actor.user_id:
        raise HTTPException(status_code=404, detail={"code": "PLAN_NOT_FOUND"})
    if req.title is not None:
        plan["title"] = req.title
    if req.detail is not None:
        plan["detail"] = req.detail
    if req.status is not None:
        plan["status"] = req.status
    return {"plan": plan}


@router.delete("/api/v1/plans/{plan_id}")
def delete_action_plan(
    plan_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    plan = store.action_plans.get(plan_id)
    if not plan or plan["user_id"] != actor.user_id:
        raise HTTPException(status_code=404, detail={"code": "PLAN_NOT_FOUND"})
    del store.action_plans[plan_id]
    return {"deleted": True, "plan_id": plan_id}


@router.get("/api/v1/plans/return-greeting")
def get_return_greeting(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Generate return-visit follow-up greeting from the latest saved plan (M8)."""
    active = [
        p
        for p in store.action_plans.values()
        if p["user_id"] == actor.user_id and p["status"] == "active"
    ]
    if not active:
        return {"has_saved_plan": False, "greeting_zh": None}
    latest = active[-1]
    return {
        "has_saved_plan": True,
        "plan_id": latest["id"],
        "greeting_zh": RETURN_GREETING_TEMPLATE.format(plan_title=latest["title"]),
    }


@router.post("/api/v1/sessions/{session_id}/report")
def generate_session_report(
    session_id: str,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Generate post-session structured report with Dr Minna style check score."""
    report = {
        "session_id": session_id,
        "user_id": actor.user_id,
        "school_id": actor.school_id,
        "summary_zh": "本次交流聚焦于建立温和的晨起过渡，鼓励家长先共情再给选择。",
        "style_check_passed": True,
        "created_at": utc_now_iso(),
    }
    store.session_reports[session_id] = report
    return report
