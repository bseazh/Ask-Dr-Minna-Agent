"""PostgreSQL-backed implementation of Domain 6 (Spec 07).

Public functions delegate to ``safety_admin.persistence`` (real
``safety_alerts`` / ``payment_proofs`` / ``audit_logs`` / ``minute_ledger``
rows); the router stays transport-only. Phase 4 dropped the in-process backend.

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

from minna.domains.safety_admin import persistence
from minna.domains.safety_admin.persistence import ServiceError  # re-exported
from minna.shared.contracts import (
    EMERGENCY_COPY,
    ActorContext,
    AlertStatus,
    hash_text,
)
from minna.shared.ledger import resolve_balance_seconds
from minna.shared.store import StateStore, new_id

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
    return persistence.insert_alert(
        alert_id=alert_id,
        school_id=actor.school_id,
        user_id=actor.user_id,
        session_id=session_id,
        alert_type=reason,
        source="parent_trigger",
    )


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
    return persistence.insert_alert(
        alert_id=alert_id,
        school_id=school_id,
        user_id=user_id,
        session_id=session_id,
        alert_type=reason,
        source="brain_internal",
    )


def list_alerts(store: StateStore) -> list[dict[str, Any]]:
    return persistence.list_alerts()


def update_alert(
    store: StateStore,
    *,
    actor: ActorContext,
    alert_id: str,
    status: AlertStatus,
    handled_note: str,
) -> dict[str, Any]:
    status_value = status.value if isinstance(status, AlertStatus) else str(status)
    return persistence.update_alert(
        alert_id=alert_id,
        status=status_value,
        handled_by=actor.user_id,
        handled_note=handled_note,
    )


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


def list_my_proofs(store: StateStore, actor: ActorContext) -> dict[str, Any]:
    proofs = persistence.list_proofs_for_user(actor.user_id)
    return {
        "proofs": proofs,
        "balance_seconds": resolve_balance_seconds(actor.user_id, store),
    }


def list_all_proofs(store: StateStore) -> dict[str, Any]:
    proofs = persistence.list_proofs()
    return {"proofs": proofs, "count": len(proofs)}


def verify_proof(
    store: StateStore,
    *,
    actor: ActorContext,
    proof_id: str,
    approved: bool,
    reject_reason: str,
) -> dict[str, Any]:
    return persistence.verify_proof(
        proof_id=proof_id,
        reviewed_by=actor.user_id,
        approved=approved,
        reject_reason=reject_reason,
    )


# ---------------------------------------------------------------------------
# School aggregates (M13)
# ---------------------------------------------------------------------------

def school_summary(store: StateStore) -> dict[str, dict[str, int | bool]]:
    return persistence.school_summary()


def set_school_alert_threshold(school_id: str, threshold: int | None) -> bool:
    """WP6.1 (P11): per-school open-alert threshold; None resets to default."""
    return persistence.set_school_alert_threshold(school_id, threshold)
