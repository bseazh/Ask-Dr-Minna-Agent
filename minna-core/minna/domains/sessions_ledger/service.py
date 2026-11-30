"""Domain services for the 3-stage session ladder & append-only minute ledger.

Queue promotion, server-side metering and the three strictly-separated timeout
constants live here so the HTTP routers and the future Go orchestrator hooks
(admit / first-utterance / pause-resume / hangup settle) share identical
semantics. External engines (Baidu rooms, ASR/TTS plugins) are only ever
referenced through these pure functions, which keeps every rule testable
offline without any vendor dependency (dual-mode by construction).
"""
from __future__ import annotations

from typing import Any

from minna.shared.store import StateStore

# Red line #7: the three timeout timers are strictly separated and must never
# be mixed. They are modelled here as the single source of truth so the Go
# orchestrator hooks can be wired to the same numbers later.
RECONNECT_WINDOW_SECONDS = 120  # business-side reconnect grace window
ABNORMAL_CLEANUP_SECONDS = 150  # abnormal-session janitor sweep
ENGINE_IDLE_CLOSE_SECONDS = 300  # engine idle fallback: close room, release concurrency, stop billing

ACTIVE_AVATAR_STATUSES = ("ready", "active", "paused")
QUEUED_STATUS = "queued"
ENDED_STATUS = "ended"


def avatar_slots_left(store: StateStore) -> int:
    return max(0, store.max_concurrent_avatar - len(store.active_avatar_sessions()))


def promote_queue(store: StateStore) -> list[str]:
    """Pop queued parents into ready sessions while avatar slots stay free.

    FIFO fairness: earlier queue entrants are always promoted before any new
    admit is served, so an empty slot can never be stolen by a fresh caller
    while someone is already waiting.
    """
    promoted: list[str] = []
    while store.session_queue and avatar_slots_left(store) > 0:
        user_id = store.session_queue[0]
        pending = next(
            (
                s
                for s in store.sessions.values()
                if s["user_id"] == user_id and s["status"] == QUEUED_STATUS
            ),
            None,
        )
        if pending is None:
            # Stale entry (queue cancelled / session already handled): drop it.
            store.session_queue.pop(0)
            continue
        pending["status"] = "ready"
        pending["promoted_at"] = _now(store)
        store.session_queue.pop(0)
        promoted.append(pending["id"])
    return promoted


def queue_position_of(store: StateStore, user_id: str) -> int | None:
    """1-based position in the waiting queue, or None when not queued."""
    if user_id not in store.session_queue:
        return None
    return store.session_queue.index(user_id) + 1


def drop_from_queue(store: StateStore, user_id: str) -> None:
    if user_id in store.session_queue:
        store.session_queue.remove(user_id)


def metered_seconds_of(session: dict[str, Any]) -> int:
    """Server-side accumulated billable seconds; monotonic, never regresses."""
    return int(session.get("metered_seconds", 0))


def advance_meter(session: dict[str, Any], elapsed_seconds: int) -> int:
    """Fold a client tick into the monotonic server-side meter."""
    session["metered_seconds"] = max(metered_seconds_of(session), int(elapsed_seconds))
    return session["metered_seconds"]


def _now(store: StateStore) -> str:
    from minna.shared.store import utc_now_iso

    return utc_now_iso()
