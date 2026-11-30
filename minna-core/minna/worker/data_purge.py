"""Async physical data purge for withdrawn consent (Spec 02 M2 / Spec 07 Step 3).

``auth_consent.service.withdraw_consent`` deletes conversation rows inline and
leaves a ``deletion_requests`` row behind; this worker drains the *pending*
requests that other flows (batch import cleanup, retroactive withdrawal) leave
behind, so nothing waits on a human to forget.

Dual-mode, branching exactly once per call site on
``minna.db.session.is_pg_enabled()``:

- postgres -> physically DELETE ``chat_messages`` / ``chat_sessions`` /
  ``action_plans`` / ``session_reports`` / ``payment_proofs`` for the user,
  flip the request to ``purged`` and write one ``audit_logs`` row (row counts
  only, never content).
- memory   -> the same five buckets inside ``StateStore``.

Both branches also delete the user's stored payment-proof *files* via the
storage adapter (M2: withdrawing consent must clear the uploaded screenshots,
not just the metadata rows); the summary reports ``proof_files_removed``.

Idempotent by construction: each run only looks at ``status = 'pending'`` and
moves it forward exactly once, so re-running after a crash (or twice in a row)
never double-deletes and never re-audits a completed request. A failure on one
request leaves it ``pending`` for the next tick and never blocks the others.
"""
from __future__ import annotations

import logging
from typing import Any

from minna.db.adapters import get_storage
from minna.db.session import is_pg_enabled
from minna.domains.safety_admin import persistence
from minna.shared.store import default_store, new_id, utc_now_iso

logger = logging.getLogger("minna.worker.data_purge")

PURGE_TABLES = ("chat_messages", "chat_sessions", "action_plans", "session_reports", "payment_proofs")
MAX_ERROR_CHARS = 200


def _memory_proof_keys(store, user_id: str) -> list[str]:
    """Proof storage keys to delete, collected before the memory rows are popped."""
    return [
        proof["storage_key"]
        for proof in store.payment_proofs.values()
        if proof.get("user_id") == user_id and proof.get("storage_key")
    ]


def _remove_proof_files(storage_keys: list[str]) -> int:
    """Delete stored proof objects; a failing key logs and never aborts the purge."""
    removed = 0
    storage = get_storage()
    for key in storage_keys:
        try:
            if storage.remove(key):
                removed += 1
        except Exception as exc:  # noqa: BLE001 - one missing object must not stop the tick
            logger.warning("proof file removal failed reason=%s", str(exc)[:MAX_ERROR_CHARS])
    return removed


def _memory_pending(store=default_store) -> list[dict[str, Any]]:
    return [req for req in store.deletion_requests if req.get("status") == "pending"]


def _memory_purge_user(store, user_id: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    counts["chat_messages"] = len([m for m in store.chat_messages if m["user_id"] == user_id])
    store.chat_messages = [m for m in store.chat_messages if m["user_id"] != user_id]
    session_ids = [sid for sid, s in store.sessions.items() if s.get("user_id") == user_id]
    for sid in session_ids:
        store.sessions.pop(sid, None)
    counts["chat_sessions"] = len(session_ids)
    plan_ids = [pid for pid, p in store.action_plans.items() if p.get("user_id") == user_id]
    for pid in plan_ids:
        store.action_plans.pop(pid, None)
    counts["action_plans"] = len(plan_ids)
    report_ids = [rid for rid, r in store.session_reports.items() if r.get("user_id") == user_id]
    for rid in report_ids:
        store.session_reports.pop(rid, None)
    counts["session_reports"] = len(report_ids)
    proof_ids = [pid for pid, p in store.payment_proofs.items() if p.get("user_id") == user_id]
    for pid in proof_ids:
        store.payment_proofs.pop(pid, None)
    counts["payment_proofs"] = len(proof_ids)
    return counts


def _memory_complete(store, request: dict[str, Any], counts: dict[str, int]) -> None:
    request["status"] = "purged"
    request["completed_at"] = utc_now_iso()
    store.audit_logs.append(
        {
            "id": new_id("aud"),
            "school_id": request.get("school_id"),
            "actor_id": None,
            "action": "data_purge_completed",
            "target_type": "user",
            "target_id": request["user_id"],
            "detail": {"purged_rows": counts, "trigger": request.get("trigger") or "withdraw_consent"},
            "created_at": utc_now_iso(),
        }
    )


def process_pending_once(worker_id: str = "purge_worker", limit: int = 50) -> dict[str, Any]:
    """Purge every pending deletion request; returns a sanitized run summary.

    Content never appears in logs or the summary: only row counts and ids.
    """
    if not is_pg_enabled():
        processed: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []
        for request in _memory_pending()[: max(1, int(limit))]:
            try:
                proof_keys = _memory_proof_keys(default_store, request["user_id"])
                counts = _memory_purge_user(default_store, request["user_id"])
                _memory_complete(default_store, request, counts)
                processed.append(
                    {
                        "request_id": request["id"],
                        "purged_rows": counts,
                        "proof_files_removed": _remove_proof_files(proof_keys),
                    }
                )
            except Exception as exc:  # noqa: BLE001 - one bad request must not stop the tick
                logger.warning("data_purge failed request=%s reason=%s", request["id"], str(exc)[:120])
                failed.append({"request_id": request["id"], "error": str(exc)[:MAX_ERROR_CHARS]})
        return {"backend": "memory", "processed": processed, "failed": failed, "remaining": len(_memory_pending())}

    processed = []
    failed = []
    requests = persistence.fetch_pending_deletion_requests(limit=max(1, int(limit)))
    for request in requests:
        try:
            proof_keys = persistence.fetch_user_proof_keys(request["user_id"])
            counts = persistence.purge_user_rows(request["user_id"])
            persistence.mark_deletion_request_purged(
                request_id=request["id"],
                school_id=request.get("school_id"),
                user_id=request["user_id"],
                counts=counts,
            )
            processed.append(
                {
                    "request_id": request["id"],
                    "purged_rows": counts,
                    "proof_files_removed": _remove_proof_files(proof_keys),
                }
            )
        except Exception as exc:  # noqa: BLE001 - keep the tick moving, retry next run
            logger.warning("data_purge failed request=%s reason=%s", request["id"], str(exc)[:120])
            failed.append({"request_id": request["id"], "error": str(exc)[:MAX_ERROR_CHARS]})
    remaining = len(persistence.fetch_pending_deletion_requests(limit=max(1, int(limit))))
    return {"backend": "postgres", "processed": processed, "failed": failed, "remaining": remaining}


def pending_count() -> int:
    """Cheap probe for schedulers / health checks."""
    if not is_pg_enabled():
        return len(_memory_pending())
    return len(persistence.fetch_pending_deletion_requests(limit=1000))
