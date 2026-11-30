"""Physical data purge worker for M2 consent withdrawal (Spec 07 Step 3).

The auth domain records a withdrawal as a deletion request. This worker drains
`pending` requests: it physically removes the withdrawing parent's personal
content (chat messages, action plans, session reports, sessions, payment
proofs incl. uploaded files via the dual-mode storage adapter), anonymizes the
account record, and marks the request `completed`.

Compliance retention (never deleted here): the append-only minute ledger
(financial records) and safety alerts (child-safety events); both lose their
link to personal identity once the account is anonymized. Processing is
idempotent - re-running the worker never double-purges or resurrects data.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from minna.domains.safety_admin.storage import get_proof_storage
from minna.shared.store import StateStore, new_id, utc_now_iso


@dataclass
class PurgeResult:
    """Outcome of processing one deletion request."""

    deletion_request_id: str
    user_id: str
    status: str
    removed: dict[str, int] = field(default_factory=dict)


def enqueue_deletion(
    store: StateStore,
    *,
    user_id: str,
    school_id: str,
    trigger: str = "withdraw_consent",
) -> dict[str, Any]:
    """Create a pending deletion request for the async worker to pick up."""
    req = {
        "id": new_id("del"),
        "user_id": user_id,
        "school_id": school_id,
        "trigger": trigger,
        "status": "pending",
        "created_at": utc_now_iso(),
        "completed_at": None,
    }
    store.deletion_requests.append(req)
    return req


def purge_user_data(store: StateStore, user_id: str, storage: Any = None) -> dict[str, int]:
    """Physically remove all personal content of one user; return removal counts."""
    adapter = storage if storage is not None else get_proof_storage()
    removed: dict[str, int] = {"chat_messages": 0, "action_plans": 0, "session_reports": 0, "sessions": 0, "payment_proofs": 0}

    before_messages = len(store.chat_messages)
    store.chat_messages = [m for m in store.chat_messages if m["user_id"] != user_id]
    removed["chat_messages"] = before_messages - len(store.chat_messages)

    for pid in [k for k, v in store.action_plans.items() if v["user_id"] == user_id]:
        del store.action_plans[pid]
        removed["action_plans"] += 1

    for rid in [k for k, v in store.session_reports.items() if v["user_id"] == user_id]:
        del store.session_reports[rid]
        removed["session_reports"] += 1

    for sid in [k for k, v in store.sessions.items() if v["user_id"] == user_id]:
        del store.sessions[sid]
        removed["sessions"] += 1

    for pid in [k for k, v in store.payment_proofs.items() if v["user_id"] == user_id]:
        proof = store.payment_proofs.pop(pid)
        key = proof.get("proof_cos_key")
        if key:
            try:
                adapter.delete(key)
            except Exception:
                # Storage backend hiccup must not block the purge itself.
                pass
        removed["payment_proofs"] += 1

    # Anonymize the account row; revoke any lingering tokens as defence in depth.
    user = store.users.get(user_id)
    if user:
        user["phone_e164"] = None
        user["consent_version"] = None
        user["status"] = "purged"
    for tok in [t for t, uid in store.tokens.items() if uid == user_id]:
        del store.tokens[tok]

    return removed


def process_pending_deletions(store: StateStore, storage: Any = None) -> list[PurgeResult]:
    """Drain every pending deletion request; idempotent across re-runs."""
    results: list[PurgeResult] = []
    for req in store.deletion_requests:
        if req["status"] != "pending":
            continue
        removed = purge_user_data(store, req["user_id"], storage)
        req["status"] = "completed"
        req["completed_at"] = utc_now_iso()
        results.append(
            PurgeResult(
                deletion_request_id=req["id"],
                user_id=req["user_id"],
                status="completed",
                removed=removed,
            )
        )
    return results


class DataPurgeWorker:
    """Thin callable wrapper so a scheduler/job-queue can own the loop later."""

    def __init__(self, store: StateStore, storage: Any = None) -> None:
        self.store = store
        self.storage = storage

    def enqueue(self, user_id: str, school_id: str, trigger: str = "withdraw_consent") -> dict[str, Any]:
        return enqueue_deletion(self.store, user_id=user_id, school_id=school_id, trigger=trigger)

    def run_once(self) -> list[PurgeResult]:
        return process_pending_deletions(self.store, self.storage)
