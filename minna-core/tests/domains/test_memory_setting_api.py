"""WP6.1 (P3/G-18 — Spec MEM-1): the parent-facing memory switch over HTTP.

One test per contract:
- GET answers the per-parent flag (missing row = ON, Spec D-9) plus the
  deployment-wide master switch for the UI;
- PUT persists the choice and reads back;
- switching OFF cancels pending memory-commit jobs for that parent
  (the cancel rides ``set_memory_enabled``'s transaction via
  ``_cancel_active_jobs``);
- G-18: with the switch off, the action-plan return greeting (parent-facing
  AND the brain-internal variant) answers ``has_saved_plan=false`` — the plan
  itself is NOT deleted, it just stops being spoken.
- F11 (D-F11-1): a conversation that ENDS while the switch is off is never
  committed to long-term memory — not by the finish itself, not by a worker
  beat inside the closed period, and not by the ended-session backfill after
  the parent turns the switch back on (``parent_memory_off_periods``). The
  backfill safety net itself stays intact for every conversation that ended
  outside a closed period.
- F11 (D-F11-4): a conversation finishing while the parent switches off is
  serialized by a per-parent advisory lock taken by both paths — a finish that
  read "on" just before the switch-off can never leave a pending job behind.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from db_helpers import db_execute, db_rows, db_scalar
from minna.db.models import MemoryCommitJob
from minna.db.session import get_session_factory
from minna.domains.memory_commit import service as mcs
from minna.worker import memory_commit as worker

from tests.conftest import login_and_consent


def _job_count_for(user_id: str) -> int:
    with get_session_factory()() as db:
        return (
            db.query(MemoryCommitJob)
            .filter(MemoryCommitJob.user_id == user_id, MemoryCommitJob.status == "pending")
            .count()
        )


def test_get_setting_defaults_on_and_reports_deployment_switch(client):
    _, headers = login_and_consent(client, phone="+8613800177001")

    body = client.get("/api/v1/memory/setting", headers=headers).json()
    assert body["memory_enabled"] is True  # missing row means ON (Spec D-9)
    assert isinstance(body["deployment_enabled"], bool)


def test_put_persists_the_choice(client):
    _, headers = login_and_consent(client, phone="+8613800177002")

    off = client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers)
    assert off.status_code == 200
    assert off.json()["memory_enabled"] is False

    assert client.get("/api/v1/memory/setting", headers=headers).json()["memory_enabled"] is False

    on = client.put("/api/v1/memory/setting", json={"memory_enabled": True}, headers=headers)
    assert on.status_code == 200
    assert client.get("/api/v1/memory/setting", headers=headers).json()["memory_enabled"] is True


@pytest.mark.parametrize(
    "payload",
    [
        {"memory_enabled": "false"},
        {"memory_enabled": "0"},
        {"memory_enabled": 0},
        {"memory_enabled": "off"},
        {"memory_enabled": None},
        {},
    ],
    ids=["str-false", "str-zero", "int-zero", "str-off", "null", "missing"],
)
def test_put_rejects_non_boolean(client, payload):
    """D-F11-5: only a real JSON boolean may flip the memory switch."""
    _, headers = login_and_consent(client, phone="+8613800177706")

    res = client.put("/api/v1/memory/setting", json=payload, headers=headers)

    assert res.status_code == 422, res.text
    # A rejected write leaves the stored choice untouched.
    assert client.get("/api/v1/memory/setting", headers=headers).json()["memory_enabled"] is True


@pytest.mark.parametrize("payload", [{"memory_enabled": "true"}, {"memory_enabled": 1}], ids=["str-true", "int-one"])
def test_put_rejected_truthy_string_keeps_stored_false(client, payload):
    """Guard for the opposite direction: a parent who stored False must not be
    flipped back on by a truthy non-boolean."""
    _, headers = login_and_consent(client, phone="+8613800177711")
    assert client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers).status_code == 200

    res = client.put("/api/v1/memory/setting", json=payload, headers=headers)

    assert res.status_code == 422, res.text
    assert client.get("/api/v1/memory/setting", headers=headers).json()["memory_enabled"] is False


def test_put_off_cancels_pending_memory_jobs(client, monkeypatch):
    uid, headers = login_and_consent(client, phone="+8613800177003")

    # Seed one pending commit job through the real enqueue path.
    from minna.domains.memory_commit import service as mcs

    monkeypatch.setenv("MINNA_LONGTERM_MEMORY_ENABLED", "1")
    job = mcs.enqueue_commit(
        "ses_w16_memset_cancel", reason_code=mcs.REASON_EXPLICIT_FINISH,
        user_id=uid, school_id="sz_pilot",
    )
    assert job is not None and job["status"] == "pending"
    assert _job_count_for(uid) == 1

    res = client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers)
    assert res.status_code == 200
    assert _job_count_for(uid) == 0


# ---------------------------------------------------------------------------
# F11 (D-F11-1): switch off -> finish a conversation -> it never reaches
# long-term memory, not even after the parent switches back on.
# ---------------------------------------------------------------------------


def _finish_conversation(client, headers) -> str:
    sid = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers).json()["session_id"]
    res = client.post(f"/api/v1/sessions/{sid}/finish", json={}, headers=headers)
    assert res.status_code == 200, res.text
    return sid


def _commit_job_statuses(session_id: str) -> list[str]:
    rows = db_rows("memory_commit_jobs", where="session_id = :sid AND kind = 'commit'", params={"sid": session_id})
    return [row["status"] for row in rows]


def test_finish_while_switch_off_leaves_no_commit_job(client, monkeypatch):
    """The checklist row marked 已覆盖 (switch off -> finish a conversation ->
    not committed) but no existing test finishes a conversation."""
    monkeypatch.setenv("MINNA_LONGTERM_MEMORY_ENABLED", "1")
    _, headers = login_and_consent(client, phone="+8613800177100")
    assert client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers).status_code == 200

    sid = _finish_conversation(client, headers)

    assert _commit_job_statuses(sid) == [] and mcs.pending_count() == 0
    worker.process_pending_once()  # a beat inside the closed period must not pick it up either
    assert _commit_job_statuses(sid) == []


def test_reopen_does_not_backfill_closed_period_sessions(client, monkeypatch):
    """D-F11-1: a conversation that ENDED while the switch was off is never
    committed to long-term memory, not even after the parent turns it back on."""
    monkeypatch.setenv("MINNA_LONGTERM_MEMORY_ENABLED", "1")
    _, headers = login_and_consent(client, phone="+8613800177707")
    assert client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers).status_code == 200

    closed_sid = _finish_conversation(client, headers)  # ends inside the closed period
    assert _commit_job_statuses(closed_sid) == []

    assert client.put("/api/v1/memory/setting", json={"memory_enabled": True}, headers=headers).status_code == 200
    assert mcs.enqueue_ended_sessions() == 0, "the closed-period conversation must not be backfilled"
    assert _commit_job_statuses(closed_sid) == []

    # Control: trigger 4 still works for a conversation that ends AFTER the
    # reopen — otherwise the fix could pass by disabling the safety net.
    open_sid = _finish_conversation(client, headers)
    db_execute("DELETE FROM memory_commit_jobs WHERE session_id = :sid", {"sid": open_sid})  # a missed commit
    assert mcs.enqueue_ended_sessions() == 1
    assert _commit_job_statuses(open_sid) == ["pending"]


def _ended_conversation_at(client, headers, when) -> str:
    sid = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers).json()["session_id"]
    db_execute(
        "UPDATE chat_sessions SET status = 'ended', ended_at = :when WHERE id = :sid",
        {"when": when, "sid": sid},
    )
    return sid


def test_off_period_boundaries_decide_backfill_eligibility(client, monkeypatch):
    """ended_at is compared against every closed [off_at, on_at) period:
    inside -> never backfilled; before / between / after -> still eligible."""
    monkeypatch.setenv("MINNA_LONGTERM_MEMORY_ENABLED", "1")
    _, headers = login_and_consent(client, phone="+8613800177708")

    client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers)
    client.put("/api/v1/memory/setting", json={"memory_enabled": True}, headers=headers)
    client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers)
    client.put("/api/v1/memory/setting", json={"memory_enabled": True}, headers=headers)
    first, second = db_rows("parent_memory_off_periods", order_by="off_at")
    assert second["off_at"] >= first["on_at"]

    sids = {
        "before": _ended_conversation_at(client, headers, first["off_at"] - timedelta(seconds=1)),
        "inside_first": _ended_conversation_at(client, headers, first["off_at"]),
        "between": _ended_conversation_at(client, headers, first["on_at"]),
        "inside_second": _ended_conversation_at(client, headers, second["off_at"]),
        "after": _ended_conversation_at(client, headers, second["on_at"]),
    }

    assert mcs.enqueue_ended_sessions() == 3
    queued = {row["session_id"] for row in db_rows("memory_commit_jobs", where="kind = 'commit'")}
    assert queued == {sids["before"], sids["between"], sids["after"]}


def test_repeated_switch_off_keeps_periods_non_overlapping(client):
    """off, off, on: the second off closes the still-open period before it
    opens a new one, so the recorded stretches never overlap and at most one
    is open. A redundant on adds no period."""
    _, headers = login_and_consent(client, phone="+8613800177709")

    client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers)
    client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers)
    first, second = db_rows("parent_memory_off_periods", order_by="off_at")
    assert first["on_at"] == second["off_at"], "the second off closed the first period"
    assert second["on_at"] is None, "exactly one period stays open"

    client.put("/api/v1/memory/setting", json={"memory_enabled": True}, headers=headers)
    client.put("/api/v1/memory/setting", json={"memory_enabled": True}, headers=headers)
    first, second = db_rows("parent_memory_off_periods", order_by="off_at")
    assert first["on_at"] == second["off_at"]
    assert second["on_at"] is not None, "the reopen closed the open period"


def test_open_period_still_excludes_when_the_switch_row_is_gone(client, monkeypatch):
    """A still-open period (``on_at IS NULL``) excludes like a closed one.

    A missing ``parent_memory_settings`` row reads as ON (Spec D-9) — e.g. the
    retention sweep removed it while the parent was switched off. The open
    period is then the only record of the parent's choice and must hold.
    """
    monkeypatch.setenv("MINNA_LONGTERM_MEMORY_ENABLED", "1")
    uid, headers = login_and_consent(client, phone="+8613800177712")
    assert client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers).status_code == 200

    closed_sid = _finish_conversation(client, headers)
    assert _commit_job_statuses(closed_sid) == []
    assert mcs.memory_enabled_for_user(uid) is False

    db_execute("DELETE FROM parent_memory_settings WHERE user_id = :uid", {"uid": uid})
    assert mcs.memory_enabled_for_user(uid) is True  # missing row == ON

    assert mcs.enqueue_ended_sessions() == 0, "the open period must still exclude it"
    assert _commit_job_statuses(closed_sid) == []


def test_unauthenticated_requests_are_rejected(client):
    assert client.get("/api/v1/memory/setting").status_code in (401, 403)
    assert client.put("/api/v1/memory/setting", json={"memory_enabled": False}).status_code in (401, 403)


# ---------------------------------------------------------------------------
# G-18: the return greeting follows the per-parent switch, not the master one.
# The master switch stays OFF here on purpose (tests never set the env) — this
# is exactly the ruling: with memory disabled deployment-wide the per-parent
# choice is still stored and still gates the greeting endpoint.
# ---------------------------------------------------------------------------

def _save_active_plan(client, headers) -> None:
    res = client.post(
        "/api/v1/plans",
        json={
            "session_id": "ses_w16_memset_plan",
            "title": "起床小游戏",
            "detail": "猜动物叫声",
            "opt_in_confirmed": True,
        },
        headers=headers,
    )
    assert res.status_code == 200 and res.json()["saved"] is True


def test_g18_return_greeting_stops_when_parent_switch_off(client):
    _, headers = login_and_consent(client, phone="+8613800177004")
    _save_active_plan(client, headers)

    # The greeting works before the flip (master OFF must NOT block it — G-18).
    assert client.get("/api/v1/plans/return-greeting", headers=headers).json()["has_saved_plan"] is True

    off = client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers)
    assert off.status_code == 200

    greeting = client.get("/api/v1/plans/return-greeting", headers=headers).json()
    assert greeting["has_saved_plan"] is False
    assert greeting["greeting_zh"] is None
    # The plan survives — the parent opted out of hearing it, not keeping it.
    assert client.get("/api/v1/plans", headers=headers).json()["plans"] != []


def test_g18_internal_greeting_stops_when_parent_switch_off(client):
    uid, headers = login_and_consent(client, phone="+8613800177005")
    _save_active_plan(client, headers)

    internal_url = f"/api/v1/internal/plans/return-greeting?user_id={uid}"
    assert client.get(internal_url).json()["has_saved_plan"] is True

    off = client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers)
    assert off.status_code == 200

    assert client.get(internal_url).json() == {
        "has_saved_plan": False, "plan_title": None, "greeting_zh": None,
    }


# ---------------------------------------------------------------------------
# F11 (D-F11-4): a finish racing a switch-off. The race cannot be caught by
# running it often — the two operations are pinned on the exact point where it
# breaks: the finish has read the switch and is paused right before it would
# insert, then the switch-off runs.
# ---------------------------------------------------------------------------


def _wait_until_switch_off_settled(future) -> None:
    """Return once the switch-off either finished (no lock: the defective
    behaviour) or is blocked on our advisory lock (the fix)."""
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if future.done():
            return
        waiting = db_scalar("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted")
        if waiting:
            return
        time.sleep(0.05)


def test_concurrent_switch_off_and_finish_leaves_no_pending_job(client, monkeypatch):
    """D-F11-4: a finish racing a switch-off. Whichever wins, afterwards no
    active commit job may exist for a parent who turned memory off."""
    monkeypatch.setenv("MINNA_LONGTERM_MEMORY_ENABLED", "1")
    uid, _ = login_and_consent(client, phone="+8613800177709")

    read_done, go = threading.Event(), threading.Event()
    real_read = mcs.memory_enabled_for_user

    def paused_read(user_id):
        allowed = real_read(user_id)
        read_done.set()            # the finish has read the switch …
        assert go.wait(timeout=10)  # … and is paused right before it would insert
        return allowed

    monkeypatch.setattr(mcs, "memory_enabled_for_user", paused_read)

    with ThreadPoolExecutor(max_workers=2) as pool:
        finish = pool.submit(
            mcs.enqueue_commit, "ses_w16_memset_race",
            reason_code=mcs.REASON_EXPLICIT_FINISH, user_id=uid, school_id="sz_pilot",
        )
        assert read_done.wait(timeout=10)
        switch_off = pool.submit(mcs.set_memory_enabled, uid, "sz_pilot", False)
        _wait_until_switch_off_settled(switch_off)
        go.set()
        finish.result(timeout=10)
        switch_off.result(timeout=10)

    active = db_scalar(
        "SELECT count(*) FROM memory_commit_jobs WHERE user_id = :uid "
        "AND kind = 'commit' AND status IN ('pending', 'accepted')",
        {"uid": uid},
    )
    assert active == 0, "the race left a pending job behind"
