"""Persistence + rules for parent data requests (WP6.1 P4/G-13).

State machine (``deletion_requests`` rows with ``trigger='parent_request'``):

    submitted  --ops accept-->  accepted  --ops execute-->   purged  (delete;
                                                                 tombstone)
                                       --ops download-->     (export; stays
                                                              accepted)

C-3 (Task 10): acceptance is no longer the last gate and the purge worker no
longer consumes accepted parent requests. A named ops human must call
``POST /api/v1/admin/requests/{id}/execute`` with ``confirm: true`` —
:func:`execute_delete_request` hard-purges the conversation data, tombstones
the account (``users.status='deleted'``), revokes every token, queues the
upstream long-term-memory deletion and audits WHO executed. The old
auto-purge path (``fetch_accepted_delete_requests`` /
``pending_parent_delete_count`` / the worker's parent-request leg) is retired
with it.

The legacy consent-withdrawal pipeline (``trigger='withdraw_consent'``,
``status='pending'``) is untouched: consent withdrawal is a contractual
immediate-delete path and keeps flowing through the worker directly.

The export payload is structure only: account identity, consent history,
ledger/session counters — never dialogue text (the same contract as the
school summary: numbers and facts, no PII beyond the parent's own phone).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from minna.db.models import AuditLog
from minna.db.session import get_engine, get_session_factory
from minna.shared.store import new_id

logger = logging.getLogger(__name__)

REQUEST_TYPES = ("delete", "export")
OPEN_STATUSES = ("submitted", "accepted")  # an open request blocks a duplicate

MAX_ERROR_CHARS = 120


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else value


def _row_to_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "school_id": row["school_id"],
        "user_id": row["user_id"],
        "request_type": row["request_type"],
        "trigger": row["trigger"],
        "status": row["status"],
        "requested_at": _iso(row["requested_at"]),
        "completed_at": _iso(row["completed_at"]),
    }


# ---------------------------------------------------------------------------
# parent surface
# ---------------------------------------------------------------------------

def _has_open_request(session: Any, user_id: str, request_type: str) -> bool:
    """True when this parent already has an open (``submitted``/``accepted``)
    parent-request of the same type. Pure SELECT on the given session —
    extracted as its own step so tests can pause every caller right after the
    check and before the INSERT (D-F14-1 race window)."""
    return bool(
        session.execute(
            text(
                "SELECT id FROM deletion_requests WHERE user_id = :uid "
                "AND trigger = 'parent_request' AND request_type = :rtype "
                "AND status IN (:s1, :s2) LIMIT 1"
            ),
            {"uid": user_id, "rtype": request_type, "s1": "submitted", "s2": "accepted"},
        ).scalar()
    )


def submit_request(user_id: str, school_id: str, request_type: str) -> dict[str, Any] | None:
    """Create a ``submitted`` request; ``None`` when an open one already exists."""
    if request_type not in REQUEST_TYPES:
        raise ValueError(f"unsupported request_type: {request_type}")
    with get_session_factory()() as session:
        if _has_open_request(session, user_id, request_type):
            return None
        request_id = new_id("preq")
        try:
            session.execute(
                text(
                    "INSERT INTO deletion_requests "
                    "(id, school_id, user_id, trigger, status, request_type, requested_at) "
                    "VALUES (:id, :sid, :uid, 'parent_request', 'submitted', :rtype, :now)"
                ),
                {"id": request_id, "sid": school_id or "sz_pilot", "uid": user_id,
                 "rtype": request_type, "now": _utcnow()},
            )
            session.commit()
        except IntegrityError:
            # D-F14-1: a concurrent same-type submission slipped past the
            # open-check; the partial unique index (0012) rejected this row.
            # The loser answers 409 like any other duplicate.
            session.rollback()
            return None
    logger.info(
        "parent_request submitted request_hash=%s type=%s", request_id[:16], request_type
    )
    return get_request(request_id)


def list_my_requests(user_id: str, limit: int = 50) -> list[dict[str, Any]]:
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT id, school_id, user_id, trigger, status, request_type, "
                "requested_at, completed_at FROM deletion_requests "
                "WHERE user_id = :uid AND trigger = 'parent_request' "
                "ORDER BY requested_at DESC, id DESC LIMIT :limit"
            ),
            {"uid": user_id, "limit": max(1, int(limit))},
        ).mappings().all()
    return [_row_to_dict(row) for row in rows]


# ---------------------------------------------------------------------------
# ops surface
# ---------------------------------------------------------------------------

def list_requests(status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    """Ops worklist; optionally filtered by status (submitted first for triage)."""
    where = "WHERE trigger = 'parent_request'"
    params: dict[str, Any] = {"limit": max(1, int(limit))}
    if status:
        where += " AND status = :status"
        params["status"] = status
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT id, school_id, user_id, trigger, status, request_type, "
                "requested_at, completed_at FROM deletion_requests "
                f"{where} "
                "ORDER BY CASE status WHEN 'submitted' THEN 0 WHEN 'accepted' THEN 1 "
                "ELSE 2 END, requested_at, id LIMIT :limit"
            ),
            params,
        ).mappings().all()
    return [_row_to_dict(row) for row in rows]


def accept_request(request_id: str) -> dict[str, Any] | None:
    """``submitted`` -> ``accepted``; returns None when not submittable."""
    with get_session_factory()() as session:
        row = session.execute(
            text(
                "SELECT status, request_type FROM deletion_requests "
                "WHERE id = :rid AND trigger = 'parent_request' FOR UPDATE"
            ),
            {"rid": request_id},
        ).mappings().first()
        if not row or row["status"] != "submitted":
            return None
        session.execute(
            text(
                "UPDATE deletion_requests SET status = 'accepted' WHERE id = :rid"
            ),
            {"rid": request_id},
        )
        session.commit()
    return get_request(request_id)


def get_request(request_id: str) -> dict[str, Any] | None:
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                "SELECT id, school_id, user_id, trigger, status, request_type, "
                "requested_at, completed_at FROM deletion_requests WHERE id = :rid"
            ),
            {"rid": request_id},
        ).mappings().first()
    return _row_to_dict(row) if row else None


# ---------------------------------------------------------------------------
# export payload (structure only, never dialogue text)
# ---------------------------------------------------------------------------

def build_export_payload(request: dict[str, Any]) -> dict[str, Any]:
    """The parent's own structured record: identity, consent history, counters.

    Only valid once the request is ``accepted`` (ops has reviewed it); the
    conversation text is deliberately absent — it lives (and expires) under
    the retention policy, not in a parent-facing copy.
    """
    if request["status"] != "accepted":
        raise ValueError("export payload requires an accepted request")
    user_id = request["user_id"]
    with get_engine().connect() as conn:
        account = conn.execute(
            text(
                "SELECT id AS user_id, school_id, role, status, created_at FROM users "
                "WHERE id = :uid"
            ),
            {"uid": user_id},
        ).mappings().first()
        consents = conn.execute(
            text(
                "SELECT policy_version, action, created_at FROM consent_records "
                "WHERE user_id = :uid ORDER BY created_at, id"
            ),
            {"uid": user_id},
        ).mappings().all()
        ledger = conn.execute(
            text(
                "SELECT COALESCE(SUM(delta_seconds), 0) AS secs, count(*) AS n "
                "FROM minute_ledger WHERE user_id = :uid"
            ),
            {"uid": user_id},
        ).mappings().first()
        sessions = conn.execute(
            text(
                "SELECT count(*) AS n, COALESCE(SUM(billable_seconds), 0) AS secs "
                "FROM chat_sessions WHERE user_id = :uid"
            ),
            {"uid": user_id},
        ).mappings().first()

    return {
        "request_id": request["id"],
        "generated_at": _utcnow().isoformat(),
        "account": (
            {key: _iso(value) for key, value in dict(account).items()} if account else None
        ),
        "consent_history": [
            {
                "policy_version": row["policy_version"],
                "action": row["action"],
                "at": _iso(row["created_at"]),
            }
            for row in consents
        ],
        "minute_ledger": {
            "entries": int(ledger["n"]) if ledger else 0,
            "net_delta_seconds": int(ledger["secs"]) if ledger else 0,
        },
        "sessions": {
            "count": int(sessions["n"]) if sessions else 0,
            "billable_seconds": int(sessions["secs"]) if sessions else 0,
        },
        "note": "对话正文不出现在导出中；会话记录按保留策略到期自动清除。",
    }


# ---------------------------------------------------------------------------
# ops execution (C-3): the only road from accepted to purged
# ---------------------------------------------------------------------------

def execute_delete_request(request_id: str, *, actor_id: str) -> dict[str, Any]:
    """Execute an accepted parent delete request: hard purge + tombstone.

    The step order is fixed (plan C-3):

      1. ``SELECT … FOR UPDATE`` the request row and recheck
         ``status == 'accepted'`` — in the SAME transaction that commits step
         4, so the row lock makes a concurrent second execute block, then see
         ``purged`` and answer 409 (single-shot, retry-safe);
      2. queue the upstream long-term-memory deletions
         (:func:`memory_commit.service.enqueue_purge_jobs_for_user`) — BEFORE
         step 3, because it reads the user's ``chat_sessions``;
      3. collect the payment-proof storage keys, physically purge the user's
         conversation/plan/report/proof rows, then delete the stored files;
      4. still in the step-1 transaction: tombstone the account
         (``users.status='deleted'``, ``consent_version=NULL``), revoke every
         token (the watermark rides the same UPDATE —
         ``identity.revoke_all_user_tokens`` commits its own session and would
         break the single transaction), flip the request to ``purged`` +
         ``completed_at``, and write one audit row naming the executing ops;
         commit.

    Raises ``LookupError`` when the id is not a parent delete request and
    ``ValueError`` when its status is not ``accepted`` (the router maps them
    to 404 ``REQUEST_NOT_FOUND`` / 409 ``REQUEST_NOT_ACCEPTED``). Returns
    ``{"request": <row dict>, "purged_rows": counts, "proof_files_removed": n}``.
    """
    # Function-local imports: ``minna.worker.data_purge`` imports this module
    # at the top, so a top-level import back would close a cycle (and the
    # purge primitives are only needed on this one road).
    from minna.domains.memory_commit import service as memory_commit_service
    from minna.domains.safety_admin import persistence
    from minna.worker.data_purge import _remove_proof_files

    counts: dict[str, int] = {}
    proof_files_removed = 0
    with get_session_factory()() as session:
        row = session.execute(
            text(
                "SELECT id, school_id, user_id, trigger, request_type, status "
                "FROM deletion_requests WHERE id = :rid FOR UPDATE"
            ),
            {"rid": request_id},
        ).mappings().first()
        if (
            row is None
            or row["trigger"] != "parent_request"
            or row["request_type"] != "delete"
        ):
            raise LookupError("request is not a parent delete request")
        if row["status"] != "accepted":
            raise ValueError("only an accepted request can be executed")
        user_id = str(row["user_id"])
        school_id = row["school_id"]

        # 2. upstream deletions must be queued while chat_sessions still exist.
        memory_commit_service.enqueue_purge_jobs_for_user(
            user_id,
            school_id,
            reason_code=memory_commit_service.REASON_PARENT_REQUEST,
        )

        # 3. keys BEFORE the rows (the purge deletes payment_proofs), then the
        #    rows themselves, then the stored files.
        proof_keys = persistence.fetch_user_proof_keys(user_id)
        counts = persistence.purge_user_rows(user_id)
        proof_files_removed = _remove_proof_files(proof_keys)

        # 4. tombstone + revoke + purged + audit, committed together.
        session.execute(
            text(
                "UPDATE users SET status = 'deleted', consent_version = NULL, "
                "token_invalid_before = :now WHERE id = :uid"
            ),
            {"now": _utcnow(), "uid": user_id},
        )
        session.execute(
            text(
                "UPDATE deletion_requests SET status = 'purged', completed_at = :now "
                "WHERE id = :rid"
            ),
            {"now": _utcnow(), "rid": request_id},
        )
        session.add(
            AuditLog(
                id=new_id("aud"),
                school_id=school_id,
                actor_id=actor_id,
                action="data_purge_completed",
                target_type="user",
                target_id=user_id,
                detail={
                    "purged_rows": counts,
                    "trigger": "parent_request",
                    "confirmed": True,
                },
            )
        )
        session.commit()
    return {
        "request": get_request(request_id),
        "purged_rows": counts,
        "proof_files_removed": proof_files_removed,
    }
