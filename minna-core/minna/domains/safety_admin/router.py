"""Domain 6: Safety Alerts, Manual Billing Verification & School Summary (M10/M12/M13/M14)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from minna.shared.contracts import EMERGENCY_COPY, ActorContext, AlertStatus, UserRole
from minna.shared.deps import get_store, require_consented_parent, require_roles
from minna.shared.store import StateStore, new_id, utc_now_iso

router = APIRouter(tags=["domain:safety_admin"])


class EmergencyTriggerRequest(BaseModel):
    session_id: str | None = None
    trigger_category: str = "self_harm_or_abuse"


class AlertUpdateRequest(BaseModel):
    status: AlertStatus
    handled_note: str = ""


class PaymentProofRequest(BaseModel):
    proof_cos_key: str
    claimed_amount_cents: int
    requested_minutes: int


class VerifyProofRequest(BaseModel):
    approved: bool
    reject_reason: str = ""


@router.get("/api/v1/emergency/resources")
def get_emergency_resources():
    """Return verified emergency hotlines without claiming staff were already notified."""
    return {
        "emergency_copy_zh": EMERGENCY_COPY,
        "staff_notified": False,
        "hotlines": [
            {"region": "CN", "name": "急救 / 报警", "number": "120 / 110"},
            {"region": "MO", "name": "澳门紧急求助", "number": "999"},
        ],
    }


@router.post("/api/v1/emergency/trigger")
def trigger_emergency_alert(
    req: EmergencyTriggerRequest,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Create safety alert for M14 ops panel. Never claim 'notified' before real delivery."""
    aid = new_id("alt")
    alert = {
        "id": aid,
        "session_id": req.session_id,
        "user_id": actor.user_id,
        "school_id": actor.school_id,
        "severity": "critical",
        "trigger_category": req.trigger_category,
        "status": AlertStatus.OPEN.value,
        "delivery_confirmed": False,
        "handled_by": None,
        "handled_note": "",
        "created_at": utc_now_iso(),
    }
    store.safety_alerts[aid] = alert
    return {
        "alert_id": aid,
        "emergency_copy_zh": EMERGENCY_COPY,
        "show_notified_badge": False,  # Redline: must remain False until confirmed delivery.
    }


@router.get("/api/v1/admin/alerts")
def list_safety_alerts(
    actor: ActorContext = Depends(require_roles(UserRole.OPS, UserRole.REVIEWER)),
    store: StateStore = Depends(get_store),
):
    return {"alerts": list(store.safety_alerts.values())}


@router.patch("/api/v1/admin/alerts/{alert_id}")
def update_safety_alert(
    alert_id: str,
    req: AlertUpdateRequest,
    actor: ActorContext = Depends(require_roles(UserRole.OPS, UserRole.REVIEWER)),
    store: StateStore = Depends(get_store),
):
    alert = store.safety_alerts.get(alert_id)
    if not alert:
        raise HTTPException(status_code=404, detail={"code": "ALERT_NOT_FOUND"})
    alert["status"] = req.status.value
    alert["handled_by"] = actor.user_id
    alert["handled_note"] = req.handled_note
    if req.status in (AlertStatus.ACKNOWLEDGED, AlertStatus.RESOLVED):
        alert["delivery_confirmed"] = True
    return {"alert": alert}


@router.post("/api/v1/billing/proofs")
def submit_payment_proof(
    req: PaymentProofRequest,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    pid = new_id("pay")
    proof = {
        "id": pid,
        "user_id": actor.user_id,
        "school_id": actor.school_id,
        "proof_cos_key": req.proof_cos_key,
        "claimed_amount_cents": req.claimed_amount_cents,
        "requested_minutes": req.requested_minutes,
        "status": "pending",
        "reviewed_by": None,
        "created_at": utc_now_iso(),
    }
    store.payment_proofs[pid] = proof
    return proof


@router.post("/api/v1/admin/billing/proofs/{proof_id}/verify")
def verify_payment_proof(
    proof_id: str,
    req: VerifyProofRequest,
    actor: ActorContext = Depends(require_roles(UserRole.OPS)),
    store: StateStore = Depends(get_store),
):
    """Manual payment verification (M12): approved proof atomically credits minute_ledger."""
    proof = store.payment_proofs.get(proof_id)
    if not proof:
        raise HTTPException(status_code=404, detail={"code": "PROOF_NOT_FOUND"})
    if proof["status"] != "pending":
        raise HTTPException(status_code=409, detail={"code": "PROOF_ALREADY_PROCESSED"})
    proof["reviewed_by"] = actor.user_id
    if req.approved:
        proof["status"] = "approved"
        row = store.append_ledger(
            user_id=proof["user_id"],
            school_id=proof["school_id"],
            delta_seconds=proof["requested_minutes"] * 60,
            event_type="manual_topup",
            ref_id=proof_id,
            idempotency_key=f"manual_topup:{proof_id}",
        )
        return {"status": "approved", "ledger_entry_id": row["id"], "new_balance_seconds": row["balance_after_seconds"]}
    proof["status"] = "rejected"
    proof["reject_reason"] = req.reject_reason
    return {"status": "rejected", "reject_reason": req.reject_reason}


@router.get("/api/v1/admin/schools/summary")
def get_school_summary(
    actor: ActorContext = Depends(require_roles(UserRole.OPS, UserRole.REVIEWER)),
    store: StateStore = Depends(get_store),
):
    """Combined aggregate figures per school only (no individual parent PII, M13)."""
    by_school: dict[str, dict[str, int]] = {}
    for user in store.users.values():
        if user["role"] != UserRole.PARENT.value:
            continue
        sc = user["school_id"]
        by_school.setdefault(sc, {"parent_count": 0, "session_count": 0, "billable_seconds": 0})
        by_school[sc]["parent_count"] += 1
    for s in store.sessions.values():
        sc = s["school_id"]
        by_school.setdefault(sc, {"parent_count": 0, "session_count": 0, "billable_seconds": 0})
        by_school[sc]["session_count"] += 1
        by_school[sc]["billable_seconds"] += s.get("billable_seconds", 0)
    return {"schools": by_school}
