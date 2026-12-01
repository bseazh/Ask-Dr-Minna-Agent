"""Async session-report worker (Spec 06 Step 2, M8).

Hangup only *enqueues*: ``router.generate_session_report`` inserts a ``pending``
``session_reports`` row plus one queue row and returns immediately, so the
hangup latency never depends on report generation (Spec 06 redline).

Why a sibling queue here: ``minna/worker/queue.py`` owns the knowledge pipeline
and validates ``job_type`` against its own ``JOB_TYPES`` whitelist; that file is
read-only for this track. Report jobs therefore use the same ``job_queue``
table in postgres mode (``job_type = "session_report"``, claimed with the same
``FOR UPDATE SKIP LOCKED`` recipe) and ``default_store.extra`` in memory mode.
The controller should add ``JOB_REPORT`` to ``queue.JOB_TYPES`` when wiring the
single worker loop so one tick drains both pipelines.

Generation is deliberately deterministic (no LLM call): replay the session
``chat_messages`` through both backends, redact PII, and compose the three-part
Dr Minna summary (core concern / empathy affirmation / next step to try) that is
then scored by ``minna.brain.prompts.style_check``. Any failure marks the report
row ``failed`` and swallows the error - a reporting bug must never surface to
the parent or crash the worker.

Privacy redlines: report rows carry the sanitized summary only; logs carry ids
and statuses, never raw utterance text.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Callable

from sqlalchemy import select

from minna.brain.prompts import style_check
from minna.db.models import JobQueue
from minna.db.session import get_session_factory, is_pg_enabled
from minna.domains.plans_reports import service
from minna.shared.contracts import hash_text
from minna.shared.store import default_store, new_id, utc_now_iso

logger = logging.getLogger("minna.worker.report_gen")

JOB_REPORT = "session_report"
MEMORY_REPORT_JOBS_KEY = "session_report_jobs"

QUEUED = "queued"
RUNNING = "running"
DONE = "done"
FAILED = "failed"

MAX_ERROR_CHARS = 300

CONCERN_MAX_CHARS = 60
TOTAL_HAN_BUDGET = 190

_REDACTED = "[已脱敏]"
_PII_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("mobile", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
    ("landline", re.compile(r"(?<!\d)0\d{2,4}-?\d{6,8}(?!\d)")),
    ("id_card", re.compile(r"(?<!\d)\d{17}[0-9Xx](?!\d)")),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("long_digits", re.compile(r"(?<!\d)\d{7,}(?!\d)")),
)

EMPATHY_LINE = "我听得出来，你一直在用心想办法，这件事确实不容易。"
QUESTION_LINE = "你更想先从哪一件小事开始？"
DEFAULT_CONCERN = "这次你想聊的事情，我们还没有来得及展开。"
DEFAULT_NEXT_STEP = "先挑一件最小的、今天就能开始的小事试一试。"
FAILURE_PAYLOAD = {
    "summary_zh": "这份记录没有生成完整，我们下次再帮你补上。",
    "core_concern": None,
    "empathy_affirmation": None,
    "next_step_try": None,
    "failure_reason": "report_generation_failed",
}


# ---------------------------------------------------------------------------
# PII redaction (privacy redline: zero raw transcript in reports)
# ---------------------------------------------------------------------------


def redact_pii(text: str) -> str:
    """Mask phone numbers, emails, id-like digit runs before anything persists."""
    cleaned = text or ""
    for _name, pattern in _PII_RULES:
        cleaned = pattern.sub(_REDACTED, cleaned)
    return cleaned


# ---------------------------------------------------------------------------
# Lightweight job queue (job_queue table / default_store.extra)
# ---------------------------------------------------------------------------


def _memory_jobs() -> list[dict[str, Any]]:
    return default_store.extra.setdefault(MEMORY_REPORT_JOBS_KEY, [])


def enqueue_report_job(
    payload: dict[str, Any],
    run_key: str | None = None,
    *,
    school_id: str | None = None,
) -> str:
    """Queue one report job; a repeated ``run_key`` returns the first job id."""
    if is_pg_enabled():
        from sqlalchemy.exc import IntegrityError

        job_id = new_id("job")
        with get_session_factory()() as session:
            session.add(
                JobQueue(
                    id=job_id,
                    school_id=school_id or "sz_pilot",
                    job_type=JOB_REPORT,
                    payload=dict(payload),
                    run_key=run_key,
                )
            )
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                existing = _find_job_by_run_key(run_key)
                if existing is not None:
                    return existing["id"]
                raise
        return job_id

    jobs = _memory_jobs()
    if run_key:
        for job in jobs:
            if job["run_key"] == run_key and job["status"] in (QUEUED, RUNNING, DONE):
                return job["id"]
    job_id = new_id("job")
    jobs.append(
        {
            "id": job_id,
            "school_id": school_id or "sz_pilot",
            "job_type": JOB_REPORT,
            "payload": dict(payload),
            "status": QUEUED,
            "run_key": run_key,
            "attempts": 0,
            "max_attempts": 5,
            "locked_by": None,
            "last_error": None,
            "created_at": utc_now_iso(),
            "finished_at": None,
        }
    )
    return job_id


def _job_dict(row: JobQueue) -> dict[str, Any]:
    return {
        "id": row.id,
        "school_id": row.school_id,
        "job_type": row.job_type,
        "payload": dict(row.payload or {}),
        "status": row.status,
        "run_key": row.run_key,
        "attempts": int(row.attempts or 0),
        "max_attempts": int(row.max_attempts or 1),
        "last_error": row.last_error,
    }


def _find_job_by_run_key(run_key: str | None) -> dict[str, Any] | None:
    if not run_key:
        return None
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = session.execute(
                select(JobQueue).where(JobQueue.run_key == run_key).limit(1)
            ).scalars().first()
            return _job_dict(row) if row is not None else None
    for job in _memory_jobs():
        if job["run_key"] == run_key:
            return job
    return None


def claim_next_report_job(worker_id: str = "report_worker") -> dict[str, Any] | None:
    """Claim the oldest queued report job, never touching knowledge jobs."""
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = (
                session.execute(
                    select(JobQueue)
                    .where(JobQueue.status == QUEUED, JobQueue.job_type == JOB_REPORT)
                    .order_by(JobQueue.created_at, JobQueue.id)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
                .scalars()
                .first()
            )
            if row is None:
                return None
            row.status = RUNNING
            row.locked_by = worker_id
            row.locked_at = utc_now_iso()
            row.attempts = (row.attempts or 0) + 1
            session.commit()
            return _job_dict(row)

    for job in _memory_jobs():
        if job["status"] == QUEUED and job["job_type"] == JOB_REPORT:
            job["status"] = RUNNING
            job["locked_by"] = worker_id
            job["attempts"] = int(job.get("attempts") or 0) + 1
            return job
    return None


def complete_report_job(job_id: str, result: dict[str, Any] | None = None) -> None:
    summary = dict(result or {})
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = session.get(JobQueue, job_id)
            if row is not None:
                row.status = DONE
                row.payload = {**(row.payload or {}), "result": summary}
                row.locked_by = None
                row.finished_at = utc_now_iso()
                session.commit()
        return
    for job in _memory_jobs():
        if job["id"] == job_id:
            job["status"] = DONE
            job["payload"] = {**job["payload"], "result": summary}
            job["finished_at"] = utc_now_iso()
            return


def fail_report_job(job_id: str, error: str) -> None:
    """Requeue until ``max_attempts`` is exhausted; error text is truncated."""
    short = (error or "unknown")[:MAX_ERROR_CHARS]
    logger.warning("report job failed id=%s reason_hash=%s", job_id, hash_text(short))
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = session.get(JobQueue, job_id)
            if row is not None:
                row.status = (
                    FAILED if (row.attempts or 0) >= (row.max_attempts or 1) else QUEUED
                )
                row.last_error = short
                row.locked_by = None
                row.finished_at = utc_now_iso() if row.status == FAILED else None
                session.commit()
        return
    for job in _memory_jobs():
        if job["id"] == job_id:
            attempts = int(job.get("attempts") or 0)
            job["status"] = FAILED if attempts >= int(job.get("max_attempts") or 1) else QUEUED
            job["last_error"] = short
            job["finished_at"] = utc_now_iso() if job["status"] == FAILED else None
            return


def pending_report_jobs() -> int:
    if is_pg_enabled():
        with get_session_factory()() as session:
            rows = session.execute(
                select(JobQueue.id).where(
                    JobQueue.status == QUEUED, JobQueue.job_type == JOB_REPORT
                )
            ).all()
            return len(rows)
    return sum(1 for j in _memory_jobs() if j["status"] == QUEUED and j["job_type"] == JOB_REPORT)


# ---------------------------------------------------------------------------
# Deterministic, sanitized summary
# ---------------------------------------------------------------------------


def _shorten(text: str, limit: int) -> str:
    cleaned = (text or "").strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit].rstrip() + "…"


def _parent_lines(messages: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    for message in messages:
        role = str(message.get("role") or "")
        if role not in ("parent", "user"):
            continue
        content = redact_pii(str(message.get("content") or "")).strip()
        if content:
            lines.append(content)
    return lines


def _next_step_line(user_id: str) -> str:
    plan = service.latest_active_plan(user_id)
    if plan and (plan.get("title") or "").strip():
        return f"可以先从「{plan['title'].strip()}」开始试一次。"
    return DEFAULT_NEXT_STEP


def _compose_summary(user_id: str, messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Build the sanitized three-part summary plus the style-checked text."""
    parents = _parent_lines(messages)
    concern = _shorten(parents[0] if parents else DEFAULT_CONCERN, CONCERN_MAX_CHARS)
    next_step = _shorten(_next_step_line(user_id), CONCERN_MAX_CHARS)
    summary = {
        "summary_zh": "",
        "core_concern": concern,
        "empathy_affirmation": EMPATHY_LINE,
        "next_step_try": next_step,
        "style_reasons": [],
        "failure_reason": None,
    }
    budget = TOTAL_HAN_BUDGET
    empathy = summary["empathy_affirmation"]
    spoken = (
        f"{empathy}这一次你最关心的是：{concern}下一次可以试一试：{next_step}{QUESTION_LINE}"
    )
    # Keep the composed spoken text inside the 150-200 character style band.
    overflow = len(spoken) - budget
    if overflow > 0:
        trimmed = _shorten(concern, max(10, len(concern) - overflow))
        summary["core_concern"] = trimmed
        spoken = f"{empathy}这一次你最关心的是：{trimmed}下一次可以试一试：{next_step}{QUESTION_LINE}"
    check = style_check(spoken)
    summary["summary_zh"] = spoken
    summary["style_reasons"] = check["reasons"]
    summary["style_check_passed"] = bool(check["passed"])
    return summary


# ---------------------------------------------------------------------------
# Worker entry points
# ---------------------------------------------------------------------------


def generate_report(
    *,
    report_id: str,
    session_id: str,
    user_id: str,
) -> dict[str, Any]:
    """Produce one report row from the session transcript (deterministic)."""
    messages = service.fetch_chat_messages(session_id)
    summary = _compose_summary(user_id, messages)
    passed = bool(summary.pop("style_check_passed"))
    updated = service.finish_report(
        report_id,
        status=service.REPORT_READY,
        payload=summary,
        style_check_passed=passed,
    )
    logger.info(
        "report ready id=%s session_sha=%s style=%s",
        report_id,
        hash_text(session_id),
        passed,
    )
    return {"report_id": report_id, "report_status": service.REPORT_READY}


def process_pending_report_once(
    worker_id: str = "report_worker",
    *,
    generator: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Claim and run exactly one queued report job. Never raises."""
    job = claim_next_report_job(worker_id)
    if job is None:
        return None
    payload = job.get("payload") or {}
    report_id = str(payload.get("report_id") or "")
    run = generator or generate_report
    try:
        result = run(
            report_id=report_id,
            session_id=str(payload.get("session_id") or ""),
            user_id=str(payload.get("user_id") or ""),
        )
    except Exception as exc:  # noqa: BLE001 - reporting must never crash the worker
        # Fallback: the report row becomes ``failed``; the parent sees a soft
        # notice instead of an error, and the queue retry policy still applies.
        service.finish_report(
            report_id,
            status=service.REPORT_FAILED,
            payload=dict(FAILURE_PAYLOAD),
            style_check_passed=False,
        )
        fail_report_job(job["id"], str(exc))
        return {
            "job_id": job["id"],
            "job_type": JOB_REPORT,
            "report_id": report_id,
            "status": service.REPORT_FAILED,
        }
    complete_report_job(job["id"], result)
    return {
        "job_id": job["id"],
        "job_type": JOB_REPORT,
        "report_id": report_id,
        "status": service.REPORT_READY,
    }
