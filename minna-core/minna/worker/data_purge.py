"""Async physical data purge for withdrawn consent (Spec 02 M2 / Spec 07 Step 3).

``auth_consent.service.withdraw_consent`` deletes conversation rows inline and
leaves a ``deletion_requests`` row behind; this worker drains the *pending*
requests that other flows (batch import cleanup, retroactive withdrawal) leave
behind, so nothing waits on a human to forget.

C-3 (Task 10): the parent-submitted delete pipeline is NO LONGER drained here.
An accepted parent request waits for a named ops human to call
``POST /api/v1/admin/requests/{id}/execute`` with a second confirmation — that
road hard-purges, tombstones the account (``users.status='deleted'``), revokes
tokens, queues the upstream memory deletion and audits the executor (see
``parent_requests.service.execute_delete_request``). The old
``fetch_accepted_delete_requests`` / ``pending_parent_delete_count`` queue
legs were retired with it; this worker keeps only the legacy
``trigger='withdraw_consent'`` pending queue, untouched.

Each run physically DELETEs ``session_memory`` / ``chat_messages`` /
``chat_sessions`` / ``action_plans`` / ``session_reports`` / ``payment_proofs``
for the user (Phase 5 / FR-023: the durable dialogue memory goes with the
archive), flips the request to ``purged`` and writes one ``audit_logs`` row
(row counts only, never content).

It also deletes the user's stored payment-proof *files* via the storage adapter
(M2: withdrawing consent must clear the uploaded screenshots, not just the
metadata rows); the summary reports ``proof_files_removed``.

Phase 5 (FR-022 / D-11): every tick also sweeps the retention windows —
expired ``session_memory`` rows and conversation-archive turns past the 90-day
retention (``session_center.service.purge_expired_records``).

C-1 (milestone one): every tick also applies the registration-anniversary
period top-up (``sessions_ledger.persistence.sweep_registration_period_grants``,
oldest 200 parents per beat) so parents who never log in still see their
monthly reset on the catalog home.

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
from minna.domains.session_center import service as session_center
from minna.domains.sessions_ledger import persistence as sessions_ledger_pg

logger = logging.getLogger("minna.worker.data_purge")

# FK order: session_memory and chat_messages both reference chat_sessions,
# so they go first. Phase 5 added session_memory (FR-023). Phase 2 added the
# OpenViking commit-state tables: memory_commit_jobs carries NO foreign keys
# on purpose (a kind='purge' job must outlive the conversation and user rows
# it points at), and parent_memory_settings references users. Both tables are
# listed below, but their deletes keep the kind='purge' rows (see
# ``persistence.purge_user_rows``): pending ones ARE the deferred
# upstream-deletion queue (Spec N-6) and finished ones stay as the only record
# that the upstream copies really were deleted.
# F11 (D-F11-1): ``parent_memory_off_periods`` (FK -> users) goes with them.
PURGE_TABLES = (
    "session_memory",
    "memory_commit_jobs",
    "parent_memory_settings",
    "chat_messages",
    "chat_sessions",
    "action_plans",
    "session_reports",
    "payment_proofs",
    "parent_memory_off_periods",
)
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
    Every tick also sweeps the retention windows (expired dialogue memory +
    archive turns past 90 days, FR-022); a sweep failure never blocks the
    withdrawal drain.

    C-3 (Task 10): only the legacy ``trigger='withdraw_consent'`` pending
    queue is drained here. Parent-submitted requests are NEVER touched by
    this worker — not the ``submitted`` ones (G-13) and, since the C-3
    retirement, not the ``accepted`` ones either: those wait for a named ops
    human to execute the delete with a second confirmation.
    """
    processed = []
    failed = []
    retention: dict[str, int] = {}
    try:
        retention = session_center.purge_expired_records()
    except Exception as exc:  # noqa: BLE001 - retention sweep must not block the drain
        logger.warning("retention purge failed reason=%s", str(exc)[:MAX_ERROR_CHARS])
    # C-1: the registration-period top-up rides this beat too — parents who
    # never call any endpoint still get their monthly reset (the display path
    # reads the ledger's last row). Failure-isolated like every other sweep:
    # one parent failing is skipped inside the sweep, and a sweep failure never
    # blocks the withdrawal drain.
    period_grants = 0
    try:
        period_grants = sessions_ledger_pg.sweep_registration_period_grants()
    except Exception as exc:  # noqa: BLE001 - grant sweep must not block the drain
        logger.warning("period grant sweep failed reason=%s", str(exc)[:MAX_ERROR_CHARS])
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
    return {
        "backend": "postgres",
        "processed": processed,
        "failed": failed,
        "remaining": remaining,
        "retention_purge": retention,
        "period_grants": period_grants,
    }


def pending_count() -> int:
    """Cheap probe for schedulers / health checks."""
    return len(persistence.fetch_pending_deletion_requests(limit=1000))
