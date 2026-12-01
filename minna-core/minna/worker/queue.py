"""Durable job queue replacing Redis (Spec 01/03).

- postgres mode -> ``job_queue`` rows claimed with ``SELECT ... FOR UPDATE SKIP LOCKED``
- memory mode   -> ``default_store.extra["knowledge_jobs"]`` list

``process_pending_once()`` claims a single job and runs the matching leg
(knowledge ingest or OpenViking delete) so callers (tests, cron, systemd timer,
admin trigger) drive the pipeline one tick at a time.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from minna.db.models import JobQueue
from minna.db.session import get_session_factory, is_pg_enabled
from minna.shared.store import default_store, new_id, utc_now_iso
from minna.worker import ov_ingest

logger = logging.getLogger("minna.worker.queue")

JOB_INGEST = "knowledge_ingest"
JOB_OV_DELETE = "knowledge_ov_delete"

QUEUED = "queued"
RUNNING = "running"
DONE = "done"
FAILED = "failed"

MEMORY_JOBS_KEY = "knowledge_jobs"
MAX_ERROR_CHARS = 300

JOB_TYPES = (JOB_INGEST, JOB_OV_DELETE)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _memory_jobs() -> list[dict[str, Any]]:
    return default_store.extra.setdefault(MEMORY_JOBS_KEY, [])


def _job_row(row: JobQueue) -> dict[str, Any]:
    return {
        "id": row.id,
        "school_id": row.school_id,
        "job_type": row.job_type,
        "payload": dict(row.payload or {}),
        "status": row.status,
        "run_key": row.run_key,
        "attempts": row.attempts,
        "max_attempts": row.max_attempts,
        "locked_by": row.locked_by,
        "last_error": row.last_error,
        "created_at": row.created_at,
        "finished_at": row.finished_at,
    }


def enqueue(
    job_type: str,
    payload: dict[str, Any],
    run_key: str | None = None,
    *,
    school_id: str | None = None,
    max_attempts: int = 5,
) -> str:
    """Queue one job; a repeated ``run_key`` is idempotent and returns the first id."""
    if job_type not in JOB_TYPES:
        raise ValueError(f"unsupported job type: {job_type}")
    if is_pg_enabled():
        from sqlalchemy.exc import IntegrityError

        job_id = new_id("job")
        with get_session_factory()() as session:
            session.add(
                JobQueue(
                    id=job_id,
                    school_id=school_id or "sz_pilot",
                    job_type=job_type,
                    payload=payload,
                    run_key=run_key,
                    max_attempts=max_attempts,
                )
            )
            try:
                session.commit()
            except IntegrityError:
                # run_key already exists -> report the winner, never enqueue twice.
                session.rollback()
                existing = _find_by_run_key(run_key)
                assert existing is not None
                return existing["id"]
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
            "job_type": job_type,
            "payload": dict(payload),
            "status": QUEUED,
            "run_key": run_key,
            "attempts": 0,
            "max_attempts": max_attempts,
            "locked_by": None,
            "last_error": None,
            "created_at": utc_now_iso(),
            "finished_at": None,
        }
    )
    return job_id


def _find_by_run_key(run_key: str | None) -> dict[str, Any] | None:
    if not run_key:
        return None
    if is_pg_enabled():
        stmt = select(JobQueue).where(JobQueue.run_key == run_key).limit(1)
        with get_session_factory()() as session:
            row = session.execute(stmt).scalars().first()
            return _job_row(row) if row else None
    for job in _memory_jobs():
        if job["run_key"] == run_key:
            return job
    return None


def claim_next(
    worker_id: str = "worker",
    job_types: tuple[str, ...] | None = None,
) -> dict[str, Any] | None:
    """Atomically claim the oldest queued job (SKIP LOCKED avoids double work).

    ``job_types`` scopes the claim to a worker's own queue; without it the
    knowledge worker would also swallow foreign rows such as the Wave 3
    ``session_report`` jobs that share this table.
    """
    if is_pg_enabled():
        with get_session_factory()() as session:
            stmt = select(JobQueue).where(JobQueue.status == QUEUED)
            if job_types:
                stmt = stmt.where(JobQueue.job_type.in_(job_types))
            row = (
                session.execute(
                    stmt.order_by(JobQueue.created_at, JobQueue.id)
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
            row.locked_at = _utcnow()
            row.attempts = (row.attempts or 0) + 1
            session.commit()
            return _job_row(row)

    for job in _memory_jobs():
        if job_types and job["job_type"] not in job_types:
            continue
        if job["status"] == QUEUED:
            job["status"] = RUNNING
            job["locked_by"] = worker_id
            job["attempts"] = int(job.get("attempts") or 0) + 1
            return job
    return None


def get_job(job_id: str) -> dict[str, Any] | None:
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = session.get(JobQueue, job_id)
            return _job_row(row) if row else None
    for job in _memory_jobs():
        if job["id"] == job_id:
            return job
    return None


def complete(job_id: str, result: dict[str, Any] | None = None) -> None:
    """Mark done; the result is kept as a sanitized summary only."""
    summary = {k: v for k, v in (result or {}).items()}
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = session.get(JobQueue, job_id)
            if row is not None:
                row.status = DONE
                row.payload = {**(row.payload or {}), "result": summary}
                row.locked_by = None
                row.finished_at = _utcnow()
                session.commit()
        return
    for job in _memory_jobs():
        if job["id"] == job_id:
            job["status"] = DONE
            job["payload"] = {**job["payload"], "result": summary}
            job["finished_at"] = utc_now_iso()
            return


def fail(job_id: str, error: str) -> None:
    logger.warning("job failed id=%s reason=%s", job_id, error[:120])
    if is_pg_enabled():
        with get_session_factory()() as session:
            row = session.get(JobQueue, job_id)
            if row is not None:
                row.status = FAILED if (row.attempts or 0) >= (row.max_attempts or 1) else QUEUED
                row.last_error = error[:MAX_ERROR_CHARS]
                row.locked_by = None
                row.finished_at = _utcnow() if row.status == FAILED else None
                session.commit()
        return
    for job in _memory_jobs():
        if job["id"] == job_id:
            attempts = int(job.get("attempts") or 0)
            job["status"] = FAILED if attempts >= int(job.get("max_attempts") or 1) else QUEUED
            job["last_error"] = error[:MAX_ERROR_CHARS]
            job["finished_at"] = utc_now_iso() if job["status"] == FAILED else None
            return


def pending_count() -> int:
    if is_pg_enabled():
        stmt = select(JobQueue.id).where(JobQueue.status == QUEUED)
        with get_session_factory()() as session:
            return len(session.execute(stmt).all())
    return sum(1 for job in _memory_jobs() if job["status"] == QUEUED)


def process_pending_once(worker_id: str = "worker") -> dict[str, Any] | None:
    """Claim and run exactly one pending job. Returns the run summary or None."""
    job = claim_next(worker_id, JOB_TYPES)
    if job is None:
        return None
    payload = job.get("payload") or {}
    try:
        if job["job_type"] == JOB_INGEST:
            version_id = str(payload.get("version_id") or "")
            if not version_id:
                raise ValueError("knowledge_ingest payload missing version_id")
            result = ov_ingest.ingest_version(version_id, worker_id=worker_id)
        elif job["job_type"] == JOB_OV_DELETE:
            result = ov_ingest.remove_resource(
                uri=str(payload.get("ov_resource_uri") or ""),
                version_id=str(payload.get("version_id") or ""),
            )
        else:
            raise ValueError(f"unsupported job type: {job['job_type']}")
    except Exception as exc:  # noqa: BLE001 - job-level failure must not crash the worker
        fail(job["id"], str(exc))
        return {"job_id": job["id"], "job_type": job["job_type"], "status": FAILED, "error": str(exc)[:MAX_ERROR_CHARS]}
    complete(job["id"], result)
    return {"job_id": job["id"], "job_type": job["job_type"], "status": DONE, "result": result}
