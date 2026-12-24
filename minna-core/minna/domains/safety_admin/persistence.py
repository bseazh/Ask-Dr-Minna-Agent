"""PostgreSQL persistence for the safety & billing backoffice (Spec 07 Step 2).

Phase 4 made this the only backend; the service functions call straight in.

Tables: ``safety_alerts`` / ``payment_proofs`` / ``audit_logs`` /
``minute_ledger`` plus ``users`` / ``chat_sessions`` for the school aggregates.
Every column these tables use is declared on the ORM models and installed by
the Alembic migrations, so no runtime DDL happens here.

Redlines implemented here:
- ``delivery_status`` only moves to ``delivered`` (surfaced as
  ``delivery_confirmed = true``) when a real on-call operator claims the alert
  through ``update_alert``; the trigger and internal-report paths always write
  ``pending`` / ``false``.
- Approving a payment proof credits ``minute_ledger`` inside the *same*
  transaction that flips ``payment_proofs.status = approved``; the unique
  ``idempotency_key = manual_topup:<proof_id>`` makes a duplicate approve a 409
  that never writes a second ledger row.
- School summaries aggregate counts only: no phone numbers, no message text,
  no plan/report content.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError

from minna.db.models import AuditLog, ChatMessage, ChatSession, ActionPlan, MemoryCommitJob, MinuteLedger, ParentMemoryOffPeriod, ParentMemorySetting, PaymentProof, SessionMemory, SessionReport
from minna.db.session import get_engine, get_session_factory
from minna.shared.contracts import hash_text
from minna.shared.store import new_id


class ServiceError(Exception):
    """Domain error translated to an HTTP status/detail payload by the router."""

    def __init__(self, status_code: int, code: str, **extra: Any) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.payload: dict[str, Any] = {"code": code, **extra}


_DELIVERED = "delivered"
_PENDING = "pending"
_CONFIRMING_STATUSES = ("acknowledged", "resolved")

# WP6.1 (P11): default open-alert threshold when ``schools.alert_threshold``
# is NULL — the ops worklist highlights schools strictly above this count.
DEFAULT_ALERT_THRESHOLD = 3

_ALERT_COLUMNS = (
    "id, school_id, user_id, session_id, alert_type, status, delivery_status, "
    "source, acknowledged_by, handled_note, tier, created_at, acknowledged_at, resolved_at"
)

# WP6.2b (P7/Q-6): the three triage tiers. ``watch`` is reserved for future
# light-signal rules — the current system never emits it, and the on-call
# manual says "when unsure, treat as the higher band".
TIER_WATCH = "watch"
TIER_FOLLOWUP = "followup"
TIER_URGENT = "urgent"
TIERS = (TIER_WATCH, TIER_FOLLOWUP, TIER_URGENT)

# Reason codes that mean bodily safety → ``urgent`` regardless of source.
# Everything else reported by the guardrail is still ``urgent`` (the
# guardrail only opens for self-harm lines today); manual ``other`` is the
# one path that lands at ``followup``.
_URGENT_REASON_CODES = frozenset(
    {"self_harm_or_abuse", "child_at_risk", "medical_emergency", "weapons_or_violence"}
)


def tier_for(source: str, alert_type: str) -> str:
    """Q-6 triage: which band an alert lands in at creation time.

    Guardrail reports are always ``urgent`` (the brain only reports
    self-harm lines). Manual registrations take ``urgent`` for the four
    bodily-safety codes and ``followup`` for ``other``. ``watch`` is never
    auto-assigned today. This rule mirrors the backfill CASE in migration
    ``0008_alert_tiers_pilot_config`` — keep the pair in sync.
    """
    if source == "guardrail" or alert_type in _URGENT_REASON_CODES:
        return TIER_URGENT
    return TIER_FOLLOWUP


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: Any) -> str | None:
    """Normalise timestamptz values to the ISO strings the memory store uses."""
    return value.isoformat() if isinstance(value, datetime) else value


# ---------------------------------------------------------------------------
# safety_alerts
# ---------------------------------------------------------------------------

def alert_from_row(row: Any) -> dict[str, Any]:
    """Map a ``safety_alerts`` row onto the memory-store alert dict shape."""
    status = row["status"]
    confirmed = row["delivery_status"] == _DELIVERED
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "school_id": row["school_id"],
        "session_id": row["session_id"],
        "severity": "critical",
        "trigger_category": row["alert_type"],  # a reason code, never raw text
        "source": row["source"] or "parent_trigger",
        "status": status,
        "delivery_confirmed": bool(confirmed),
        "delivery_status": row["delivery_status"],
        "handled_by": row["acknowledged_by"],
        "handled_note": row["handled_note"] or "",
        # WP6.2b (P7): triage tier; legacy rows were backfilled by migration
        # 0008, so the value is always one of TIERS.
        "tier": row["tier"] or TIER_FOLLOWUP,
        "created_at": _iso(row["created_at"]),
        "acknowledged_at": _iso(row["acknowledged_at"]),
        "resolved_at": _iso(row["resolved_at"]),
    }


_ALERT_BY_ID = text(f"SELECT {_ALERT_COLUMNS} FROM safety_alerts WHERE id = :aid")


def insert_alert(
    *,
    alert_id: str,
    school_id: str,
    user_id: str,
    session_id: str | None,
    alert_type: str,
    source: str,
    actor_note: str = "",
) -> dict[str, Any]:
    """Create an open alert; delivery stays unconfirmed by construction.

    The triage tier (P7/Q-6) is decided here from ``source`` + ``alert_type``
    so every writer (guardrail endpoint, manual trigger) lands in the right
    band without having to know the rule.

    D-F18-4: while an alert for the same ``(session_id, alert_type)`` is
    unarchived (``open``/``acknowledged`` — the partial unique index
    ``uq_safety_alerts_open_session``, migration 0014), the repeat INSERT is
    a no-op and the EXISTING row is returned instead of a phantom new id —
    five 「想死」 in one session land as one row. Archiving (``resolved``)
    releases the slot, so a post-archive re-trigger really creates the next
    alert. Rows with ``session_id IS NULL`` never conflict (Postgres: NULLs
    are distinct) — the manual path keeps one alert per registration. Only a
    row that was actually created writes the ``alert_created`` audit entry.
    """
    tier = tier_for(source, alert_type)
    effective_id = alert_id
    with get_session_factory()() as session:
        result = session.execute(
            text(
                "INSERT INTO safety_alerts "
                "(id, school_id, user_id, session_id, alert_type, status, delivery_status, "
                "notified_channels, source, handled_note, tier) "
                "VALUES (:id, :school_id, :user_id, :session_id, :alert_type, 'open', 'pending', "
                "'{}'::jsonb, :source, :note, :tier) "
                "ON CONFLICT (session_id, alert_type) "
                "WHERE status IN ('open', 'acknowledged') DO NOTHING"
            ),
            {
                "id": alert_id,
                "school_id": school_id,
                "user_id": user_id,
                "session_id": session_id,
                "alert_type": alert_type,
                "source": source,
                "note": actor_note,
                "tier": tier,
            },
        )
        if (result.rowcount or 0) == 0:
            # The index rejected a repeat: answer with the live row.
            existing = session.execute(
                text(
                    "SELECT id FROM safety_alerts "
                    "WHERE session_id IS NOT DISTINCT FROM :session_id "
                    "AND alert_type = :alert_type AND status IN ('open', 'acknowledged') "
                    "ORDER BY created_at DESC, id DESC LIMIT 1"
                ),
                {"session_id": session_id, "alert_type": alert_type},
            ).scalar()
            effective_id = str(existing) if existing is not None else alert_id
        else:
            session.add(
                AuditLog(
                    id=new_id("aud"),
                    school_id=school_id,
                    actor_id=user_id,
                    action="alert_created",
                    target_type="safety_alert",
                    target_id=alert_id,
                    detail={"source": source, "reason_code": alert_type},
                )
            )
        session.commit()
    return fetch_alert(effective_id) or {}


def fetch_alert(alert_id: str) -> dict[str, Any] | None:
    with get_engine().connect() as conn:
        row = conn.execute(_ALERT_BY_ID, {"aid": alert_id}).mappings().first()
    return alert_from_row(row) if row is not None else None


def list_alerts() -> list[dict[str, Any]]:
    """Urgent tier on top (Q-6), newest first within each band."""
    stmt = text(
        f"SELECT {_ALERT_COLUMNS} FROM safety_alerts "
        "ORDER BY (tier = :urgent) DESC, created_at DESC, id DESC LIMIT 500"
    )
    with get_engine().connect() as conn:
        rows = conn.execute(stmt, {"urgent": TIER_URGENT}).mappings().all()
    return [alert_from_row(row) for row in rows]


def update_alert(
    *,
    alert_id: str,
    status: str,
    handled_by: str,
    handled_note: str,
) -> dict[str, Any]:
    """Claim (acknowledged) or archive (resolved) an alert, then audit it.

    ``delivery_confirmed`` flips to true *only* here: a human operator has
    actually picked the incident up, so the parent-facing badge becomes honest.
    """
    now = utcnow()
    confirmed = status in _CONFIRMING_STATUSES
    with get_session_factory()() as session:
        current = session.execute(
            text(
                "SELECT school_id, acknowledged_at, resolved_at, acknowledged_by FROM safety_alerts "
                "WHERE id = :aid FOR UPDATE"
            ),
            {"aid": alert_id},
        ).mappings().first()
        if current is None:
            raise ServiceError(404, "ALERT_NOT_FOUND")
        acknowledged_at = (
            now if status == "acknowledged" else (current["acknowledged_at"] if confirmed else None)
        )
        resolved_at = now if status == "resolved" else None
        claimer = handled_by if confirmed else None
        session.execute(
            text(
                "UPDATE safety_alerts SET status = :status, delivery_status = :delivery, "
                "acknowledged_by = :claimer, handled_note = :note, "
                "acknowledged_at = :ack_at, resolved_at = :res_at WHERE id = :aid"
            ),
            {
                "status": status,
                "delivery": _DELIVERED if confirmed else _PENDING,
                "claimer": claimer,
                "note": handled_note,
                "ack_at": acknowledged_at,
                "res_at": resolved_at,
                "aid": alert_id,
            },
        )
        session.add(
            AuditLog(
                id=new_id("aud"),
                school_id=current["school_id"],
                actor_id=handled_by,
                action=f"alert_{status}",
                target_type="safety_alert",
                target_id=alert_id,
                detail={"note_fp": hash_text(handled_note or "")},
            )
        )
        session.commit()
    updated = fetch_alert(alert_id)
    if updated is None:  # pragma: no cover - row locked and verified above
        raise ServiceError(404, "ALERT_NOT_FOUND")
    return updated


# ---------------------------------------------------------------------------
# payment_proofs
# ---------------------------------------------------------------------------

def proof_from_row(row: Any) -> dict[str, Any]:
    """Map a ``payment_proofs`` row onto the memory-store proof dict shape."""
    seconds = int(row["declared_seconds"] or 0)
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "school_id": row["school_id"],
        "proof_type": row["proof_type"],
        "storage_key": row["storage_key"],
        "checksum_sha256": row["checksum_sha256"] or "",
        "requested_seconds": seconds,
        "requested_minutes": seconds // 60,
        "plan_code": row["plan_code"],
        "note_fp": row["note_fp"] or "",
        "status": row["status"],
        "reviewed_by": row["reviewed_by"],
        "reviewed_at": _iso(row["reviewed_at"]),
        "created_at": _iso(row["created_at"]),
    }


_PROOF_COLUMNS = (
    "id, school_id, user_id, plan_code, proof_type, storage_key, checksum_sha256, "
    "declared_seconds, note_fp, status, reviewed_by, created_at, reviewed_at"
)
_PROOF_SELECT = text(f"SELECT {_PROOF_COLUMNS} FROM payment_proofs")


def insert_proof(
    *,
    proof_id: str,
    school_id: str,
    user_id: str,
    storage_key: str,
    checksum_sha256: str,
    requested_seconds: int,
    plan_code: str | None,
    note_fp: str,
) -> dict[str, Any]:
    with get_session_factory()() as session:
        session.execute(
            text(
                "INSERT INTO payment_proofs "
                "(id, school_id, user_id, plan_code, proof_type, storage_key, checksum_sha256, "
                "declared_seconds, note_fp, status) "
                "VALUES (:id, :school_id, :user_id, :plan_code, 'screenshot', :storage_key, "
                ":checksum, :seconds, :note_fp, 'pending')"
            ),
            {
                "id": proof_id,
                "school_id": school_id,
                "user_id": user_id,
                "plan_code": plan_code,
                "storage_key": storage_key,
                "checksum": checksum_sha256,
                "seconds": requested_seconds,
                "note_fp": note_fp,
            },
        )
        session.commit()
    return fetch_proof(proof_id) or {}


def fetch_proof(proof_id: str) -> dict[str, Any] | None:
    with get_engine().connect() as conn:
        row = conn.execute(
            text(f"{_PROOF_SELECT} WHERE id = :pid"),
            {"pid": proof_id},
        ).mappings().first()
    return proof_from_row(row) if row is not None else None


def list_proofs_for_user(user_id: str, limit: int = 200) -> list[dict[str, Any]]:
    stmt = text(
        f"{_PROOF_SELECT} WHERE user_id = :uid ORDER BY created_at DESC, id DESC LIMIT {int(limit)}"
    )
    with get_engine().connect() as conn:
        rows = conn.execute(stmt, {"uid": user_id}).mappings().all()
    return [proof_from_row(row) for row in rows]


def list_proofs(limit: int = 500) -> list[dict[str, Any]]:
    """Ops billing desk: every submitted proof, newest first."""
    stmt = text(f"{_PROOF_SELECT} ORDER BY created_at DESC, id DESC LIMIT {int(limit)}")
    with get_engine().connect() as conn:
        rows = conn.execute(stmt).mappings().all()
    return [proof_from_row(row) for row in rows]


def verify_proof(
    *,
    proof_id: str,
    reviewed_by: str,
    approved: bool,
    reject_reason: str = "",
) -> dict[str, Any]:
    """Approve (atomic credit) or reject a proof; duplicates are a 409.

    The approve path holds ``FOR UPDATE`` on the proof row, appends the
    ``manual_topup`` ledger line with the balance re-read in the same
    transaction, flips the proof to ``approved`` and writes one audit row, all
    committed together. A concurrent second approve either sees a non-pending
    status or loses the unique ``idempotency_key`` race — both are a 409 and
    neither writes a second ledger row.
    """
    now = utcnow()
    idempotency_key = f"manual_topup:{proof_id}"
    with get_session_factory()() as session:
        row = session.execute(
            text(
                "SELECT id, school_id, user_id, declared_seconds, status FROM payment_proofs "
                "WHERE id = :pid FOR UPDATE"
            ),
            {"pid": proof_id},
        ).mappings().first()
        if row is None:
            raise ServiceError(404, "PROOF_NOT_FOUND")
        if row["status"] != "pending":
            raise ServiceError(409, "PROOF_ALREADY_PROCESSED")

        if approved:
            credited = int(row["declared_seconds"] or 0)
            base = session.execute(
                text(
                    "SELECT balance_after_seconds FROM minute_ledger WHERE user_id = :uid "
                    "ORDER BY created_at DESC, id DESC LIMIT 1"
                ),
                {"uid": row["user_id"]},
            ).scalar_one_or_none()
            new_balance = int(base or 0) + credited
            ledger_id = new_id("ldg")
            session.add(
                MinuteLedger(
                    id=ledger_id,
                    school_id=row["school_id"],
                    user_id=row["user_id"],
                    delta_seconds=credited,
                    balance_after_seconds=new_balance,
                    event_type="manual_topup",
                    ref_id=proof_id,
                    idempotency_key=idempotency_key,
                )
            )
            session.execute(
                text(
                    "UPDATE payment_proofs SET status = 'approved', reviewed_by = :by, "
                    "reviewed_at = :now WHERE id = :pid"
                ),
                {"by": reviewed_by, "now": now, "pid": proof_id},
            )
            session.add(
                AuditLog(
                    id=new_id("aud"),
                    school_id=row["school_id"],
                    actor_id=reviewed_by,
                    action="payment_proof_approved",
                    target_type="payment_proof",
                    target_id=proof_id,
                    detail={
                        "credited_seconds": credited,
                        "event_type": "manual_topup",
                        "idempotency_key": idempotency_key,
                        "balance_after_seconds": new_balance,
                    },
                )
            )
            try:
                session.commit()
            except IntegrityError:
                # A concurrent ops seat verified the same proof first.
                session.rollback()
                raise ServiceError(409, "PROOF_ALREADY_PROCESSED") from None
            return {
                "status": "approved",
                "proof_id": proof_id,
                "credited_seconds": credited,
                "ledger_entry_id": ledger_id,
                "new_balance_seconds": new_balance,
                "reviewed_by": reviewed_by,
            }

        session.execute(
            text(
                "UPDATE payment_proofs SET status = 'rejected', reviewed_by = :by, "
                "reviewed_at = :now WHERE id = :pid"
            ),
            {"by": reviewed_by, "now": now, "pid": proof_id},
        )
        session.add(
            AuditLog(
                id=new_id("aud"),
                school_id=row["school_id"],
                actor_id=reviewed_by,
                action="payment_proof_rejected",
                target_type="payment_proof",
                target_id=proof_id,
                detail={"reason_fp": hash_text(reject_reason or "")},
            )
        )
        session.commit()
        return {
            "status": "rejected",
            "proof_id": proof_id,
            "reject_reason": reject_reason,
            "reviewed_by": reviewed_by,
        }


# ---------------------------------------------------------------------------
# school aggregates (M13, numbers only)
# ---------------------------------------------------------------------------

def school_summary() -> dict[str, dict[str, int | bool]]:
    """Aggregate per-school counters straight from the real tables.

    WP6.1 (P11): each bucket also carries the school's open-alert threshold
    (``alert_threshold``; NULL column -> ``DEFAULT_ALERT_THRESHOLD``) and the
    derived ``over_threshold`` flag on ``open_alert_count``. Display/worklist
    only — nothing in the engine gates on these numbers.
    """
    with get_engine().connect() as conn:
        parents = conn.execute(
            text("SELECT school_id, count(*) AS n FROM users WHERE role = 'parent' GROUP BY school_id")
        ).all()
        sessions = conn.execute(
            text(
                "SELECT school_id, count(*) AS n, COALESCE(SUM(billable_seconds), 0) AS secs "
                "FROM chat_sessions GROUP BY school_id"
            )
        ).all()
        topups = conn.execute(
            text(
                "SELECT school_id, count(*) AS n, COALESCE(SUM(delta_seconds), 0) AS secs "
                "FROM minute_ledger WHERE event_type = 'manual_topup' GROUP BY school_id"
            )
        ).all()
        open_alerts = conn.execute(
            text("SELECT school_id, count(*) AS n FROM safety_alerts WHERE status = 'open' GROUP BY school_id")
        ).all()
        thresholds = conn.execute(text("SELECT id, alert_threshold FROM schools")).all()

    summary: dict[str, dict[str, int]] = {}

    def bucket(school_id: Any) -> dict[str, int | bool]:
        return summary.setdefault(
            str(school_id),
            {
                "parent_count": 0,
                "session_count": 0,
                "billable_seconds": 0,
                "manual_topup_seconds": 0,
                "manual_topup_count": 0,
                "open_alert_count": 0,
                "alert_threshold": DEFAULT_ALERT_THRESHOLD,
                "over_threshold": False,
            },
        )

    threshold_map = {
        str(school_id): int(threshold) if threshold is not None else DEFAULT_ALERT_THRESHOLD
        for school_id, threshold in thresholds
    }
    for school_id, n in parents:
        bucket(school_id)["parent_count"] = int(n)
    for school_id, n, secs in sessions:
        row = bucket(school_id)
        row["session_count"] = int(n)
        row["billable_seconds"] = int(secs)
    for school_id, n, secs in topups:
        row = bucket(school_id)
        row["manual_topup_count"] = int(n)
        row["manual_topup_seconds"] = int(secs)
    for school_id, n in open_alerts:
        bucket(school_id)["open_alert_count"] = int(n)
    for school_id, row in summary.items():
        row["alert_threshold"] = threshold_map.get(school_id, DEFAULT_ALERT_THRESHOLD)
        row["over_threshold"] = bool(
            int(row["open_alert_count"]) > int(row["alert_threshold"])
        )
    return summary


def set_school_alert_threshold(school_id: str, threshold: int | None) -> bool:
    """Write the per-school open-alert threshold (NULL = back to the default).

    Returns False when the school row does not exist (caller maps to 404).
    """
    with get_session_factory()() as session:
        updated = session.execute(
            text("UPDATE schools SET alert_threshold = :thr WHERE id = :sid"),
            {"thr": threshold, "sid": school_id},
        ).rowcount
        session.commit()
    return bool(updated)


# ---------------------------------------------------------------------------
# pilot configuration (WP6.2b / P6, Q-5)
# ---------------------------------------------------------------------------

_PILOT_COLUMNS = (
    "id, name, pilot_started_at, pilot_ends_at, member_cap, paused"
)


def _pilot_from_row(row: Any, parent_count: int) -> dict[str, Any]:
    return {
        "school_id": str(row["id"]),
        "school_name": str(row["name"] or ""),
        "pilot_started_at": row["pilot_started_at"].isoformat() if row["pilot_started_at"] else None,
        "pilot_ends_at": row["pilot_ends_at"].isoformat() if row["pilot_ends_at"] else None,
        "member_cap": int(row["member_cap"]) if row["member_cap"] is not None else None,
        "paused": bool(row["paused"]),
        "parent_count": parent_count,
    }


def fetch_school_pilot(school_id: str) -> dict[str, Any] | None:
    """One school's pilot config + current parent headcount; None if unknown."""
    with get_engine().connect() as conn:
        row = conn.execute(
            text(f"SELECT {_PILOT_COLUMNS} FROM schools WHERE id = :sid"),
            {"sid": school_id},
        ).mappings().first()
        if row is None:
            return None
        parents = int(
            conn.execute(
                text("SELECT count(*) FROM users WHERE school_id = :sid AND role = 'parent'"),
                {"sid": school_id},
            ).scalar_one()
        )
    return _pilot_from_row(row, parents)


def update_school_pilot(
    school_id: str,
    *,
    pilot_started_at: str | None,
    pilot_ends_at: str | None,
    member_cap: int | None,
    paused: bool,
) -> bool:
    """Full-column UPDATE of the pilot config. Since F19 D-F19-4 the router
    merges the (possibly partial) PUT with the stored values first, so all
    four arguments here are the *effective* values to write — date strings
    arrive pre-validated (ISO ``YYYY-MM-DD``) and the router enforces Q-5's
    "start and end required" on the merged pair. Returns False if school
    unknown."""
    with get_session_factory()() as session:
        updated = session.execute(
            text(
                "UPDATE schools SET pilot_started_at = :started, pilot_ends_at = :ends, "
                "member_cap = :cap, paused = :paused WHERE id = :sid"
            ),
            {
                "started": pilot_started_at,
                "ends": pilot_ends_at,
                "cap": member_cap,
                "paused": paused,
                "sid": school_id,
            },
        ).rowcount
        session.commit()
    return bool(updated)


def school_parent_count(school_id: str) -> int:
    """Live parent-account headcount for the P6 member cap."""
    with get_engine().connect() as conn:
        return int(
            conn.execute(
                text("SELECT count(*) FROM users WHERE school_id = :sid AND role = 'parent'"),
                {"sid": school_id},
            ).scalar_one()
        )


def _pilot_today() -> Any:
    """The pilot gate's "today" — the SCHOOL's calendar date, fixed UTC+8.

    D-F19-2 (RT3): both pilot schools (Shenzhen / Macau) live at +8, so
    between UTC 16:00–24:00 the plain UTC date is still "yesterday" in
    school terms and the gate would mis-date the window by a full day
    (a window ending "today" in Shenzhen was treated as already over).
    Fixed offset, no column (RT3); a per-school zone is future work if a
    non-+8 school ever joins. Reads the module-level ``utcnow()`` so tests
    can pin the instant.
    """
    return (utcnow() + timedelta(hours=8)).date()


def pilot_admission_error(school_id: str, *, today: Any = None) -> str | None:
    """P6 gate: why a NEW session may not start, or None when admitted.

    Q-5: paused or past-the-end schools cannot start NEW conversations;
    anything already in flight is untouched (this gate only runs at admit /
    queue-promotion time). An unconfigured school (NULL dates, not paused)
    is never gated — backwards compatible with every school that existed
    before the pilot config UI. Date-level granularity: ``today`` defaults
    to the school's UTC+8 date (D-F19-2, via ``_pilot_today``).
    """
    if today is None:
        today = _pilot_today()
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                "SELECT paused, pilot_started_at, pilot_ends_at FROM schools WHERE id = :sid"
            ),
            {"sid": school_id},
        ).first()
    if row is None:
        return None  # unknown school rows keep the legacy open behaviour
    paused, started, ends = row[0], row[1], row[2]
    if bool(paused):
        return "PILOT_PAUSED"
    if ends is not None and today > ends:
        return "PILOT_ENDED"
    if started is not None and today < started:
        return "PILOT_NOT_STARTED"
    return None


# ---------------------------------------------------------------------------
# deletion purge primitives (consumed by minna.worker.data_purge)
# ---------------------------------------------------------------------------

def fetch_pending_deletion_requests(limit: int = 50) -> list[dict[str, Any]]:
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT id, school_id, user_id, trigger, requested_at FROM deletion_requests "
                "WHERE status = 'pending' ORDER BY requested_at, id LIMIT :limit"
            ),
            {"limit": int(limit)},
        ).mappings().all()
    return [
        {
            "id": row["id"],
            "school_id": row["school_id"],
            "user_id": row["user_id"],
            "trigger": row["trigger"],
            "requested_at": _iso(row["requested_at"]),
        }
        for row in rows
    ]


def fetch_user_proof_keys(user_id: str) -> list[str]:
    """Storage keys of the user's payment proofs, collected BEFORE the purge.

    The purge worker deletes the underlying files after the rows are gone, so
    the keys must be read first (M2: withdrawing consent clears stored proof
    files too, not just the metadata rows).
    """
    with get_engine().connect() as conn:
        rows = conn.execute(
            text("SELECT storage_key FROM payment_proofs WHERE user_id = :uid AND storage_key IS NOT NULL"),
            {"uid": user_id},
        ).all()
    return [row[0] for row in rows]


def purge_user_rows(user_id: str) -> dict[str, int]:
    """Physically DELETE the user's conversation / plan / report / proof rows.

    ``chat_messages`` goes first because it carries the only FK onto
    ``chat_sessions``; everything else is independent. One transaction so a
    half-purged user can never be observed. Proof *files* are removed by the
    worker via ``fetch_user_proof_keys`` (keys must be read before this runs).

    Phase 2: the OpenViking commit-state rows go too (they reference the
    user's chat_sessions). ``kind='purge'`` rows are all kept — pending ones
    ARE the deferred upstream-deletion queue (Spec N-6) and the finished ones
    stay as the only record that the upstream copies really were deleted.
    F11 (D-F11-1): the parent's switch-off periods go with them.
    """
    counts: dict[str, int] = {}
    with get_session_factory()() as session:
        counts["chat_messages"] = int(
            session.execute(delete(ChatMessage).where(ChatMessage.user_id == user_id)).rowcount or 0
        )
        # Phase 5 (FR-023): the durable dialogue memory goes with the archive.
        # session_memory carries no user_id (one row per conversation), so it
        # is deleted through the user's chat_sessions ids — before the
        # sessions themselves (FK order).
        counts["session_memory"] = int(
            session.execute(
                delete(SessionMemory).where(
                    SessionMemory.session_id.in_(
                        select(ChatSession.id).where(ChatSession.user_id == user_id)
                    )
                )
            ).rowcount
            or 0
        )
        counts["chat_sessions"] = int(
            session.execute(delete(ChatSession).where(ChatSession.user_id == user_id)).rowcount or 0
        )
        # Phase 2 (Spec D-6/N-6): commit-state rows + the per-parent memory
        # switch die with the user; pending kind='purge' jobs stay queued so
        # the deferred OpenViking deletion is still retried.
        counts["memory_commit_jobs"] = int(
            session.execute(
                delete(MemoryCommitJob).where(
                    MemoryCommitJob.user_id == user_id,
                    MemoryCommitJob.kind != "purge",
                )
            ).rowcount or 0
        )
        counts["parent_memory_settings"] = int(
            session.execute(
                delete(ParentMemorySetting).where(ParentMemorySetting.user_id == user_id)
            ).rowcount or 0
        )
        counts["action_plans"] = int(
            session.execute(delete(ActionPlan).where(ActionPlan.user_id == user_id)).rowcount or 0
        )
        counts["session_reports"] = int(
            session.execute(delete(SessionReport).where(SessionReport.user_id == user_id)).rowcount or 0
        )
        counts["payment_proofs"] = int(
            session.execute(delete(PaymentProof).where(PaymentProof.user_id == user_id)).rowcount or 0
        )
        # F11 (D-F11-1): the parent's switch-off periods die with the parent
        # (FK -> users). Timestamps and ids only, but they are still the
        # parent's record.
        counts["parent_memory_off_periods"] = int(
            session.execute(
                delete(ParentMemoryOffPeriod).where(ParentMemoryOffPeriod.user_id == user_id)
            ).rowcount or 0
        )
        session.commit()
    return counts


def mark_deletion_request_purged(
    *,
    request_id: str,
    school_id: str | None,
    user_id: str,
    counts: dict[str, int],
) -> None:
    """Flip the request to ``purged`` and audit it (row counts only, no content)."""
    with get_session_factory()() as session:
        session.execute(
            text(
                "UPDATE deletion_requests SET status = 'purged', completed_at = :now "
                "WHERE id = :rid"
            ),
            {"now": utcnow(), "rid": request_id},
        )
        session.add(
            AuditLog(
                id=new_id("aud"),
                school_id=school_id,
                actor_id=None,
                action="data_purge_completed",
                target_type="user",
                target_id=user_id,
                detail={"purged_rows": counts, "trigger": "withdraw_consent"},
            )
        )
        session.commit()
