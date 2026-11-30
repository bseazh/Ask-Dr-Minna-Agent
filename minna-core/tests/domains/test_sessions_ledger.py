"""Domain 4 standalone tests: Queue, First-Utterance Billing, 2-Min Reminder, Idempotent Ledger."""
from __future__ import annotations

from minna.shared.contracts import TWO_MINUTE_REMINDER_COPY
from tests.conftest import login_and_consent


def test_billing_timer_starts_on_first_utterance_and_idempotent_deduct(client):
    _, headers = login_and_consent(client, phone="+8613700001001")
    admit = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers)
    assert admit.status_code == 200
    sid = admit.json()["session_id"]
    assert admit.json()["timer_started"] is False

    # First spoken utterance starts timer.
    fu = client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)
    assert fu.json()["timer_running"] is True

    # Watching toolbox pauses timer; returning resumes it.
    assert client.post(f"/api/v1/sessions/{sid}/pause", headers=headers).json()["timer_running"] is False
    assert client.post(f"/api/v1/sessions/{sid}/resume", headers=headers).json()["timer_running"] is True

    # Tick to 1100s elapsed (100s left <= 120s) -> triggers exact 2-min spoken reminder once.
    tick1 = client.post(f"/api/v1/sessions/{sid}/tick?elapsed_seconds=1100", headers=headers).json()
    assert tick1["two_minute_reminder"] == TWO_MINUTE_REMINDER_COPY
    tick2 = client.post(f"/api/v1/sessions/{sid}/tick?elapsed_seconds=1150", headers=headers).json()
    assert tick2["two_minute_reminder"] is None

    # Finish twice with same session_id -> idempotent ledger deducts only once.
    f1 = client.post(f"/api/v1/sessions/{sid}/finish", json={"billable_seconds": 300}, headers=headers).json()
    f2 = client.post(f"/api/v1/sessions/{sid}/finish", json={"billable_seconds": 300}, headers=headers).json()
    assert f1["remaining_seconds"] == 900
    assert f2["remaining_seconds"] == 900


def test_real_queue_when_avatar_concurrency_is_full(client):
    _, h1 = login_and_consent(client, phone="+8613700002001")
    _, h2 = login_and_consent(client, phone="+8613700002002")
    _, h3 = login_and_consent(client, phone="+8613700002003")

    assert client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h1).json()["status"] == "ready"
    assert client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h2).json()["status"] == "ready"
    q = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=h3).json()
    assert q["status"] == "queued"
    assert q["queue_position"] == 1
