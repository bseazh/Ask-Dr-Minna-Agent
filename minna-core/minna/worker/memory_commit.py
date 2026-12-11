"""Long-term-memory commit worker beat (Phase 2, Spec D-6).

One tick = claim due jobs → sync the new turns upstream → fire the two-phase
commit → poll the tasks that already finished → re-drive or give up on stuck
jobs → run the retention sweep. All the business rules live in
:mod:`minna.domains.memory_commit`; this module is the scheduling skin the
``minna-worker`` service calls every 30s (deploy/minna-worker.service, third
beat).

Time budget: the tick never waits for an extraction to finish — the commit
call only accepts the task, and every poll is a single short upstream call.
``TICK_BUDGET_SECONDS`` caps the claim+sync+commit leg on a monotonic clock;
a tick that throws still answers a sanitized summary, because the systemd
loop must never die on one bad conversation.

Master switch: ``MINNA_LONGTERM_MEMORY_ENABLED`` gates the COMMIT pipeline
(triggers, claim, sync, poll, retention) and the brain read side. The
consent-withdrawal purge queue is deliberately OUTSIDE the switch: a
withdrawn parent's upstream copies must be deleted whether or not long-term
memory is enabled (Spec N-6 — never silent, never stalled by a switch).
"""
from __future__ import annotations

import logging
import time
from typing import Any

from minna.domains.memory_commit import service as memory_commit_service

logger = logging.getLogger("minna.worker.memory_commit")

MAX_ERROR_CHARS = 160

# Wall-clock guard for one beat: the commit-accept calls carry their own short
# HTTP timeouts; this is the overall ceiling after which the claim+sync+commit
# leg stops driving further jobs rather than queueing more work into a slow
# tick (polled/patrol legs finish — they are single short calls each).
TICK_BUDGET_SECONDS = 20.0

# How many jobs one beat may drive through sync+commit, and how many accepted
# tasks it polls.
COMMIT_BATCH = 5
POLL_BATCH = 10

# Trigger sweeps per beat (bounded queries; the sweeps enqueue, they don't
# commit).
IDLE_BATCH = 50
ENDED_BATCH = 50


def process_pending_once(worker_id: str = "memory-commit-worker") -> dict[str, Any]:
    """One worker beat; returns a content-free summary (counts + reason codes).

    ``enabled`` reports the commit pipeline only: the withdrawal-purge drain
    below runs with the master switch OFF as well (Spec N-6), so a shutdown of
    long-term memory can never quietly stall a consent withdrawal.
    """
    started = time.monotonic()
    summary: dict[str, Any] = {
        "worker": worker_id,
        "triggers": {"idle": 0, "ended": 0},
    }
    enabled = memory_commit_service.master_enabled()
    summary["enabled"] = enabled
    if enabled:
        try:
            summary["triggers"]["idle"] = memory_commit_service.enqueue_idle_sessions(limit=IDLE_BATCH)
            summary["triggers"]["ended"] = memory_commit_service.enqueue_ended_sessions(limit=ENDED_BATCH)
        except Exception as exc:  # noqa: BLE001 - a trigger sweep must not kill the beat
            summary["triggers"]["error"] = str(exc)[:MAX_ERROR_CHARS]

        tick: dict[str, Any] = {}
        try:
            tick = memory_commit_service.process_tick(
                worker_id=worker_id, limit=COMMIT_BATCH, budget_seconds=TICK_BUDGET_SECONDS)
        except Exception as exc:  # noqa: BLE001 - same: sanitized summary, never a crash
            tick = {"error": str(exc)[:MAX_ERROR_CHARS]}
        summary["tick"] = tick

        try:
            summary["retention"] = memory_commit_service.retention_sweep()
        except Exception as exc:  # noqa: BLE001
            summary["retention"] = {"error": str(exc)[:MAX_ERROR_CHARS]}

    # Deferred consent-withdrawal deletions: retried every beat until the
    # upstream accepts them (never silently dropped, Spec N-6) — regardless of
    # the master switch.
    try:
        summary["purge"] = memory_commit_service.process_pending_purge_jobs(limit=20)
    except Exception as exc:  # noqa: BLE001
        summary["purge"] = {"error": str(exc)[:MAX_ERROR_CHARS]}

    summary["elapsed_ms"] = int((time.monotonic() - started) * 1000)
    return summary


def pending_count() -> int:
    """Cheap probe for schedulers / health checks."""
    try:
        return memory_commit_service.pending_count()
    except Exception:  # noqa: BLE001 - a probe never raises
        return 0
