"""Domain 6: Safety Alerts, Manual Billing Verification & School Summary (M10/M12/M13/M14)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel

from minna.domains.safety_admin.alerts import append_audit_log, create_alert
from minna.domains.safety_admin.storage import get_proof_storage
from minna.shared.contracts import EMERGENCY_COPY, ActorContext, AlertStatus, UserRole
from minna.shared.deps import get_store, require_consented_parent, require_roles
from minna.shared.store import StateStore, new_id, utc_now_iso

router = APIRouter(tags=["domain:safety_admin"])

EMERGENCY_HOTLINES = [
    {"region": "CN", "name": "急救 / 报警", "number": "120 / 110"},
    {"region": "MO", "name": "澳门紧急求助", "number": "999"},
]

# M13: the school summary response may ONLY carry these aggregate keys - any
# per-parent field (phone, message text, plan content) is structurally excluded.
SCHOOL_SUMMARY_FIELDS = (
    "school_id",
    "parent_count",
    "session_count",
    "billable_seconds",
    "open_alert_count",
)

_MAX_PROOF_BYTES = 8 * 1024 * 1024
_ALLOWED_PROOF_CONTENT_TYPES = {"image/png", "image/jpeg", "image/webp", "application/pdf"}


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
        "hotlines": EMERGENCY_HOTLINES,
    }


@router.post("/api/v1/emergency/trigger")
def trigger_emergency_alert(
    req: EmergencyTriggerRequest,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Create safety alert for M14 ops panel. Never claim 'notified' before real delivery."""
    alert = create_alert(
        store,
        user_id=actor.user_id,
        school_id=actor.school_id,
        session_id=req.session_id,
        trigger_category=req.trigger_category,
        source="parent_manual",
    )
    return {
        "alert_id": alert["id"],
        "emergency_copy_zh": EMERGENCY_COPY,
        "hotlines": EMERGENCY_HOTLINES,
        "show_notified_badge": False,  # Redline: must remain False until confirmed delivery.
    }


@router.get("/api/v1/admin/alerts")
def list_safety_alerts(
    status: AlertStatus | None = Query(default=None),
    actor: ActorContext = Depends(require_roles(UserRole.OPS, UserRole.REVIEWER)),
    store: StateStore = Depends(get_store),
):
    alerts = [
        a
        for a in store.safety_alerts.values()
        if status is None or a["status"] == status.value
    ]
    # Newest first so the on-call operator sees fresh critical events on top.
    alerts.sort(key=lambda a: a["created_at"], reverse=True)
    return {
        "alerts": alerts,
        "open_count": sum(1 for a in alerts if a["status"] == AlertStatus.OPEN.value),
    }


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
    append_audit_log(
        store,
        actor_id=actor.user_id,
        school_id=alert["school_id"],
        action="safety_alert_updated",
        target=alert_id,
        detail={"status": req.status.value},  # handled_note may carry PII: keep it out.
    )
    return {"alert": alert}


@router.post("/api/v1/billing/proofs/upload")
def upload_payment_proof_file(
    file: UploadFile = File(...),
    actor: ActorContext = Depends(require_consented_parent),
):
    """Dual-mode upload (COS/Local) for transfer screenshots; returns the storage key."""
    content = file.file.read()
    if not content:
        raise HTTPException(status_code=400, detail={"code": "EMPTY_PROOF_FILE"})
    if len(content) > _MAX_PROOF_BYTES:
        raise HTTPException(status_code=413, detail={"code": "PROOF_FILE_TOO_LARGE"})
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if content_type and content_type not in _ALLOWED_PROOF_CONTENT_TYPES:
        raise HTTPException(status_code=415, detail={"code": "UNSUPPORTED_PROOF_TYPE"})
    storage = get_proof_storage()
    key = storage.save(file.filename or "receipt.png", content)
    return {
        "proof_cos_key": key,
        "storage_mode": storage.mode,
        "uploaded_by": actor.user_id,
        "created_at": utc_now_iso(),
    }


@router.post("/api/v1/billing/proofs")
def submit_payment_proof(
    req: PaymentProofRequest,
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    if req.requested_minutes <= 0:
        raise HTTPException(status_code=400, detail={"code": "INVALID_REQUESTED_MINUTES"})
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
        "reject_reason": "",
        "created_at": utc_now_iso(),
    }
    store.payment_proofs[pid] = proof
    append_audit_log(
        store,
        actor_id=actor.user_id,
        school_id=actor.school_id,
        action="payment_proof_submitted",
        target=pid,
        detail={"requested_minutes": req.requested_minutes},
    )
    return proof


@router.get("/api/v1/admin/billing/proofs")
def list_payment_proofs(
    status: str | None = Query(default=None),
    actor: ActorContext = Depends(require_roles(UserRole.OPS, UserRole.REVIEWER)),
    store: StateStore = Depends(get_store),
):
    proofs = [
        p
        for p in store.payment_proofs.values()
        if status is None or p["status"] == status
    ]
    proofs.sort(key=lambda p: p["created_at"], reverse=True)
    return {"proofs": proofs}


@router.get("/api/v1/billing/proofs/mine")
def list_my_payment_proofs(
    actor: ActorContext = Depends(require_consented_parent),
    store: StateStore = Depends(get_store),
):
    """Parent-side view of own submitted proofs (status visibility only)."""
    proofs = [p for p in store.payment_proofs.values() if p["user_id"] == actor.user_id]
    proofs.sort(key=lambda p: p["created_at"], reverse=True)
    return proofs


@router.post("/api/v1/admin/billing/proofs/{proof_id}/verify")
def verify_payment_proof(
    proof_id: str,
    req: VerifyProofRequest,
    actor: ActorContext = Depends(require_roles(UserRole.OPS)),
    store: StateStore = Depends(get_store),
):
    """Manual payment verification (M12): approved proof atomically credits minute_ledger.

    The ledger write itself is idempotent on `manual_topup:<proof_id>`, and the
    pending-status guard makes any second review of the same proof return 409,
    so a repeated approval can never double-credit the parent's balance.
    """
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
        append_audit_log(
            store,
            actor_id=actor.user_id,
            school_id=proof["school_id"],
            action="payment_proof_approved",
            target=proof_id,
            detail={"ledger_entry_id": row["id"], "granted_seconds": row["delta_seconds"]},
        )
        return {"status": "approved", "ledger_entry_id": row["id"], "new_balance_seconds": row["balance_after_seconds"]}
    proof["status"] = "rejected"
    proof["reject_reason"] = req.reject_reason
    append_audit_log(
        store,
        actor_id=actor.user_id,
        school_id=proof["school_id"],
        action="payment_proof_rejected",
        target=proof_id,
        detail={},  # reject_reason is free text: never mirror it into audit logs.
    )
    return {"status": "rejected", "reject_reason": req.reject_reason}


@router.get("/api/v1/admin/schools/summary")
def get_school_summary(
    actor: ActorContext = Depends(require_roles(UserRole.OPS, UserRole.REVIEWER)),
    store: StateStore = Depends(get_store),
):
    """Aggregate figures per school only (no individual parent PII, M13).

    Keys are built from a fixed whitelist (SCHOOL_SUMMARY_FIELDS); there is no
    code path that could leak a phone number, message body or plan content.
    Shape stays dict-by-school to honour the Wave 0 shared contract.
    """
    by_school: dict[str, dict[str, int | str]] = {}
    for user in store.users.values():
        if user["role"] != UserRole.PARENT.value:
            continue
        row = by_school.setdefault(
            user["school_id"],
            {field: 0 for field in SCHOOL_SUMMARY_FIELDS if field != "school_id"}
            | {"school_id": user["school_id"]},
        )
        row["parent_count"] = int(row["parent_count"]) + 1
    for session in store.sessions.values():
        row = by_school.setdefault(
            session["school_id"],
            {field: 0 for field in SCHOOL_SUMMARY_FIELDS if field != "school_id"}
            | {"school_id": session["school_id"]},
        )
        row["session_count"] = int(row["session_count"]) + 1
        row["billable_seconds"] = int(row["billable_seconds"]) + int(
            session.get("billable_seconds", 0) or 0
        )
    for alert in store.safety_alerts.values():
        if alert["status"] != AlertStatus.OPEN.value:
            continue
        row = by_school.setdefault(
            alert["school_id"],
            {field: 0 for field in SCHOOL_SUMMARY_FIELDS if field != "school_id"}
            | {"school_id": alert["school_id"]},
        )
        row["open_alert_count"] = int(row["open_alert_count"]) + 1

    # Rebuild every row from the whitelist so no stray field can ever serialize.
    return {
        "schools": {
            school_id: {field: row[field] for field in SCHOOL_SUMMARY_FIELDS}
            for school_id, row in sorted(by_school.items())
        }
    }
