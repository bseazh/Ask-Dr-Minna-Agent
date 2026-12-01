"""Dual-mode repository for action plans & session reports (Spec 06 Step 2).

Same seam as ``knowledge/service.py`` and ``sessions_ledger/persistence.py``:
every function branches on ``minna.db.session.is_pg_enabled()`` at call time so
routers and the worker never hold backend-specific state, and the Wave 0
memory-mode ``StateStore`` behaviour stays untouched.

- memory mode   -> ``default_store.action_plans`` / ``session_reports`` dicts
- postgres mode -> ``action_plans`` / ``session_reports`` ORM rows

Report shape: the structured summary lives in the row's ``content`` column as
JSON (``core_concern`` / ``empathy_affirmation`` / ``next_step_try`` /
``style_reasons`` / ``summary_zh``); the relational columns keep the two-state
``report_status`` (``pending`` / ``ready``, plus ``failed`` as the terminal
fallback) and the ``style_check_passed`` boolean. Memory mode keeps the same
dict shape so both backends satisfy one contract.

Privacy redline: only sanitized summary text is persisted here; raw transcript
content never lands in ``session_reports`` (see ``worker/report_gen.py``).
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select

from minna.db.models import ActionPlan, ChatMessage, SessionReport
from minna.db.session import get_session_factory, is_pg_enabled
from minna.shared.store import default_store, new_id, utc_now_iso

PLAN_STATUS_ACTIVE = "active"
PLAN_STATUS_DELETED = "deleted"

REPORT_PENDING = "pending"
REPORT_READY = "ready"
REPORT_FAILED = "failed"

TITLE_MAX_CHARS = 120

_PLAN_COLUMNS = (
    "id",
    "school_id",
    "user_id",
    "session_id",
    "title",
    "detail",
    "opt_in_confirmed",
    "status",
    "created_at",
    "updated_at",
)

_STRUCTURED_REPORT_KEYS = (
    "summary_zh",
    "core_concern",
    "empathy_affirmation",
    "next_step_try",
    "style_reasons",
    "failure_reason",
)


# ---------------------------------------------------------------------------
# Action plans (M7: written ONLY after an explicit opt-in)
# ---------------------------------------------------------------------------


def _plan_dict(row: ActionPlan) -> dict[str, Any]:
    return {col: getattr(row, col) for col in _PLAN_COLUMNS}


def create_plan(
    *,
    user_id: str,
    school_id: str,
    session_id: str,
    title: str,
    detail: str,
) -> dict[str, Any]:
    """Insert one opt-in-confirmed plan on the active backend."""
    plan_id = new_id("pln")
    now = utc_now_iso()
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = ActionPlan(
                id=plan_id,
                school_id=school_id,
                user_id=user_id,
                session_id=session_id,
                title=title[:TITLE_MAX_CHARS],
                detail=detail,
                opt_in_confirmed=True,
                status=PLAN_STATUS_ACTIVE,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return _plan_dict(row)

    plan = {
        "id": plan_id,
        "user_id": user_id,
        "school_id": school_id,
        "session_id": session_id,
        "title": title,
        "detail": detail,
        "status": PLAN_STATUS_ACTIVE,
        "opt_in_confirmed": True,
        "created_at": now,
        "updated_at": now,
    }
    default_store.action_plans[plan_id] = plan
    return plan


def get_plan(plan_id: str) -> dict[str, Any] | None:
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = session.get(ActionPlan, plan_id)
            return _plan_dict(row) if row is not None else None
    return default_store.action_plans.get(plan_id)


def list_plans(user_id: str) -> list[dict[str, Any]]:
    """Every non-deleted plan of ``user_id``, oldest first (list page order)."""
    if is_pg_enabled():
        with get_session_factory()() as session:
            rows = session.execute(
                select(ActionPlan)
                .where(ActionPlan.user_id == user_id, ActionPlan.status != PLAN_STATUS_DELETED)
                .order_by(ActionPlan.created_at, ActionPlan.id)
            ).scalars().all()
            return [_plan_dict(row) for row in rows]
    return [
        p
        for p in default_store.action_plans.values()
        if p["user_id"] == user_id and p["status"] != PLAN_STATUS_DELETED
    ]


def update_plan(
    plan_id: str,
    *,
    title: str | None = None,
    detail: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = session.get(ActionPlan, plan_id)
            if row is None:
                raise LookupError(plan_id)
            if title is not None:
                row.title = title[:TITLE_MAX_CHARS]
            if detail is not None:
                row.detail = detail
            if status is not None:
                row.status = status
            row.updated_at = utc_now_iso()
            session.commit()
            session.refresh(row)
            return _plan_dict(row)

    plan = default_store.action_plans[plan_id]
    if title is not None:
        plan["title"] = title
    if detail is not None:
        plan["detail"] = detail
    if status is not None:
        plan["status"] = status
    plan["updated_at"] = utc_now_iso()
    return plan


def delete_plan(plan_id: str) -> None:
    """Hard delete so the return greeting dies with the parent's choice."""
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = session.get(ActionPlan, plan_id)
            if row is not None:
                session.delete(row)
                session.commit()
        return
    default_store.action_plans.pop(plan_id, None)


def latest_active_plan(user_id: str) -> dict[str, Any] | None:
    """Newest ``active`` plan powering the M8 return greeting."""
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = session.execute(
                select(ActionPlan)
                .where(ActionPlan.user_id == user_id, ActionPlan.status == PLAN_STATUS_ACTIVE)
                .order_by(ActionPlan.created_at.desc(), ActionPlan.id.desc())
                .limit(1)
            ).scalars().first()
            return _plan_dict(row) if row is not None else None
    active = [
        p
        for p in default_store.action_plans.values()
        if p["user_id"] == user_id and p["status"] == PLAN_STATUS_ACTIVE
    ]
    if not active:
        return None
    return sorted(active, key=lambda p: (p["created_at"], p["id"]), reverse=True)[0]


# ---------------------------------------------------------------------------
# Session reports (async: pending -> ready | failed)
# ---------------------------------------------------------------------------


def _encode_content(payload: dict[str, Any] | None) -> str:
    if not payload:
        return ""
    return json.dumps(payload, ensure_ascii=False)


def _decode_content(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    if isinstance(raw, dict):
        return dict(raw)
    try:
        decoded = json.loads(raw)
    except (TypeError, ValueError):
        # Legacy plain-text row: keep it as the spoken summary, no crash.
        return {"summary_zh": str(raw)}
    return decoded if isinstance(decoded, dict) else {}


def _report_dict(row: SessionReport) -> dict[str, Any]:
    content = _decode_content(row.content)
    report = {
        "id": row.id,
        "school_id": row.school_id,
        "user_id": row.user_id,
        "session_id": row.session_id,
        "report_status": row.report_status,
        "style_check_passed": bool(row.style_check_passed),
        "created_at": row.created_at.isoformat() if row.created_at is not None else None,
    }
    for key in _STRUCTURED_REPORT_KEYS:
        report[key] = content.get(key)
    report["content"] = content.get("summary_zh", "")
    return report


def _memory_report_dict(record: dict[str, Any]) -> dict[str, Any]:
    report = {k: v for k, v in record.items() if k != "content_payload"}
    report["content"] = (record.get("content_payload") or {}).get("summary_zh", "")
    for key in _STRUCTURED_REPORT_KEYS:
        report[key] = (record.get("content_payload") or {}).get(key)
    return report


def create_report(
    *,
    user_id: str,
    school_id: str,
    session_id: str,
) -> dict[str, Any]:
    """Insert a ``pending`` placeholder row so the hangup response can return
    a stable ``report_id`` without doing any generation work."""
    report_id = new_id("rpt")
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = SessionReport(
                id=report_id,
                school_id=school_id,
                user_id=user_id,
                session_id=session_id,
                report_status=REPORT_PENDING,
                content="",
                style_check_passed=False,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return _report_dict(row)

    record = {
        "id": report_id,
        "school_id": school_id,
        "user_id": user_id,
        "session_id": session_id,
        "report_status": REPORT_PENDING,
        "style_check_passed": False,
        "created_at": utc_now_iso(),
        "content_payload": {},
    }
    default_store.session_reports[report_id] = record
    return _memory_report_dict(record)


def get_report(report_id: str) -> dict[str, Any] | None:
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = session.get(SessionReport, report_id)
            return _report_dict(row) if row is not None else None
    record = default_store.session_reports.get(report_id)
    return _memory_report_dict(record) if record is not None else None


def latest_report_for_session(session_id: str, user_id: str) -> dict[str, Any] | None:
    """Newest report of this session owned by ``user_id`` (idempotent POST)."""
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = session.execute(
                select(SessionReport)
                .where(SessionReport.session_id == session_id, SessionReport.user_id == user_id)
                .order_by(SessionReport.created_at.desc(), SessionReport.id.desc())
                .limit(1)
            ).scalars().first()
            return _report_dict(row) if row is not None else None
    owned = [
        r
        for r in default_store.session_reports.values()
        if r["session_id"] == session_id and r["user_id"] == user_id
    ]
    if not owned:
        return None
    return _memory_report_dict(
        sorted(owned, key=lambda r: (r["created_at"], r["id"]), reverse=True)[0]
    )


def list_reports(user_id: str) -> list[dict[str, Any]]:
    """Report history for the parent's record page, newest first."""
    if is_pg_enabled():
        with get_session_factory()() as session:
            rows = session.execute(
                select(SessionReport)
                .where(SessionReport.user_id == user_id)
                .order_by(SessionReport.created_at.desc(), SessionReport.id.desc())
                .limit(50)
            ).scalars().all()
            return [_report_dict(row) for row in rows]
    owned = [r for r in default_store.session_reports.values() if r["user_id"] == user_id]
    owned.sort(key=lambda r: (r["created_at"], r["id"]), reverse=True)
    return [_memory_report_dict(r) for r in owned]


def finish_report(
    report_id: str,
    *,
    status: str,
    payload: dict[str, Any] | None = None,
    style_check_passed: bool = False,
) -> dict[str, Any] | None:
    """Write the terminal report state (``ready`` summary or ``failed`` note)."""
    encoded = _encode_content(payload)
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = session.get(SessionReport, report_id)
            if row is None:
                return None
            row.report_status = status
            row.content = encoded
            row.style_check_passed = bool(style_check_passed)
            session.commit()
            session.refresh(row)
            return _report_dict(row)

    record = default_store.session_reports.get(report_id)
    if record is None:
        return None
    record["report_status"] = status
    record["content_payload"] = dict(payload or {})
    record["style_check_passed"] = bool(style_check_passed)
    return _memory_report_dict(record)


# ---------------------------------------------------------------------------
# Transcript read-back for the worker (dual-mode)
# ---------------------------------------------------------------------------


def fetch_chat_messages(session_id: str) -> list[dict[str, Any]]:
    """Ordered ``chat_messages`` of one session (worker input, sanitized later)."""
    if is_pg_enabled():
        with get_session_factory()() as session:
            rows = session.execute(
                select(ChatMessage)
                .where(ChatMessage.session_id == session_id)
                .order_by(ChatMessage.created_at, ChatMessage.id)
            ).scalars().all()
            return [
                {"role": row.role, "content": row.content, "created_at": row.created_at}
                for row in rows
            ]
    return [
        {"role": m["role"], "content": m["content"], "created_at": m["created_at"]}
        for m in default_store.chat_messages
        if m["session_id"] == session_id
    ]
