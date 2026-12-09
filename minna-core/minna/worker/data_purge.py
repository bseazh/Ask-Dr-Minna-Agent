"""Async physical data purge for withdrawn consent (Spec 02 M2 / Spec 07 Step 3).

``auth_consent.service.withdraw_consent`` deletes conversation rows inline and
leaves a ``deletion_requests`` row behind; this worker drains the *pending*
requests that other flows (batch import cleanup, retroactive withdrawal) leave
behind, so nothing waits on a human to forget.

Each run physically DELETEs ``chat_messages`` / ``chat_sessions`` /
``action_plans`` / ``session_reports`` / ``payment_proofs`` for the user, flips
the request to ``purged`` and writes one ``audit_logs`` row (row counts only,
never content).

It also deletes the user's stored payment-proof *files* via the storage adapter
(M2: withdrawing consent must clear the uploaded screenshots, not just the
metadata rows); the summary reports ``proof_files_removed``.

Idempotent by construction: each run only looks at ``status = 'pending'`` and
moves it forward exactly once, so re-running after a crash (or twice in a row)
never double-deletes and never re-audits a completed request. A failure on one
request leaves it ``pending`` for the next tick and never blocks the others.
"""
from __future__ import annotations

import logging
from typing import Any

from minna.db.adapters import get_storage
from minna.domains.safety_admin import persistence

logger = logging.getLogger("minna.worker.data_purge")

PURGE_TABLES = ("chat_messages", "chat_sessions", "action_plans", "session_reports", "payment_proofs")
MAX_ERROR_CHARS = 200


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


def process_pending_once(worker_id: str = "purge_worker", limit: int = 50) -> dict[str, Any]:
    """Purge every pending deletion request; returns a sanitized run summary.

    Content never appears in logs or the summary: only row counts and ids.
    """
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
    return len(persistence.fetch_pending_deletion_requests(limit=1000))
