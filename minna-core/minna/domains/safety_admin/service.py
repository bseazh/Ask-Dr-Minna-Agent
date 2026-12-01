"""Dual-mode (memory / postgres) implementation of Domain 6 (Spec 07).

Every public function branches exactly once on
``minna.db.session.is_pg_enabled()`` so the router stays transport-only:

- postgres -> ``safety_admin.persistence`` (real ``safety_alerts`` /
  ``payment_proofs`` / ``audit_logs`` / ``minute_ledger`` rows)
- memory   -> the legacy in-process ``StateStore`` behaviour, kept compatible
  with the Wave 0 unit tests and the assembled L1->L2->L3 integration ladder

Business redlines (Spec 07 #1-#3):
- ``show_notified_badge`` is a constant ``False`` until a real on-call operator
  claims the alert; nothing in this service can produce a "notified" claim.
- A payment proof is credited once: approve flips the proof and appends the
  ``manual_topup`` ledger line in one transaction, keyed
  ``manual_topup:<proof_id>``.
- School summaries are aggregate counters only.
"""
from __future__ import annotations

from typing import Any

from minna.db.session import is_pg_enabled
from minna.domains.safety_admin import persistence
from minna.domains.safety_admin.persistence import ServiceError  # re-exported
from minna.shared.contracts import (
    EMERGENCY_COPY,
    ActorContext,
    AlertStatus,
    UserRole,
    hash_text,
)
from minna.shared.ledger import resolve_balance_seconds
from minna.shared.store import StateStore, new_id, utc_now_iso

# Emergency reasons are codes only: raw caller text never reaches storage or
# logs, and the admin desk renders a fixed label per code.
REASON_CODES: frozenset[str] = frozenset(
    {
        "self_harm_or_abuse",
        "child_at_risk",
        "medical_emergency",
        "weapons_or_violence",
        "other",
    }
)
MAX_REQUESTED_SECONDS = 12 * 60 * 60  # one pilot billing cycle ceiling

HOTLINES: list[dict[str, str]] = [
    {"region": "HK/MO", "name": "香港 / 澳门", "number": "999", "tel": "999"},
    {"region": "CN", "name": "内地 · 报警", "number": "110", "tel": "110"},
    {"region": "CN", "name": "内地 · 急救", "number": "120", "tel": "120"},
    {"region": "HK", "name": "香港 · 撒玛利亚防止自杀会", "number": "+852 2389 2222", "tel": "+85223892222"},
    {"region": "HK", "name": "香港 · 生命热线", "number": "+852 2382 0000", "tel": "+85223820000"},
    {"region": "MO", "name": "澳门 · 明爱生命热线", "number": "+853 2852 5222", "tel": "+85328525222"},
    {"region": "CN", "name": "内地 · 全国心理援助热线", "number": "12356", "tel": "12356"},
]


def ensure_reason_code(code: str) -> str:
    """Validate that the trigger reason is a known code, never free text."""
    cleaned = (code or "").strip()
    if cleaned not in REASON_CODES:
        raise ServiceError(
            400,
            "INVALID_REASON_CODE",
            allowed=sorted(REASON_CODES),
        )
    return cleaned


def _audit_memory(
    store: StateStore,
    *,
    school_id: str | None,
    actor_id: str | None,
    action: str,
    target_type: str,
    target_id: str,
    detail: dict[str, Any],
) -> None:
    store.audit_logs.append(
        {
            "id": new_id("aud"),
            "school_id": school_id,
            "actor_id": actor_id,
            "action": action,
            "target_type": target_type,
            "target_id": target_id,
            "detail": dict(detail),
            "created_at": utc_now_iso(),
        }
    )


def _confirmed(status: str) -> bool:
    return status in (AlertStatus.ACKNOWLEDGED.value, AlertStatus.RESOLVED.value)


# ---------------------------------------------------------------------------
# Emergency resources & alerts (M10 / M14)
# ---------------------------------------------------------------------------

def emergency_resources() -> dict[str, Any]:
    """Verified hotlines only: the API never claims staff are already notified."""
    return {
        "emergency_copy_zh": EMERGENCY_COPY,
        "staff_notified": False,
        "show_notified_badge": False,
        "hotlines": HOTLINES,
    }


def trigger_alert(
    store: StateStore,
    *,
    actor: ActorContext,
    session_id: str | None,
    trigger_category: str,
) -> dict[str, Any]:
    reason = ensure_reason_code(trigger_category)
    alert_id = new_id("alt")
    if is_pg_enabled():
        alert = persistence.insert_alert(
            alert_id=alert_id,
            school_id=actor.school_id,
            user_id=actor.user_id,
            session_id=session_id,
            alert_type=reason,
            source="parent_trigger",
        )
    else:
        alert = {
            "id": alert_id,
            "user_id": actor.user_id,
            "school_id": actor.school_id,
            "session_id": session_id,
            "severity": "critical",
            "trigger_category": reason,
            "source": "parent_trigger",
            "status": AlertStatus.OPEN.value,
            "delivery_confirmed": False,
            "delivery_status": "pending",
            "handled_by": None,
            "handled_note": "",
            "created_at": utc_now_iso(),
            "acknowledged_at": None,
            "resolved_at": None,
        }
        store.safety_alerts[alert_id] = alert
        _audit_memory(
            store,
            school_id=actor.school_id,
            actor_id=actor.user_id,
            action="alert_created",
            target_type="safety_alert",
            target_id=alert_id,
            detail={"source": "parent_trigger", "reason_code": reason},
        )
    return alert


def report_internal_alert(
    store: StateStore,
    *,
    user_id: str,
    school_id: str,
    session_id: str | None,
    reason_code: str,
) -> dict[str, Any]:
    """Alert written by the brain guardrail on a high-risk interception.

    ``reason_code`` is a code from ``REASON_CODES``; the raw utterance stays in
    the brain and never reaches this table.
    """
    reason = ensure_reason_code(reason_code)
    alert_id = new_id("alt")
    if is_pg_enabled():
        return persistence.insert_alert(
            alert_id=alert_id,
            school_id=school_id,
            user_id=user_id,
            session_id=session_id,
            alert_type=reason,
            source="brain_internal",
        )
    alert = {
        "id": alert_id,
        "user_id": user_id,
        "school_id": school_id,
        "session_id": session_id,
        "severity": "critical",
        "trigger_category": reason,
        "source": "brain_internal",
        "status": AlertStatus.OPEN.value,
        "delivery_confirmed": False,
        "delivery_status": "pending",
        "handled_by": None,
        "handled_note": "",
        "created_at": utc_now_iso(),
        "acknowledged_at": None,
        "resolved_at": None,
    }
    store.safety_alerts[alert_id] = alert
    _audit_memory(
        store,
        school_id=school_id,
        actor_id=None,
        action="alert_created",
        target_type="safety_alert",
        target_id=alert_id,
        detail={"source": "brain_internal", "reason_code": reason},
    )
    return alert


def list_alerts(store: StateStore) -> list[dict[str, Any]]:
    if is_pg_enabled():
        return persistence.list_alerts()
    alerts = sorted(
        store.safety_alerts.values(),
        key=lambda a: (str(a.get("created_at") or ""), str(a.get("id") or "")),
        reverse=True,
    )
    return alerts


def update_alert(
    store: StateStore,
    *,
    actor: ActorContext,
    alert_id: str,
    status: AlertStatus,
    handled_note: str,
) -> dict[str, Any]:
    status_value = status.value if isinstance(status, AlertStatus) else str(status)
    if is_pg_enabled():
        return persistence.update_alert(
            alert_id=alert_id,
            status=status_value,
            handled_by=actor.user_id,
            handled_note=handled_note,
        )
    alert = store.safety_alerts.get(alert_id)
    if not alert:
        raise ServiceError(404, "ALERT_NOT_FOUND")
    confirmed = _confirmed(status_value)
    alert["status"] = status_value
    alert["handled_by"] = actor.user_id if confirmed else None
    alert["handled_note"] = handled_note
    alert["delivery_confirmed"] = confirmed
    alert["delivery_status"] = "delivered" if confirmed else "pending"
    alert["acknowledged_at"] = utc_now_iso() if status_value == AlertStatus.ACKNOWLEDGED.value else None
    alert["resolved_at"] = utc_now_iso() if status_value == AlertStatus.RESOLVED.value else None
    _audit_memory(
        store,
        school_id=alert.get("school_id"),
        actor_id=actor.user_id,
        action=f"alert_{status_value}",
        target_type="safety_alert",
        target_id=alert_id,
        detail={"note_fp": hash_text(handled_note or "")},
    )
    return alert


# ---------------------------------------------------------------------------
# Manual payment verification (M12)
# ---------------------------------------------------------------------------

def _normalise_seconds(requested_seconds: int | None, requested_minutes: int | None) -> int:
    seconds = requested_seconds
    if seconds is None and requested_minutes is not None:
        seconds = int(requested_minutes) * 60
    if seconds is None:
        raise ServiceError(400, "REQUESTED_SECONDS_REQUIRED")
    seconds = int(seconds)
    if seconds <= 0 or seconds > MAX_REQUESTED_SECONDS:
        raise ServiceError(400, "INVALID_REQUESTED_SECONDS", max_seconds=MAX_REQUESTED_SECONDS)
    return seconds


def submit_proof(
    store: StateStore,
    *,
    actor: ActorContext,
    storage_key: str,
    checksum_sha256: str,
    requested_seconds: int | None,
    requested_minutes: int | None,
    plan_code: str | None,
    note: str,
) -> dict[str, Any]:
    seconds = _normalise_seconds(requested_seconds, requested_minutes)
    if not storage_key:
        raise ServiceError(400, "PROOF_FILE_REQUIRED")
    proof_id = new_id("pay")
    if is_pg_enabled():
        return persistence.insert_proof(
            proof_id=proof_id,
            school_id=actor.school_id,
            user_id=actor.user_id,
            storage_key=storage_key,
            checksum_sha256=checksum_sha256,
            requested_seconds=seconds,
            plan_code=plan_code,
            note_fp=hash_text(note or ""),
        )
    proof = {
        "id": proof_id,
        "user_id": actor.user_id,
        "school_id": actor.school_id,
        "proof_type": "screenshot",
        "storage_key": storage_key,
        "checksum_sha256": checksum_sha256,
        "requested_seconds": seconds,
        "requested_minutes": seconds // 60,
        "plan_code": plan_code,
        "note_fp": hash_text(note or ""),
        "status": "pending",
        "reviewed_by": None,
        "reviewed_at": None,
        "created_at": utc_now_iso(),
    }
    store.payment_proofs[proof_id] = proof
    return proof


def list_my_proofs(store: StateStore, actor: ActorContext) -> dict[str, Any]:
    if is_pg_enabled():
        proofs = persistence.list_proofs_for_user(actor.user_id)
    else:
        proofs = sorted(
            (p for p in store.payment_proofs.values() if p["user_id"] == actor.user_id),
            key=lambda p: (str(p.get("created_at") or ""), str(p.get("id") or "")),
            reverse=True,
        )
    return {
        "proofs": proofs,
        "balance_seconds": resolve_balance_seconds(actor.user_id, store),
    }


def list_all_proofs(store: StateStore) -> dict[str, Any]:
    if is_pg_enabled():
        proofs = persistence.list_proofs()
    else:
        proofs = sorted(
            store.payment_proofs.values(),
            key=lambda p: (str(p.get("created_at") or ""), str(p.get("id") or "")),
            reverse=True,
        )
    return {"proofs": proofs, "count": len(proofs)}


def verify_proof(
    store: StateStore,
    *,
    actor: ActorContext,
    proof_id: str,
    approved: bool,
    reject_reason: str,
) -> dict[str, Any]:
    if is_pg_enabled():
        return persistence.verify_proof(
            proof_id=proof_id,
            reviewed_by=actor.user_id,
            approved=approved,
            reject_reason=reject_reason,
        )
    # Memory backend: status claim + ledger credit happen inside one critical
    # section, mirroring the PG FOR UPDATE transaction — N concurrent verifies
    # of the same proof credit the ledger exactly once (Wave 5 M2 stress).
    with store.lock:
        proof = store.payment_proofs.get(proof_id)
        if not proof:
            raise ServiceError(404, "PROOF_NOT_FOUND")
        if proof["status"] != "pending":
            raise ServiceError(409, "PROOF_ALREADY_PROCESSED")
        proof["reviewed_by"] = actor.user_id
        proof["reviewed_at"] = utc_now_iso()
        if approved:
            proof["status"] = "approved"
            row = store.append_ledger(
                user_id=proof["user_id"],
                school_id=proof["school_id"],
                delta_seconds=int(proof["requested_seconds"]),
                event_type="manual_topup",
                ref_id=proof_id,
                idempotency_key=f"manual_topup:{proof_id}",
            )
            _audit_memory(
                store,
                school_id=proof["school_id"],
                actor_id=actor.user_id,
                action="payment_proof_approved",
                target_type="payment_proof",
                target_id=proof_id,
                detail={
                    "credited_seconds": int(proof["requested_seconds"]),
                    "event_type": "manual_topup",
                    "idempotency_key": f"manual_topup:{proof_id}",
                    "balance_after_seconds": row["balance_after_seconds"],
                },
            )
            return {
                "status": "approved",
                "proof_id": proof_id,
                "credited_seconds": int(proof["requested_seconds"]),
                "ledger_entry_id": row["id"],
                "new_balance_seconds": row["balance_after_seconds"],
                "reviewed_by": actor.user_id,
            }
        proof["status"] = "rejected"
        proof["reject_reason"] = reject_reason
        _audit_memory(
            store,
            school_id=proof["school_id"],
            actor_id=actor.user_id,
            action="payment_proof_rejected",
            target_type="payment_proof",
            target_id=proof_id,
            detail={"reason_fp": hash_text(reject_reason or "")},
        )
        return {
            "status": "rejected",
            "proof_id": proof_id,
            "reject_reason": reject_reason,
            "reviewed_by": actor.user_id,
        }


# ---------------------------------------------------------------------------
# School aggregates (M13)
# ---------------------------------------------------------------------------

def school_summary(store: StateStore) -> dict[str, dict[str, int]]:
    if is_pg_enabled():
        return persistence.school_summary()

    def bucket(school_id: str) -> dict[str, int]:
        return summary.setdefault(
            school_id,
            {
                "parent_count": 0,
                "session_count": 0,
                "billable_seconds": 0,
                "manual_topup_seconds": 0,
                "manual_topup_count": 0,
                "open_alert_count": 0,
            },
        )

    summary: dict[str, dict[str, int]] = {}
    for user in store.users.values():
        if user.get("role") != UserRole.PARENT.value:
            continue
        bucket(user["school_id"])["parent_count"] += 1
    for session in store.sessions.values():
        row = bucket(session["school_id"])
        row["session_count"] += 1
        row["billable_seconds"] += int(session.get("billable_seconds") or 0)
    for entry in store.minute_ledger:
        if entry.get("event_type") != "manual_topup":
            continue
        row = bucket(entry["school_id"])
        row["manual_topup_count"] += 1
        row["manual_topup_seconds"] += int(entry.get("delta_seconds") or 0)
    for alert in store.safety_alerts.values():
        if alert.get("status") == AlertStatus.OPEN.value:
            bucket(alert["school_id"])["open_alert_count"] += 1
    return summary
