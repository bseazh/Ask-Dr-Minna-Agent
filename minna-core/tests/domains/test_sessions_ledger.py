"""Domain 4 tests: Queue, First-Utterance Billing, 2-Min Reminder, Idempotent Ledger.

Every case runs against the ``minna_test`` database (Phase 4 dropped the
in-memory backend); the ``pg_*`` cases assert the persistence facts directly.
"""
from __future__ import annotations

import os
import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from minna.db.session import get_engine, get_session_factory
from minna.shared.contracts import AUDIO_CONTINUE_COPY, TWO_MINUTE_REMINDER_COPY
from tests.conftest import login_and_consent


# ---------------------------------------------------------------------------
# T-05-01 · first utterance starts the timer; toolbox pauses / resumes it
# ---------------------------------------------------------------------------


def test_t05_01_timer_starts_on_first_utterance_with_pause_resume(client):
    _, headers = login_and_consent(client, phone="+8613700001001")
    admit = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers)
    assert admit.status_code == 200
    body = admit.json()
    sid = body["session_id"]
    assert body["timer_started"] is False
    assert body["status"] == "ready"

    fu = client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers).json()
    assert fu["status"] == "active"
    assert fu["timer_running"] is True
    assert fu["first_utterance_at"] is not None

    paused = client.post(f"/api/v1/sessions/{sid}/pause", headers=headers).json()
    assert paused["status"] == "paused"
    assert paused["timer_running"] is False

    resumed = client.post(f"/api/v1/sessions/{sid}/resume", headers=headers).json()
    assert resumed["status"] == "active"
    assert resumed["timer_running"] is True

    # Repeating first-utterance never moves the timestamp (single billing start).
    again = client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers).json()
    assert again["first_utterance_at"] == fu["first_utterance_at"]
    assert again["timer_running"] is True

    # L2 web voice never starts a paid timer, even after the first utterance.
    l2 = client.post("/api/v1/sessions/admit", json={"mode": "audio_only"}, headers=headers).json()
    l2_fu = client.post(
        f"/api/v1/sessions/{l2['session_id']}/first-utterance", headers=headers
    ).json()
    assert l2_fu["status"] == "active"
    assert l2_fu["timer_running"] is False


# ---------------------------------------------------------------------------
# F12 · session state guards (D-F12-5 / N13 / D-F12-4 tick half)
# ---------------------------------------------------------------------------


def test_pause_resume_rejected_on_ended_session(client):
    """D-F12-5 + N13 + D-F12-4 (parent surface): an ENDED session is frozen.

    pause / resume / tick / first-utterance all answer 409
    ``INVALID_SESSION_STATE`` carrying the current status, and none of them
    writes a single column (an ENDED session must never resume to ACTIVE, a
    tick on it must never flip it to degraded_audio).
    """
    from db_helpers import db_execute, db_rows

    _, headers = login_and_consent(client, phone="+8613700001401")
    sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers
    ).json()["session_id"]
    client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)
    # The honest fixture for "already ended": force the terminal state directly.
    db_execute("UPDATE chat_sessions SET status = 'ended' WHERE id = :sid", {"sid": sid})
    before = db_rows("chat_sessions", where="id = :sid", params={"sid": sid})[0]

    pause = client.post(f"/api/v1/sessions/{sid}/pause", headers=headers)
    resume = client.post(f"/api/v1/sessions/{sid}/resume", headers=headers)
    # elapsed 1300 on a 1200s balance would project 0 -> the bug wrote degraded_audio.
    tick = client.post(f"/api/v1/sessions/{sid}/tick?elapsed_seconds=1300", headers=headers)
    utterance = client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)

    for res in (pause, resume, tick, utterance):
        assert res.status_code == 409, res.text
        assert res.json()["detail"] == {"code": "INVALID_SESSION_STATE", "current": "ended"}

    after = db_rows("chat_sessions", where="id = :sid", params={"sid": sid})[0]
    assert after == before  # not one column moved


def test_tick_rejected_on_ended_session_internal(client, monkeypatch):
    """D-F12-4/D-F12-5 (engine surface): the internal variants follow the same
    rule — tick / pause / resume / first-utterance on an ENDED session all 409
    and write nothing (the engine hook cannot resurrect a settled session)."""
    from db_helpers import db_execute, db_rows

    token_headers = _internal_headers(monkeypatch)
    user_id, headers = login_and_consent(client, phone="+8613700001402")
    sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers
    ).json()["session_id"]
    client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)
    db_execute("UPDATE chat_sessions SET status = 'ended' WHERE id = :sid", {"sid": sid})
    before = db_rows("chat_sessions", where="id = :sid", params={"sid": sid})[0]

    tick = client.post(
        f"/api/v1/internal/sessions/{sid}/tick",
        json={"session_id": sid, "user_id": user_id, "elapsed_seconds": 1300},
        headers=token_headers,
    )
    pause = client.post(
        f"/api/v1/internal/sessions/{sid}/pause",
        json={"session_id": sid, "user_id": user_id},
        headers=token_headers,
    )
    resume = client.post(
        f"/api/v1/internal/sessions/{sid}/resume",
        json={"session_id": sid, "user_id": user_id},
        headers=token_headers,
    )
    utterance = client.post(
        f"/api/v1/internal/sessions/{sid}/first-utterance",
        json={"session_id": sid, "user_id": user_id},
        headers=token_headers,
    )

    for res in (tick, pause, resume, utterance):
        assert res.status_code == 409, res.text
        assert res.json()["detail"] == {"code": "INVALID_SESSION_STATE", "current": "ended"}

    after = db_rows("chat_sessions", where="id = :sid", params={"sid": sid})[0]
    assert after == before  # not one column moved


def test_active_paused_roundtrip_still_works(client):
    """Review-focus 3 (control): repeated legal ACTIVE<->PAUSED roundtrips are
    untouched by the new guards — pause only ever fires from ACTIVE and resume
    from PAUSED, several times in one session."""
    _, headers = login_and_consent(client, phone="+8613700001403")
    sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers
    ).json()["session_id"]
    fu = client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers).json()
    assert fu["status"] == "active"

    for _ in range(3):
        paused = client.post(f"/api/v1/sessions/{sid}/pause", headers=headers)
        assert paused.status_code == 200, paused.text
        assert paused.json()["status"] == "paused"
        assert paused.json()["timer_running"] is False
        resumed = client.post(f"/api/v1/sessions/{sid}/resume", headers=headers)
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["status"] == "active"
        assert resumed.json()["timer_running"] is True

    from db_helpers import db_scalar

    assert db_scalar("SELECT status FROM chat_sessions WHERE id = :sid", {"sid": sid}) == "active"


# ---------------------------------------------------------------------------
# T-05-02 · the 2-minute spoken reminder fires exactly once
# ---------------------------------------------------------------------------


def test_t05_02_two_minute_reminder_fires_exactly_once(client):
    _, headers = login_and_consent(client, phone="+8613700001002")  # 1200s welcome grant
    sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers
    ).json()["session_id"]
    client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)

    early = client.post(
        f"/api/v1/sessions/{sid}/tick?elapsed_seconds=1000", headers=headers
    ).json()
    assert early["projected_remaining_seconds"] == 200
    assert early["two_minute_reminder"] is None

    warned = client.post(
        f"/api/v1/sessions/{sid}/tick?elapsed_seconds=1100", headers=headers
    ).json()
    assert warned["projected_remaining_seconds"] == 100
    assert warned["two_minute_reminder"] == TWO_MINUTE_REMINDER_COPY
    from db_helpers import db_scalar

    assert db_scalar("SELECT warning_2min_sent FROM chat_sessions WHERE id = :sid", {"sid": sid}) is True

    again = client.post(
        f"/api/v1/sessions/{sid}/tick?elapsed_seconds=1150", headers=headers
    ).json()
    assert again["two_minute_reminder"] is None
    assert again["degrade_to_audio"] is False


def test_t05_02b_reminder_after_balance_already_dropped(client):
    """Same contract when the allowance is already below 1200s (grant + one hangup)."""
    _, headers = login_and_consent(client, phone="+8613700001002")
    first = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers
    ).json()["session_id"]
    client.post(f"/api/v1/sessions/{first}/finish", json={"billable_seconds": 1000}, headers=headers)

    sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers
    ).json()["session_id"]
    client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)
    # 1200 - 1000 = 200s left; 100s of talk crosses the 120s boundary.
    warned = client.post(
        f"/api/v1/sessions/{sid}/tick?elapsed_seconds=100", headers=headers
    ).json()
    assert warned["projected_remaining_seconds"] == 100
    assert warned["two_minute_reminder"] == TWO_MINUTE_REMINDER_COPY
    again = client.post(
        f"/api/v1/sessions/{sid}/tick?elapsed_seconds=150", headers=headers
    ).json()
    assert again["two_minute_reminder"] is None


# ---------------------------------------------------------------------------
# D-F12-1 · the exact 120/121 boundary and the first-tick-zero case
# ---------------------------------------------------------------------------


def test_two_minute_boundary_120_vs_121(client):
    """D-F12-1 (characterization): the reminder window is closed on both ends —
    projected 121 (one second above) stays silent, projected exactly 120 fires
    once and latches ``warning_2min_sent``, and any later tick stays silent."""
    _, headers = login_and_consent(client, phone="+8613700001101")  # 1200s welcome grant
    sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers
    ).json()["session_id"]
    client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)
    from db_helpers import db_scalar

    # 1200 - 1079 = 121 remaining: a second above the window — no reminder, no latch.
    early = client.post(
        f"/api/v1/sessions/{sid}/tick?elapsed_seconds=1079", headers=headers
    ).json()
    assert early["projected_remaining_seconds"] == 121
    assert early["two_minute_reminder"] is None
    assert early["degrade_to_audio"] is False
    assert (
        db_scalar("SELECT warning_2min_sent FROM chat_sessions WHERE id = :sid", {"sid": sid})
        is False
    )

    # 1200 - 1080 = 120 remaining: the closed end of the window — fires exactly once.
    warned = client.post(
        f"/api/v1/sessions/{sid}/tick?elapsed_seconds=1080", headers=headers
    ).json()
    assert warned["projected_remaining_seconds"] == 120
    assert warned["two_minute_reminder"] == TWO_MINUTE_REMINDER_COPY
    assert warned["degrade_to_audio"] is False
    assert (
        db_scalar("SELECT warning_2min_sent FROM chat_sessions WHERE id = :sid", {"sid": sid})
        is True
    )

    # Latched: a later tick inside the window never repeats the reminder.
    again = client.post(
        f"/api/v1/sessions/{sid}/tick?elapsed_seconds=1085", headers=headers
    ).json()
    assert again["projected_remaining_seconds"] == 115
    assert again["two_minute_reminder"] is None
    assert again["degrade_to_audio"] is False


def test_first_tick_zero_degrades_without_reminder(client):
    """D-F12-1 (characterization): a first tick that already exhausts the
    balance lands on projected 0 — degrade straight to audio, and never the
    reminder (the 0 case is excluded from the reminder window)."""
    _, headers = login_and_consent(client, phone="+8613700001102")  # 1200s welcome grant
    sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers
    ).json()["session_id"]
    client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)

    burned = client.post(
        f"/api/v1/sessions/{sid}/tick?elapsed_seconds=1200", headers=headers
    ).json()
    assert burned["projected_remaining_seconds"] == 0
    assert burned["two_minute_reminder"] is None
    assert burned["degrade_to_audio"] is True
    assert burned["audio_continue_copy"] == AUDIO_CONTINUE_COPY
    assert burned["status"] == "degraded_audio"

    from db_helpers import db_rows

    row = db_rows("chat_sessions", where="id = :sid", params={"sid": sid})[0]
    assert row["status"] == "degraded_audio"
    assert row["free_audio_offered"] is True
    assert row["warning_2min_sent"] is False  # degrade is not a reminder


# ---------------------------------------------------------------------------
# T-05-03 · repeated finish callbacks deduct exactly once
# ---------------------------------------------------------------------------


def test_t05_03_double_finish_deducts_once_and_returns_same_entry(client):
    _, headers = login_and_consent(client, phone="+8613700001003")
    sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers
    ).json()["session_id"]
    client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)

    f1 = client.post(
        f"/api/v1/sessions/{sid}/finish", json={"billable_seconds": 300}, headers=headers
    ).json()
    f2 = client.post(
        f"/api/v1/sessions/{sid}/finish", json={"billable_seconds": 300}, headers=headers
    ).json()
    f3 = client.post(
        f"/api/v1/sessions/{sid}/finish", json={"billable_seconds": 300}, headers=headers
    ).json()

    assert f1["deducted_seconds"] == 300
    assert f1["remaining_seconds"] == 900
    assert f2["remaining_seconds"] == 900
    assert f3["remaining_seconds"] == 900
    assert f1["ledger_entry_id"] == f2["ledger_entry_id"] == f3["ledger_entry_id"]
    assert f1["ledger_entry_id"]

    from db_helpers import db_rows

    deductions = db_rows("minute_ledger", where="event_type = 'session_deduct'")
    assert len(deductions) == 1
    assert deductions[0]["idempotency_key"] == f"session_deduct:{sid}"
    assert deductions[0]["delta_seconds"] == -300
    assert deductions[0]["balance_after_seconds"] == 900


def test_repeat_finish_keeps_first_deduction(client):
    """D-F12-3: a finish on an already-ENDED session answers 200 with the
    STORED facts — the caller's billable_seconds/end_reason never land,
    ended_at never moves, and minute_ledger keeps exactly the first row."""
    from db_helpers import db_rows

    _, headers = login_and_consent(client, phone="+8613700001404")
    sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers
    ).json()["session_id"]
    client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)

    f1 = client.post(
        f"/api/v1/sessions/{sid}/finish",
        json={"billable_seconds": 300, "end_reason": "user_hangup"},
        headers=headers,
    ).json()
    assert f1["status"] == "ended"
    assert f1["deducted_seconds"] == 300
    after_first = db_rows("chat_sessions", where="id = :sid", params={"sid": sid})[0]

    f2 = client.post(
        f"/api/v1/sessions/{sid}/finish",
        json={"billable_seconds": 999, "end_reason": "engine_teardown"},
        headers=headers,
    )
    f3 = client.post(
        f"/api/v1/sessions/{sid}/finish",
        json={"billable_seconds": -5, "end_reason": "timeout"},
        headers=headers,
    )
    assert f2.status_code == 200, f2.text
    assert f3.status_code == 200, f3.text
    assert f2.json()["deducted_seconds"] == 300  # stored value, not the caller's 999
    assert f3.json()["deducted_seconds"] == 300  # stored value, never the -5
    assert f2.json()["ledger_entry_id"] == f1["ledger_entry_id"]
    assert f3.json()["ledger_entry_id"] == f1["ledger_entry_id"]
    assert f2.json()["remaining_seconds"] == 900
    assert f3.json()["remaining_seconds"] == 900

    after = db_rows("chat_sessions", where="id = :sid", params={"sid": sid})[0]
    assert after == after_first  # ended_at / billable_seconds / end_reason untouched

    deductions = db_rows("minute_ledger", where="event_type = 'session_deduct'")
    assert len(deductions) == 1
    assert deductions[0]["idempotency_key"] == f"session_deduct:{sid}"
    assert deductions[0]["delta_seconds"] == -300


def test_repeat_finish_keeps_first_deduction_internal(client, monkeypatch):
    """D-F12-3 (engine surface): the internal finish follows the same rule —
    a repeat teardown echoes the stored billable_seconds, rewrites no column
    and leaves the single ledger row from the first finish alone."""
    from db_helpers import db_rows

    token_headers = _internal_headers(monkeypatch)
    user_id, headers = login_and_consent(client, phone="+8613700001405")
    sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers
    ).json()["session_id"]
    client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)

    f1 = client.post(
        f"/api/v1/internal/sessions/{sid}/finish",
        json={"session_id": sid, "user_id": user_id, "billable_seconds": 300},
        headers=token_headers,
    ).json()
    assert f1["status"] == "ended"
    assert f1["deducted_seconds"] == 300
    after_first = db_rows("chat_sessions", where="id = :sid", params={"sid": sid})[0]

    f2 = client.post(
        f"/api/v1/internal/sessions/{sid}/finish",
        json={
            "session_id": sid,
            "user_id": user_id,
            "billable_seconds": 999,
            "end_reason": "timeout",
        },
        headers=token_headers,
    )
    f3 = client.post(
        f"/api/v1/internal/sessions/{sid}/finish",
        json={
            "session_id": sid,
            "user_id": user_id,
            "billable_seconds": -5,
            "end_reason": "user_hangup",
        },
        headers=token_headers,
    )
    assert f2.status_code == 200, f2.text
    assert f3.status_code == 200, f3.text
    assert f2.json()["deducted_seconds"] == 300
    assert f3.json()["deducted_seconds"] == 300
    assert f2.json()["ledger_entry_id"] == f1["ledger_entry_id"]
    assert f3.json()["ledger_entry_id"] == f1["ledger_entry_id"]

    after = db_rows("chat_sessions", where="id = :sid", params={"sid": sid})[0]
    assert after == after_first  # ended_at / billable_seconds / end_reason untouched

    deductions = db_rows("minute_ledger", where="event_type = 'session_deduct'")
    assert len(deductions) == 1
    assert deductions[0]["idempotency_key"] == f"session_deduct:{sid}"
    assert deductions[0]["delta_seconds"] == -300


# ---------------------------------------------------------------------------
# T-05-04 · real queueing with an injectable concurrency cap
# ---------------------------------------------------------------------------


def test_t05_04_queue_position_with_injectable_concurrency_cap(client, monkeypatch):
    monkeypatch.setenv("MINNA_MAX_CONCURRENT_AVATAR", "1")
    _, h1 = login_and_consent(client, phone="+8613700002001")
    _, h2 = login_and_consent(client, phone="+8613700002002")

    assert (
        client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h1).json()[
            "status"
        ]
        == "ready"
    )
    queued = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h2).json()
    assert queued["status"] == "queued"
    assert queued["queue_position"] == 1
    # Asking again keeps the same slot instead of jumping the queue.
    assert (
        client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h2).json()[
            "queue_position"
        ]
        == 1
    )
    # The active parent cannot open a second concurrent avatar session.
    dup = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h1)
    assert dup.status_code == 409
    assert dup.json()["detail"]["code"] == "DUPLICATE_ACTIVE_SESSION"


def test_t05_04b_third_parent_queues_with_default_cap(client):
    _, h1 = login_and_consent(client, phone="+8613700002001")
    _, h2 = login_and_consent(client, phone="+8613700002002")
    _, h3 = login_and_consent(client, phone="+8613700002003")

    assert client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h1).json()["status"] == "ready"
    assert client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h2).json()["status"] == "ready"
    q = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h3).json()
    assert q["status"] == "queued"
    assert q["queue_position"] == 1


def test_queue_me_cancel_and_slot_reuse_memory(client, monkeypatch):
    """PR #20 increment: queue/me status, explicit cancel, and a re-admit that
    reuses the freed slot without leaving stale queue entries.

    Phase 4: the queued entry is a real ``chat_sessions`` row, so ``queue/me``
    carries its session id and cancel returns that same id.
    """
    from db_helpers import db_scalar

    monkeypatch.setenv("MINNA_MAX_CONCURRENT_AVATAR", "1")
    _, h1 = login_and_consent(client, phone="+8613700002021")
    _, h2 = login_and_consent(client, phone="+8613700002022")

    r1 = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h1).json()
    assert r1["status"] == "ready"
    queued = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h2).json()
    assert queued["status"] == "queued"
    me = client.get("/api/v1/sessions/queue/me", headers=h2).json()
    assert me["status"] == "queued"
    assert me["session_id"] == queued["session_id"]
    assert me["queue_position"] == 1

    # Explicit cancel drops the row; repeating it is a clean no-op.
    cancelled = client.post("/api/v1/sessions/queue/cancel", json={}, headers=h2).json()
    assert cancelled == {"cancelled": True, "session_id": queued["session_id"]}
    assert client.post("/api/v1/sessions/queue/cancel", json={}, headers=h2).json()["cancelled"] is False
    assert client.get("/api/v1/sessions/queue/me", headers=h2).json()["status"] == "none"
    assert db_scalar("SELECT count(*) FROM chat_sessions WHERE status = 'queued'") == 0

    # Once h1 hangs up, h2 re-admits into the freed slot — and no stale queue
    # entry survives to inflate anyone else's position.
    client.post(f"/api/v1/sessions/{r1['session_id']}/finish", json={"billable_seconds": 0}, headers=h1)
    r2 = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h2).json()
    assert r2["status"] == "ready"
    assert db_scalar("SELECT count(*) FROM chat_sessions WHERE status = 'queued'") == 0


# ---------------------------------------------------------------------------
# T-05-05 · L1/L2 are free; a zero balance degrades into free web voice
# ---------------------------------------------------------------------------


def test_t05_05_l1_l2_free_and_zero_balance_degrades_to_audio(client):
    _, headers = login_and_consent(client, phone="+8613700001004")
    for mode in ("text", "audio_only"):
        admit = client.post("/api/v1/sessions/admit", json={"mode": mode}, headers=headers).json()
        assert admit["status"] == "ready"
        if mode == "audio_only":
            assert admit["free_notice_zh"]
        end = client.post(
            f"/api/v1/sessions/{admit['session_id']}/finish",
            json={"billable_seconds": 300},
            headers=headers,
        ).json()
        assert end["deducted_seconds"] == 0
        assert end["ledger_entry_id"] is None
        assert end["remaining_seconds"] == 1200

    from db_helpers import db_rows

    assert db_rows("minute_ledger", where="event_type = 'session_deduct'") == []

    # L3 burns the whole allowance, then the next avatar request degrades to free audio.
    sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers
    ).json()["session_id"]
    client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)
    end = client.post(
        f"/api/v1/sessions/{sid}/finish", json={"billable_seconds": 1200}, headers=headers
    ).json()
    assert end["deducted_seconds"] == 1200
    assert end["remaining_seconds"] == 0

    degraded = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers)
    assert degraded.status_code == 200
    body = degraded.json()
    assert body["status"] == "degraded_audio"
    assert body["copy_zh"] == AUDIO_CONTINUE_COPY
    assert body["suggested_action"] == "continue_audio_chat"


# ---------------------------------------------------------------------------
# Wave 2 · persisted conversation turns (chat_messages seam for the L2 page)
# ---------------------------------------------------------------------------


def test_session_messages_persist_with_ownership_gate(client):
    _, headers = login_and_consent(client, phone="+8613700001005")
    sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "audio_only"}, headers=headers
    ).json()["session_id"]

    parent_msg = client.post(
        f"/api/v1/sessions/{sid}/messages",
        json={"role": "parent", "content": "  孩子早上不肯起床怎么办  "},
        headers=headers,
    ).json()
    assert parent_msg["persisted"] is True
    assert parent_msg["role"] == "parent"
    assert parent_msg["content"] == "孩子早上不肯起床怎么办"
    assert parent_msg["message_id"]

    doctor_msg = client.post(
        f"/api/v1/sessions/{sid}/messages",
        json={"role": "doctor", "content": "我们先从早晨的第一件事聊起。"},
        headers=headers,
    ).json()
    assert doctor_msg["role"] == "doctor"

    from db_helpers import db_rows

    messages = db_rows("chat_messages", where="session_id = :sid", params={"sid": sid})
    assert [m["role"] for m in messages] == ["parent", "doctor"]
    assert all(m["user_id"] for m in messages)

    # Empty content is rejected, foreign sessions look like missing ones.
    empty = client.post(
        f"/api/v1/sessions/{sid}/messages", json={"content": "   "}, headers=headers
    )
    assert empty.status_code == 400
    assert empty.json()["detail"]["code"] == "EMPTY_MESSAGE"

    _, other_headers = login_and_consent(client, phone="+8613700001006")
    foreign = client.post(
        f"/api/v1/sessions/{sid}/messages", json={"content": "hi"}, headers=other_headers
    )
    assert foreign.status_code == 404
    assert foreign.json()["detail"]["code"] == "SESSION_NOT_FOUND"

    # The consent gate still applies to the new endpoint.
    _, unconsented = login_and_consent(client, phone="+8613700001007", accept_consent=False)
    assert (
        client.post(
            f"/api/v1/sessions/{sid}/messages", json={"content": "hi"}, headers=unconsented
        ).status_code
        == 403
    )


def test_ledger_me_lists_append_only_entries(client):
    _, headers = login_and_consent(client, phone="+8613700001008")
    sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers
    ).json()["session_id"]
    client.post(
        f"/api/v1/sessions/{sid}/finish", json={"billable_seconds": 200}, headers=headers
    )
    body = client.get("/api/v1/ledger/me", headers=headers).json()
    assert body["remaining_seconds"] == 1000
    assert [e["event_type"] for e in body["entries"]] == ["monthly_grant", "session_deduct"]
    assert body["entries"][1]["delta_seconds"] == -200


# ---------------------------------------------------------------------------
# Wave 2 · PostgreSQL backend (chat_sessions / chat_messages / minute_ledger)
# ---------------------------------------------------------------------------

# (table, owner column) pairs enabling a full teardown of self-created rows.
_PG_TABLES_BY_USER: tuple[tuple[str, str], ...] = (
    ("minute_ledger", "user_id"),
    ("chat_messages", "user_id"),
    ("chat_sessions", "user_id"),
    ("consent_records", "user_id"),
    ("user_identities", "user_id"),
    ("users", "id"),
)


def _pg_phone() -> str:
    """Unique phone per test so reruns never collide with the UNIQUE key."""
    # E.164 requires digits: a hex suffix would be rejected as an invalid phone.
    return f"+86137{uuid.uuid4().int % 10**8:08d}"


@pytest.fixture()
def pg_backend():
    """Route the app to PostgreSQL for the duration of one test."""
    try:
        with get_session_factory()() as session:
            session.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - local PG not running
        pytest.skip(f"postgres unavailable: {exc}")
    yield


@pytest.fixture()
def pg_users(pg_backend):
    """Track user ids created by the test and purge every related PG row."""
    created: list[str] = []
    yield created
    if not created:
        return
    ids = list(dict.fromkeys(created))
    with get_engine().begin() as conn:
        # minute_ledger is append-only by trigger; lift the guard only inside
        # this transaction so test rows can be removed, then restore it.
        conn.exec_driver_sql(
            "ALTER TABLE minute_ledger DISABLE TRIGGER trg_minute_ledger_append_only"
        )
        try:
            for table, column in _PG_TABLES_BY_USER:
                conn.execute(
                    text(f"DELETE FROM {table} WHERE {column} = ANY(:ids)"),
                    {"ids": ids},
                )
        finally:
            conn.exec_driver_sql(
                "ALTER TABLE minute_ledger ENABLE TRIGGER trg_minute_ledger_append_only"
            )


def _pg_login_and_consent(client, created: list[str]) -> dict[str, str]:
    body = client.post(
        "/api/v1/auth/sms/verify", json={"phone_e164": _pg_phone(), "otp_code": "123456"}
    ).json()
    created.append(body["user_id"])
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    assert client.post("/api/v1/consent/accept", json={}, headers=headers).status_code == 200
    return headers


def test_pg_sessions_and_messages_persist_with_idempotent_finish(client, pg_users):
    """L2 saves session + messages rows for free; L3 finish deducts exactly once."""
    headers = _pg_login_and_consent(client, pg_users)

    # L2 web voice: free stage, both turns land in chat_messages.
    l2 = client.post("/api/v1/sessions/admit", json={"mode": "audio_only"}, headers=headers).json()
    assert l2["status"] == "ready"
    assert l2["remaining_seconds"] == 1200
    assert l2["timer_started"] is False
    sid = l2["session_id"]
    first = client.post(
        f"/api/v1/sessions/{sid}/messages",
        json={"role": "parent", "content": "孩子早上不肯起床怎么办"},
        headers=headers,
    ).json()
    assert first["persisted"] is True
    second = client.post(
        f"/api/v1/sessions/{sid}/messages",
        json={"role": "doctor", "content": "我们先从早晨的第一件事聊起。"},
        headers=headers,
    ).json()
    assert second["persisted"] is True

    l2_end = client.post(
        f"/api/v1/sessions/{sid}/finish", json={"billable_seconds": 300}, headers=headers
    ).json()
    assert l2_end["deducted_seconds"] == 0
    assert l2_end["ledger_entry_id"] is None
    assert l2_end["remaining_seconds"] == 1200

    # L3 hangup writes one append-only deduction; a repeated finish reuses it.
    l3 = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers).json()
    l3_sid = l3["session_id"]
    fu = client.post(f"/api/v1/sessions/{l3_sid}/first-utterance", headers=headers).json()
    assert fu["timer_running"] is True
    f1 = client.post(
        f"/api/v1/sessions/{l3_sid}/finish", json={"billable_seconds": 300}, headers=headers
    ).json()
    f2 = client.post(
        f"/api/v1/sessions/{l3_sid}/finish", json={"billable_seconds": 300}, headers=headers
    ).json()
    assert f1["deducted_seconds"] == 300
    assert f1["ledger_entry_id"] == f2["ledger_entry_id"]
    assert f1["remaining_seconds"] == f2["remaining_seconds"] == 900

    with get_session_factory()() as session:
        session_row = session.execute(
            text(
                "SELECT mode, status, billable_seconds, warning_2min_sent, "
                "(started_at IS NOT NULL) AS started, first_utterance_at IS NOT NULL "
                "FROM chat_sessions WHERE id = :sid"
            ),
            {"sid": l3_sid},
        ).first()
        l2_row = session.execute(
            text("SELECT mode, status, billable_seconds FROM chat_sessions WHERE id = :sid"),
            {"sid": sid},
        ).first()
        messages = session.execute(
            text(
                "SELECT role, content FROM chat_messages WHERE session_id = :sid "
                "ORDER BY created_at, id"
            ),
            {"sid": sid},
        ).all()
        ledger = session.execute(
            text(
                "SELECT delta_seconds, balance_after_seconds, idempotency_key "
                "FROM minute_ledger WHERE user_id = :uid ORDER BY created_at, id"
            ),
            {"uid": pg_users[0]},
        ).all()

    assert tuple(session_row) == ("avatar_video", "ended", 300, False, True, True)
    assert tuple(l2_row) == ("audio_only", "ended", 0)
    assert [tuple(m) for m in messages] == [
        ("parent", "孩子早上不肯起床怎么办"),
        ("doctor", "我们先从早晨的第一件事聊起。"),
    ]
    # Welcome grant + the single L3 deduction; the L2 finish added no ledger row.
    assert [tuple(row) for row in ledger] == [
        (1200, 1200, f"grant:{pg_users[0]}:initial"),
        (-300, 900, f"session_deduct:{l3_sid}"),
    ]
    assert client.get("/api/v1/ledger/me", headers=headers).json()["remaining_seconds"] == 900


def test_pg_state_machine_and_zero_balance_degrade(client, pg_users):
    """Timer chain, 2-min reminder and degraded_audio all read back from PG rows."""
    headers = _pg_login_and_consent(client, pg_users)
    sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers
    ).json()["session_id"]
    fu = client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers).json()
    assert fu["status"] == "active"
    assert fu["timer_running"] is True
    assert fu["first_utterance_at"]
    # Repeating the call never moves the single billing start timestamp.
    assert (
        client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers).json()[
            "first_utterance_at"
        ]
        == fu["first_utterance_at"]
    )
    assert client.post(f"/api/v1/sessions/{sid}/pause", headers=headers).json()["timer_running"] is False
    assert client.post(f"/api/v1/sessions/{sid}/resume", headers=headers).json()["timer_running"] is True

    tick = client.post(
        f"/api/v1/sessions/{sid}/tick?elapsed_seconds=1100", headers=headers
    ).json()
    assert tick["two_minute_reminder"] == TWO_MINUTE_REMINDER_COPY
    again = client.post(
        f"/api/v1/sessions/{sid}/tick?elapsed_seconds=1150", headers=headers
    ).json()
    assert again["two_minute_reminder"] is None

    # Burn the allowance -> the next avatar request degrades into free web voice.
    client.post(
        f"/api/v1/sessions/{sid}/finish", json={"billable_seconds": 1200}, headers=headers
    )
    degraded = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers
    ).json()
    assert degraded["status"] == "degraded_audio"
    assert degraded["copy_zh"] == AUDIO_CONTINUE_COPY

    with get_session_factory()() as session:
        row = session.execute(
            text(
                "SELECT status, warning_2min_sent, billable_seconds, "
                "(free_audio_offered) FROM chat_sessions WHERE id = :sid"
            ),
            {"sid": sid},
        ).first()
    assert tuple(row) == ("ended", True, 1200, False)


def test_pg_queue_when_avatar_concurrency_is_full(client, pg_users):
    """M9 counts chat_sessions rows: the third parent queues at position 1."""
    h1 = _pg_login_and_consent(client, pg_users)
    h2 = _pg_login_and_consent(client, pg_users)
    h3 = _pg_login_and_consent(client, pg_users)

    r1 = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h1).json()
    r2 = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h2).json()
    assert r1["status"] == "ready"
    assert r2["status"] == "ready"

    queued = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h3).json()
    assert queued["status"] == "queued"
    assert queued["queue_position"] == 1
    assert queued["session_id"]
    # Repeating the request keeps the same queue slot.
    assert (
        client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h3).json()[
            "queue_position"
        ]
        == 1
    )
    # A parent with a live avatar session cannot start a second one.
    dup = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h1)
    assert dup.status_code == 409
    assert dup.json()["detail"]["code"] == "DUPLICATE_ACTIVE_SESSION"

    with get_session_factory()() as session:
        row = session.execute(
            text("SELECT status, queued_position FROM chat_sessions WHERE id = :sid"),
            {"sid": queued["session_id"]},
        ).first()
        active = session.execute(
            text(
                "SELECT count(*) FROM chat_sessions WHERE mode = 'avatar_video' "
                "AND status = ANY(:statuses)"
            ),
            {"statuses": ["ready", "active", "paused"]},
        ).scalar_one()
    assert tuple(row) == ("queued", 1)
    assert active == 2


def test_pg_queue_cancel_fifo_promotion_and_queue_me(client, pg_users):
    """PR #20 increment (PG mode): cancel ends the queued row, the hangup hook
    promotes the FIFO head, and queue/me hands the promoted session back."""
    h1 = _pg_login_and_consent(client, pg_users)
    h2 = _pg_login_and_consent(client, pg_users)
    h3 = _pg_login_and_consent(client, pg_users)
    h4 = _pg_login_and_consent(client, pg_users)

    r1 = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h1).json()
    r2 = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h2).json()
    assert r1["status"] == "ready"
    assert r2["status"] == "ready"
    q3 = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h3).json()
    q4 = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h4).json()
    assert (q3["status"], q3["queue_position"]) == ("queued", 1)
    assert (q4["status"], q4["queue_position"]) == ("queued", 2)

    me4 = client.get("/api/v1/sessions/queue/me", headers=h4).json()
    assert me4 == {"status": "queued", "session_id": q4["session_id"], "queue_position": 2}

    # h3 leaves the queue: the row is ENDED, h4 advances to position 1.
    c3 = client.post("/api/v1/sessions/queue/cancel", json={}, headers=h3).json()
    assert c3 == {"cancelled": True, "session_id": q3["session_id"]}
    assert client.post("/api/v1/sessions/queue/cancel", json={}, headers=h3).json()["cancelled"] is False
    with get_session_factory()() as session:
        status = session.execute(
            text("SELECT status FROM chat_sessions WHERE id = :sid"),
            {"sid": q3["session_id"]},
        ).scalar_one()
    assert status == "ended"
    assert client.get("/api/v1/sessions/queue/me", headers=h4).json()["queue_position"] == 1

    # h1 hangs up -> the finish hook promotes the FIFO head (h4) in place.
    client.post(f"/api/v1/sessions/{r1['session_id']}/finish", json={"billable_seconds": 0}, headers=h1)
    with get_session_factory()() as session:
        row = session.execute(
            text("SELECT status, queued_position FROM chat_sessions WHERE id = :sid"),
            {"sid": q4["session_id"]},
        ).first()
    assert tuple(row) == ("ready", None)
    me4_after = client.get("/api/v1/sessions/queue/me", headers=h4).json()
    assert me4_after == {"status": "ready", "session_id": q4["session_id"], "queue_position": None}
    # No orphan: h4 holds exactly one non-ended avatar row (the promoted one).
    with get_session_factory()() as session:
        uid = session.execute(
            text("SELECT user_id FROM chat_sessions WHERE id = :sid"),
            {"sid": q4["session_id"]},
        ).scalar_one()
        live = session.execute(
            text(
                "SELECT count(*) FROM chat_sessions WHERE user_id = :uid "
                "AND mode = 'avatar_video' AND status <> 'ended'"
            ),
            {"uid": uid},
        ).scalar_one()
    assert live == 1


# ---------------------------------------------------------------------------
# Wave 3 · internal callbacks fired by the Go engine hooks (Spec 05 Step 3)
# ---------------------------------------------------------------------------

_INTERNAL = {"X-Internal-Token": "wave3-internal-token"}


def _internal_headers(monkeypatch, token="wave3-internal-token") -> dict[str, str]:
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", token)
    return {"X-Internal-Token": token}


def test_internal_surface_disabled_without_token(client, monkeypatch):
    """Unset/empty MINNA_CORE_INTERNAL_TOKEN keeps the surface closed (503)."""
    monkeypatch.delenv("MINNA_CORE_INTERNAL_TOKEN", raising=False)
    res = client.post(
        "/api/v1/internal/sessions/admit",
        json={"session_id": "engine-1", "user_id": "u"},
    )
    assert res.status_code == 503
    assert res.json()["detail"]["code"] == "INTERNAL_AUTH_DISABLED"

    empty = client.post(
        "/api/v1/internal/sessions/admit",
        json={"session_id": "engine-1", "user_id": "u"},
        headers={"X-Internal-Token": "   "},
    )
    assert empty.status_code == 503


def test_internal_surface_rejects_wrong_token(client, monkeypatch):
    _internal_headers(monkeypatch)
    res = client.post(
        "/api/v1/internal/sessions/admit",
        json={"session_id": "engine-1", "user_id": "u"},
        headers={"X-Internal-Token": "not-the-token"},
    )
    assert res.status_code == 401
    assert res.json()["detail"]["code"] == "INTERNAL_AUTH_INVALID"


def test_internal_full_chain_admit_to_finish_is_idempotent(client, monkeypatch):
    """Hook chain ①→④: admit, first utterance, pause, resume, finish once."""
    token_headers = _internal_headers(monkeypatch)
    user_id, parent_headers = login_and_consent(client, phone="+8613700003001")

    admit = client.post(
        "/api/v1/internal/sessions/admit",
        json={"session_id": "engine-ses-1", "user_id": user_id},
        headers=token_headers,
    ).json()
    assert admit["session_id"] == "engine-ses-1"
    assert admit["status"] == "ready"
    assert admit["timer_started"] is False
    assert admit["remaining_seconds"] == 1200

    # Re-admitting the same engine session never creates a second row.
    again = client.post(
        "/api/v1/internal/sessions/admit",
        json={"session_id": "engine-ses-1", "user_id": user_id},
        headers=token_headers,
    ).json()
    from db_helpers import db_scalar

    assert again["status"] == "ready"
    assert db_scalar(
        "SELECT count(*) FROM chat_sessions WHERE mode = 'avatar_video'"
    ) == 1

    fu = client.post(
        "/api/v1/internal/sessions/engine-ses-1/first-utterance",
        json={"session_id": "engine-ses-1", "user_id": user_id},
        headers=token_headers,
    ).json()
    assert fu["status"] == "active"
    assert fu["timer_running"] is True
    assert fu["first_utterance_at"] is not None

    paused = client.post(
        "/api/v1/internal/sessions/engine-ses-1/pause",
        json={"session_id": "engine-ses-1", "user_id": user_id},
        headers=token_headers,
    ).json()
    assert paused["status"] == "paused"
    assert paused["timer_running"] is False

    resumed = client.post(
        "/api/v1/internal/sessions/engine-ses-1/resume",
        json={"session_id": "engine-ses-1", "user_id": user_id},
        headers=token_headers,
    ).json()
    assert resumed["status"] == "active"
    assert resumed["timer_running"] is True

    f1 = client.post(
        "/api/v1/internal/sessions/engine-ses-1/finish",
        json={"session_id": "engine-ses-1", "user_id": user_id, "billable_seconds": 300},
        headers=token_headers,
    ).json()
    f2 = client.post(
        "/api/v1/internal/sessions/engine-ses-1/finish",
        json={"session_id": "engine-ses-1", "user_id": user_id, "billable_seconds": 300},
        headers=token_headers,
    ).json()
    assert f1["status"] == "ended"
    assert f1["deducted_seconds"] == 300
    assert f1["remaining_seconds"] == f2["remaining_seconds"] == 900
    assert f1["ledger_entry_id"] == f2["ledger_entry_id"]

    from db_helpers import db_rows

    deductions = db_rows("minute_ledger", where="event_type = 'session_deduct'")
    assert len(deductions) == 1
    assert deductions[0]["idempotency_key"] == "session_deduct:engine-ses-1"

    # The parent-facing ledger view sees the engine-settled deduction.
    mine = client.get("/api/v1/ledger/me", headers=parent_headers).json()
    assert mine["remaining_seconds"] == 900


def test_internal_admit_gates_duplicate_and_degraded_balance(client, monkeypatch):
    """M9 duplicate gate and zero-balance degrade mirror the parent endpoint."""
    token_headers = _internal_headers(monkeypatch)
    user_id, _ = login_and_consent(client, phone="+8613700003002")

    assert (
        client.post(
            "/api/v1/internal/sessions/admit",
            json={"session_id": "engine-ses-a", "user_id": user_id},
            headers=token_headers,
        ).json()["status"]
        == "ready"
    )
    dup = client.post(
        "/api/v1/internal/sessions/admit",
        json={"session_id": "engine-ses-b", "user_id": user_id},
        headers=token_headers,
    )
    assert dup.status_code == 409
    assert dup.json()["detail"]["code"] == "DUPLICATE_ACTIVE_SESSION"

    # Burn the whole allowance, then the next engine admit degrades to audio.
    _, parent_headers = login_and_consent(client, phone="+8613700003002")
    client.post(
        "/api/v1/sessions/engine-ses-a/finish",
        json={"billable_seconds": 1200},
        headers=parent_headers,
    )
    degraded = client.post(
        "/api/v1/internal/sessions/admit",
        json={"session_id": "engine-ses-c", "user_id": user_id},
        headers=token_headers,
    ).json()
    assert degraded["status"] == "degraded_audio"
    assert degraded["copy_zh"] == AUDIO_CONTINUE_COPY
    assert degraded["suggested_action"] == "continue_audio_chat"


def test_internal_free_modes_deduct_zero_and_unknown_session_404s(client, monkeypatch):
    token_headers = _internal_headers(monkeypatch)
    user_id, _ = login_and_consent(client, phone="+8613700003003")

    l2 = client.post(
        "/api/v1/internal/sessions/admit",
        json={"session_id": "engine-ses-l2", "user_id": user_id, "mode": "audio_only"},
        headers=token_headers,
    ).json()
    assert l2["status"] == "ready"
    fu = client.post(
        "/api/v1/internal/sessions/engine-ses-l2/first-utterance",
        json={"session_id": "engine-ses-l2", "user_id": user_id},
        headers=token_headers,
    ).json()
    assert fu["timer_running"] is False
    end = client.post(
        "/api/v1/internal/sessions/engine-ses-l2/finish",
        json={"session_id": "engine-ses-l2", "user_id": user_id, "billable_seconds": 300},
        headers=token_headers,
    ).json()
    assert end["deducted_seconds"] == 0
    assert end["ledger_entry_id"] is None
    assert end["remaining_seconds"] == 1200

    missing = client.post(
        "/api/v1/internal/sessions/engine-unknown/finish",
        json={"session_id": "engine-unknown", "user_id": user_id, "billable_seconds": 10},
        headers=token_headers,
    )
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "INTERNAL_SESSION_NOT_FOUND"

    # A session owned by someone else is equally invisible to this caller.
    other_id, _ = login_and_consent(client, phone="+8613700003004")
    foreign = client.post(
        "/api/v1/internal/sessions/engine-ses-l2/first-utterance",
        json={"session_id": "engine-ses-l2", "user_id": other_id},
        headers=token_headers,
    )
    assert foreign.status_code == 404


def test_internal_queue_position_when_concurrency_is_full(client, monkeypatch):
    """M9 on the internal surface: second engine queues behind the first."""
    token_headers = _internal_headers(monkeypatch)
    monkeypatch.setenv("MINNA_MAX_CONCURRENT_AVATAR", "1")
    u1, _ = login_and_consent(client, phone="+8613700003005")
    u2, _ = login_and_consent(client, phone="+8613700003006")

    first = client.post(
        "/api/v1/internal/sessions/admit",
        json={"session_id": "engine-q-1", "user_id": u1},
        headers=token_headers,
    ).json()
    assert first["status"] == "ready"

    queued = client.post(
        "/api/v1/internal/sessions/admit",
        json={"session_id": "engine-q-2", "user_id": u2},
        headers=token_headers,
    ).json()
    assert queued["status"] == "queued"
    assert queued["queue_position"] == 1


def test_pg_internal_chain_persists_and_deducts_once(client, pg_users):
    """Same hook chain against chat_sessions/minute_ledger (PostgreSQL branch)."""
    monkeytoken = "wave3-internal-token"
    previous = os.environ.get("MINNA_CORE_INTERNAL_TOKEN")
    os.environ["MINNA_CORE_INTERNAL_TOKEN"] = monkeytoken
    try:
        headers = {"X-Internal-Token": monkeytoken}
        body = client.post(
            "/api/v1/auth/sms/verify",
            json={"phone_e164": _pg_phone(), "otp_code": "123456"},
        ).json()
        pg_users.append(body["user_id"])
        user_id = body["user_id"]
        assert client.post(
            "/api/v1/consent/accept", json={}, headers={"Authorization": f"Bearer {body['access_token']}"}
        ).status_code == 200

        admit = client.post(
            "/api/v1/internal/sessions/admit",
            json={"session_id": "engine-pg-1", "user_id": user_id},
            headers=headers,
        ).json()
        assert admit["status"] == "ready"
        assert admit["timer_started"] is False

        fu = client.post(
            "/api/v1/internal/sessions/engine-pg-1/first-utterance",
            json={"session_id": "engine-pg-1", "user_id": user_id},
            headers=headers,
        ).json()
        assert fu["timer_running"] is True
        assert (
            client.post(
                "/api/v1/internal/sessions/engine-pg-1/pause",
                json={"session_id": "engine-pg-1", "user_id": user_id},
                headers=headers,
            ).json()["timer_running"]
            is False
        )
        assert (
            client.post(
                "/api/v1/internal/sessions/engine-pg-1/resume",
                json={"session_id": "engine-pg-1", "user_id": user_id},
                headers=headers,
            ).json()["timer_running"]
            is True
        )

        f1 = client.post(
            "/api/v1/internal/sessions/engine-pg-1/finish",
            json={"session_id": "engine-pg-1", "user_id": user_id, "billable_seconds": 300},
            headers=headers,
        ).json()
        f2 = client.post(
            "/api/v1/internal/sessions/engine-pg-1/finish",
            json={"session_id": "engine-pg-1", "user_id": user_id, "billable_seconds": 300},
            headers=headers,
        ).json()
        assert f1["deducted_seconds"] == 300
        assert f1["ledger_entry_id"] == f2["ledger_entry_id"]
        assert f1["remaining_seconds"] == f2["remaining_seconds"] == 900

        with get_session_factory()() as session:
            row = session.execute(
                text(
                    "SELECT status, billable_seconds, first_utterance_at IS NOT NULL "
                    "FROM chat_sessions WHERE id = 'engine-pg-1'"
                )
            ).first()
            ledger = session.execute(
                text(
                    "SELECT delta_seconds, idempotency_key FROM minute_ledger "
                    "WHERE ref_id = 'engine-pg-1'"
                )
            ).all()
        assert tuple(row) == ("ended", 300, True)
        assert [tuple(entry) for entry in ledger] == [(-300, "session_deduct:engine-pg-1")]
    finally:
        if previous is None:
            os.environ.pop("MINNA_CORE_INTERNAL_TOKEN", None)
        else:
            os.environ["MINNA_CORE_INTERNAL_TOKEN"] = previous


# ---------------------------------------------------------------------------
# C-1 · registration-anniversary period reset (monthly top-up back to 1200s)
# ---------------------------------------------------------------------------


def _backdate_registration(user_id: str, created_at: datetime) -> None:
    """Set ``users.created_at`` directly — the period anchor is that instant."""
    from db_helpers import db_execute

    db_execute("UPDATE users SET created_at = :ts WHERE id = :uid", {"ts": created_at, "uid": user_id})


def _seed_used_seconds(user_id: str, seconds: int, tag: str) -> None:
    """Append one deduction row (INSERT is allowed; the trigger blocks UPDATE/DELETE)."""
    from db_helpers import db_execute

    db_execute(
        "INSERT INTO minute_ledger (id, school_id, user_id, delta_seconds, "
        "balance_after_seconds, event_type, ref_id, idempotency_key) "
        "VALUES (:id, 'sz_pilot', :uid, :delta, :balance, 'session_deduct', :ref, :key)",
        {
            "id": f"ldg_seed_{tag}",
            "uid": user_id,
            "delta": -seconds,
            "balance": 1200 - seconds,
            "ref": f"seed_{tag}",
            "key": f"seed_deduct:{tag}",
        },
    )


def _seed_ops_topup(user_id: str, seconds: int, tag: str) -> None:
    """Append an operator manual grant on top of the current balance."""
    from db_helpers import db_execute

    db_execute(
        "INSERT INTO minute_ledger (id, school_id, user_id, delta_seconds, "
        "balance_after_seconds, event_type, ref_id, idempotency_key) "
        "VALUES (:id, 'sz_pilot', :uid, :delta, :balance, 'monthly_grant', :ref, :key)",
        {
            "id": f"ldg_ops_{tag}",
            "uid": user_id,
            "delta": seconds,
            "balance": 1200 + seconds,
            "ref": f"ops_manual_{tag}",
            "key": f"ops_grant:{tag}",
        },
    )


def _ledger_rows_for(user_id: str) -> list[dict]:
    from db_helpers import db_rows

    return db_rows("minute_ledger", where="user_id = :uid", params={"uid": user_id})


def _balance_of(user_id: str) -> int:
    from minna.shared.ledger import resolve_balance_seconds

    return resolve_balance_seconds(user_id)


def test_balance_resets_on_registration_anniversary(client):
    """C-1: 35 days after registration with 500s spent, one call tops the
    balance back to 1200s with exactly one new ledger row keyed for period 1."""
    from minna.domains.sessions_ledger import persistence as pg

    uid, _ = login_and_consent(client, phone="+8613700007101")
    _backdate_registration(uid, datetime.now(timezone.utc) - timedelta(days=35))
    _seed_used_seconds(uid, 500, "c1_anniv")
    assert _balance_of(uid) == 700
    before = len(_ledger_rows_for(uid))

    assert pg.ensure_registration_period_grant(uid) is True

    rows = _ledger_rows_for(uid)
    assert len(rows) == before + 1
    grant = rows[-1]
    assert grant["idempotency_key"] == f"grant:{uid}:period:1"
    assert grant["delta_seconds"] == 500
    assert grant["balance_after_seconds"] == 1200
    assert grant["event_type"] == pg.PERIOD_GRANT_EVENT
    assert _balance_of(uid) == 1200


def test_period_grant_is_idempotent(client):
    """C-1: a repeated call is a no-op — the period key already claimed it."""
    from minna.domains.sessions_ledger import persistence as pg

    uid, _ = login_and_consent(client, phone="+8613700007102")
    _backdate_registration(uid, datetime.now(timezone.utc) - timedelta(days=35))
    _seed_used_seconds(uid, 500, "c1_idem_a")

    assert pg.ensure_registration_period_grant(uid) is True
    assert pg.ensure_registration_period_grant(uid) is False
    assert pg.ensure_registration_period_grant(uid) is False

    grants = [
        row for row in _ledger_rows_for(uid)
        if row["idempotency_key"] == f"grant:{uid}:period:1"
    ]
    assert len(grants) == 1
    assert _balance_of(uid) == 1200


def test_concurrent_period_grants_write_exactly_one_row(client, monkeypatch):
    """C-1: two call paths racing past the existence check together still land
    exactly one grant row — the unique idempotency key + IntegrityError re-read
    decides (same pattern as append_session_deduct)."""
    from concurrent.futures import ThreadPoolExecutor

    from minna.domains.sessions_ledger import persistence as pg

    uid, _ = login_and_consent(client, phone="+8613700007103")
    _backdate_registration(uid, datetime.now(timezone.utc) - timedelta(days=35))
    _seed_used_seconds(uid, 500, "c1_race")

    real_fetch = pg.fetch_ledger_entry
    barrier = threading.Barrier(2)
    checked = {"n": 0}
    lock = threading.Lock()

    def checked_together(key: str):
        found = real_fetch(key)
        with lock:
            checked["n"] += 1
            gate = checked["n"] <= 2  # only the two pre-checks rendezvous
        if gate:
            barrier.wait(timeout=10)  # neither caller may insert before both looked
        return found

    monkeypatch.setattr(pg, "fetch_ledger_entry", checked_together)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(f.result(timeout=20) for f in [pool.submit(pg.ensure_registration_period_grant, uid) for _ in range(2)])

    assert results == [False, True]
    grants = [
        row for row in _ledger_rows_for(uid)
        if row["idempotency_key"] == f"grant:{uid}:period:1"
    ]
    assert len(grants) == 1
    assert grants[0]["balance_after_seconds"] == 1200
    assert _balance_of(uid) == 1200


@pytest.mark.parametrize(
    ("anchor_cn", "before_cn", "n_before", "after_cn", "n_after"),
    [
        # 1/31 registration: February has no 31st -> the boundary lands on the
        # month's last day (2/28 in 2026), and 3/1 already sits in the next period.
        pytest.param("2026-01-31T15:00:00+08:00", "2026-02-28T14:59:00+08:00", 0, "2026-02-28T15:00:00+08:00", 1, id="jan31-clamps-to-feb28"),
        # ...and from March the anchor day returns to the 31st (not 2/28 + 1 month).
        pytest.param("2026-01-31T15:00:00+08:00", "2026-03-30T15:00:00+08:00", 1, "2026-03-31T15:00:00+08:00", 2, id="jan31-returns-to-march31"),
        # 8/31: September has 30 days -> boundary on 9/30, October back to the 31st.
        pytest.param("2025-08-31T10:00:00+08:00", "2025-09-30T09:59:00+08:00", 0, "2025-09-30T10:00:00+08:00", 1, id="aug31-clamps-to-sep30"),
        # 2/29 registered in a leap year: one year later February has 28 days.
        pytest.param("2024-02-29T12:00:00+08:00", "2025-02-28T11:59:00+08:00", 11, "2025-02-28T12:00:00+08:00", 12, id="feb29-leapyear-anniversary-clamps"),
        # 12/31 across the new year: the first period ends 1/31 of the next year.
        pytest.param("2025-12-31T09:00:00+08:00", "2026-01-31T08:59:00+08:00", 0, "2026-01-31T09:00:00+08:00", 1, id="dec31-crosses-newyear"),
    ],
)
def test_month_end_anchors_clamp_short_months(anchor_cn, before_cn, n_before, after_cn, n_after):
    """C-1 short-month clamp: month-end anchors reach the target month's last
    day, and the anchor day-of-month returns once the calendar allows it."""
    from minna.domains.sessions_ledger import persistence as pg

    anchor = datetime.fromisoformat(anchor_cn)
    before = datetime.fromisoformat(before_cn)
    after = datetime.fromisoformat(after_cn)
    assert pg._crossed_period_count(anchor, before) == n_before
    assert pg._crossed_period_count(anchor, after) == n_after


def test_short_month_anchor_flows_through_the_db_grant(client):
    """C-1: the 1/31 anchor grants exactly when 2/28 passes — inside the real
    ledger write path, with ``now`` injected for determinism."""
    from minna.domains.sessions_ledger import persistence as pg

    uid, _ = login_and_consent(client, phone="+8613700007104")
    _backdate_registration(uid, datetime.fromisoformat("2026-01-31T15:00:00+08:00"))
    _seed_used_seconds(uid, 300, "c1_shortmonth")

    anchor = datetime.fromisoformat("2026-01-31T15:00:00+08:00")
    still_first_period = datetime.fromisoformat("2026-02-27T15:00:00+08:00")
    boundary_passed = datetime.fromisoformat("2026-02-28T16:00:00+08:00")

    assert pg.ensure_registration_period_grant(uid, now=still_first_period) is False
    assert _balance_of(uid) == 900

    assert pg.ensure_registration_period_grant(uid, now=boundary_passed) is True
    grants = [
        row for row in _ledger_rows_for(uid)
        if row["idempotency_key"] == f"grant:{uid}:period:1"
    ]
    assert len(grants) == 1 and grants[0]["balance_after_seconds"] == 1200
    assert _balance_of(uid) == 1200


def test_no_topup_when_balance_full_or_above(client):
    """C-1 top-up only never deducts: a full 1200 balance and an operator
    top-up to 1500 both write nothing and keep every second."""
    from minna.domains.sessions_ledger import persistence as pg

    # (a) never used the welcome grant: balance already 1200.
    uid_a, _ = login_and_consent(client, phone="+8613700007105")
    _backdate_registration(uid_a, datetime.now(timezone.utc) - timedelta(days=35))
    before_a = len(_ledger_rows_for(uid_a))
    assert pg.ensure_registration_period_grant(uid_a) is False
    assert len(_ledger_rows_for(uid_a)) == before_a
    assert _balance_of(uid_a) == 1200

    # (b) operator manually topped the balance to 1500: no row, no claw-back.
    uid_b, _ = login_and_consent(client, phone="+8613700007106")
    _backdate_registration(uid_b, datetime.now(timezone.utc) - timedelta(days=35))
    _seed_ops_topup(uid_b, 300, "c1_ops")
    assert _balance_of(uid_b) == 1500
    before_b = len(_ledger_rows_for(uid_b))
    assert pg.ensure_registration_period_grant(uid_b) is False
    assert len(_ledger_rows_for(uid_b)) == before_b
    assert _balance_of(uid_b) == 1500


def test_admit_applies_pending_period_topup(client):
    """C-1 lazy backstop (admit, parent channel): a parent crossing the period
    boundary sees the topped-up balance in the same admit answer."""
    uid, headers = login_and_consent(client, phone="+8613700007107")
    _backdate_registration(uid, datetime.now(timezone.utc) - timedelta(days=35))
    _seed_used_seconds(uid, 500, "c1_admit")

    res = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers)
    assert res.status_code == 200
    assert res.json()["remaining_seconds"] == 1200
    grants = [
        row for row in _ledger_rows_for(uid)
        if row["idempotency_key"] == f"grant:{uid}:period:1"
    ]
    assert len(grants) == 1


def test_tick_applies_pending_period_topup(client):
    """C-1 lazy backstop (tick): the usage tick tops up before projecting the
    remaining seconds, so a boundary crossed mid-session never fakes a degrade."""
    uid, headers = login_and_consent(client, phone="+8613700007108")
    sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers
    ).json()["session_id"]
    client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)
    _backdate_registration(uid, datetime.now(timezone.utc) - timedelta(days=35))
    _seed_used_seconds(uid, 500, "c1_tick")

    res = client.post(f"/api/v1/sessions/{sid}/tick?elapsed_seconds=10", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["projected_remaining_seconds"] == 1190
    assert body["degrade_to_audio"] is False and body["two_minute_reminder"] is None
    grants = [
        row for row in _ledger_rows_for(uid)
        if row["idempotency_key"] == f"grant:{uid}:period:1"
    ]
    assert len(grants) == 1


def test_finish_applies_pending_period_topup(client):
    """C-1 lazy backstop (finish): the top-up lands before the session's own
    deduction, so the final balance reflects both."""
    uid, headers = login_and_consent(client, phone="+8613700007109")
    sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers
    ).json()["session_id"]
    client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)
    _backdate_registration(uid, datetime.now(timezone.utc) - timedelta(days=35))
    _seed_used_seconds(uid, 500, "c1_finish")

    res = client.post(
        f"/api/v1/sessions/{sid}/finish",
        json={"billable_seconds": 100, "end_reason": "user_hangup"},
        headers=headers,
    )
    assert res.status_code == 200
    body = res.json()
    # 700 -> topped to 1200 -> the finish deducts 100 -> 1100.
    assert body["remaining_seconds"] == 1100
    rows = _ledger_rows_for(uid)
    grant = next(r for r in rows if r["idempotency_key"] == f"grant:{uid}:period:1")
    deduct = [r for r in rows if r["event_type"] == "session_deduct"]
    assert grant["balance_after_seconds"] == 1200
    assert deduct[-1]["balance_after_seconds"] == 1100
    assert _balance_of(uid) == 1100


def test_worker_beat_applies_period_topup(client):
    """C-1 sweep on the worker beat: a parent who never calls any endpoint is
    topped up by ``process_pending_once`` (and the next beat writes nothing)."""
    from minna.worker import data_purge

    uid, _ = login_and_consent(client, phone="+8613700007110")
    _backdate_registration(uid, datetime.now(timezone.utc) - timedelta(days=35))
    _seed_used_seconds(uid, 500, "c1_beat")

    summary = data_purge.process_pending_once()
    assert summary["period_grants"] == 1
    assert _balance_of(uid) == 1200

    # The next beat is a no-op for the same parent (idempotent key claimed).
    assert data_purge.process_pending_once()["period_grants"] == 0
    assert len(_ledger_rows_for(uid)) == 3  # initial grant + seeded deduct + period grant


def test_period_sweep_failure_isolated(client, monkeypatch):
    """C-1 sweep failure isolation: one parent's grant blowing up must not
    break the worker tick nor the other parents' top-ups."""
    from minna.domains.sessions_ledger import persistence as pg
    from minna.worker import data_purge

    uid_a, _ = login_and_consent(client, phone="+8613700007111")
    uid_b, _ = login_and_consent(client, phone="+8613700007112")
    for uid, tag in ((uid_a, "c1_iso_a"), (uid_b, "c1_iso_b")):
        _backdate_registration(uid, datetime.now(timezone.utc) - timedelta(days=35))
        _seed_used_seconds(uid, 500, tag)

    original = pg.ensure_registration_period_grant

    def flaky(user_id, **kwargs):
        if user_id == uid_a:
            raise RuntimeError("boom")
        return original(user_id, **kwargs)

    monkeypatch.setattr(pg, "ensure_registration_period_grant", flaky)

    summary = data_purge.process_pending_once()  # must not raise
    assert summary["period_grants"] == 1
    assert _balance_of(uid_b) == 1200


def test_worker_beat_skips_tombstoned_parents(client):
    """C-1 sweep: a tombstoned account (C-3 sets ``status='deleted'``) has no
    display path left to serve, so the beat writes no grant row for it."""
    from db_helpers import db_execute

    from minna.worker import data_purge

    uid_alive, _ = login_and_consent(client, phone="+8613700007113")
    uid_dead, _ = login_and_consent(client, phone="+8613700007114")
    for uid, tag in ((uid_alive, "c1_alive"), (uid_dead, "c1_dead")):
        _backdate_registration(uid, datetime.now(timezone.utc) - timedelta(days=35))
        _seed_used_seconds(uid, 500, tag)
    db_execute("UPDATE users SET status = 'deleted' WHERE id = :uid", {"uid": uid_dead})

    summary = data_purge.process_pending_once()

    assert summary["period_grants"] == 1
    assert _balance_of(uid_alive) == 1200
    assert _balance_of(uid_dead) == 700
    dead_period_rows = [
        row for row in _ledger_rows_for(uid_dead)
        if row["idempotency_key"] == f"grant:{uid_dead}:period:1"
    ]
    assert dead_period_rows == []
