"""Domain 4 standalone tests: Queue, First-Utterance Billing, 2-Min Reminder, Idempotent Ledger.

Covers the mandatory Test Plan T-05-01 .. T-05-05 from
specs/05_三阶通话与分钟账本_Spec.md plus the duplicate-session / queue-promotion
red lines.
"""
from __future__ import annotations

from minna.shared.contracts import TWO_MINUTE_REMINDER_COPY
from tests.conftest import login_and_consent


def _admit_avatar(client, headers):
    return client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers)


def test_t05_01_billing_timer_starts_on_first_utterance_and_toolbox_pause(client):
    """T-05-01: timer only starts on first utterance; toolbox pause/resume works."""
    _, headers = login_and_consent(client, phone="+8613700001001")
    admit = _admit_avatar(client, headers)
    assert admit.status_code == 200
    sid = admit.json()["session_id"]
    assert admit.json()["timer_started"] is False

    # First spoken utterance starts timer.
    fu = client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)
    assert fu.json()["timer_running"] is True
    assert fu.json()["first_utterance_at"] is not None

    # Watching toolbox pauses timer; returning resumes it (manual resume only).
    assert client.post(f"/api/v1/sessions/{sid}/pause", headers=headers).json()["timer_running"] is False
    assert client.post(f"/api/v1/sessions/{sid}/resume", headers=headers).json()["timer_running"] is True


def test_t05_02_two_minute_reminder_fires_exactly_once(client):
    """T-05-02: the finalized spoken reminder triggers once, never twice."""
    _, headers = login_and_consent(client, phone="+8613700001002")
    sid = _admit_avatar(client, headers).json()["session_id"]
    client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)

    tick1 = client.post(f"/api/v1/sessions/{sid}/tick?elapsed_seconds=1100", headers=headers).json()
    assert tick1["two_minute_reminder"] == TWO_MINUTE_REMINDER_COPY
    tick2 = client.post(f"/api/v1/sessions/{sid}/tick?elapsed_seconds=1150", headers=headers).json()
    assert tick2["two_minute_reminder"] is None


def test_t05_03_idempotent_hangup_never_double_deducts(client):
    """T-05-03: repeated finish callbacks append exactly one ledger deduction row."""
    _, headers = login_and_consent(client, phone="+8613700001003")
    sid = _admit_avatar(client, headers).json()["session_id"]
    client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)

    f1 = client.post(f"/api/v1/sessions/{sid}/finish", json={"billable_seconds": 300}, headers=headers).json()
    f2 = client.post(f"/api/v1/sessions/{sid}/finish", json={"billable_seconds": 300}, headers=headers).json()
    f3 = client.post(f"/api/v1/sessions/{sid}/finish", json={"billable_seconds": 300}, headers=headers).json()
    assert f1["remaining_seconds"] == 900
    assert f2["remaining_seconds"] == 900
    assert f3["remaining_seconds"] == 900
    assert f2["idempotent_replay"] is True and f3["idempotent_replay"] is True

    ledger = client.get("/api/v1/ledger/me", headers=headers).json()
    deduct_rows = [e for e in ledger["entries"] if e["event_type"] == "session_deduct"]
    assert len(deduct_rows) == 1
    assert deduct_rows[0]["delta_seconds"] == -300
    assert ledger["remaining_seconds"] == 900


def test_t05_04_real_queue_with_promotion_when_concurrency_full(client):
    """T-05-04: 3 parents vs concurrency=2 -> third queued, promoted after a hangup."""
    _, h1 = login_and_consent(client, phone="+8613700002001")
    _, h2 = login_and_consent(client, phone="+8613700002002")
    _, h3 = login_and_consent(client, phone="+8613700002003")

    s1 = _admit_avatar(client, h1).json()
    assert s1["status"] == "ready"
    assert _admit_avatar(client, h2).json()["status"] == "ready"
    q = _admit_avatar(client, h3)
    body = q.json()
    assert q.status_code == 200
    assert body["status"] == "queued"
    assert body["queue_position"] == 1
    assert body["ahead_count"] == 0

    # Duplicate re-admit while queued/active is rejected (red line #5).
    dup = _admit_avatar(client, h3)
    assert dup.status_code == 409
    assert dup.json()["detail"]["code"] == "DUPLICATE_ACTIVE_SESSION"

    # Queued session holds no slot and cannot start billing before promotion.
    qs = body["session_id"]
    assert client.post(f"/api/v1/sessions/{qs}/first-utterance", headers=h3).status_code == 409

    # Poll while full: still queued at the same position.
    poll = client.get("/api/v1/sessions/queue/me", headers=h3).json()
    assert poll["status"] == "queued"
    assert poll["queue_position"] == 1

    # h1 hangs up -> h3's queued session is promoted to ready, same session id.
    client.post(
        f"/api/v1/sessions/{s1['session_id']}/finish", json={"billable_seconds": 120}, headers=h1
    )
    promoted = client.get("/api/v1/sessions/queue/me", headers=h3).json()
    assert promoted["status"] == "ready"
    assert promoted["session_id"] == qs

    # Billing starts normally on the promoted session.
    fu = client.post(f"/api/v1/sessions/{qs}/first-utterance", headers=h3)
    assert fu.status_code == 200 and fu.json()["timer_running"] is True


def test_t05_05_free_l1_l2_and_zero_balance_degrades_to_audio(client):
    """T-05-05: L1/L2 never deduct; zero balance degrades avatar to free audio."""
    _, headers = login_and_consent(client, phone="+8613700005001")

    l1 = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers).json()
    l1_end = client.post(
        f"/api/v1/sessions/{l1['session_id']}/finish", json={"billable_seconds": 600}, headers=headers
    ).json()
    assert l1_end["deducted_seconds"] == 0
    assert l1_end["remaining_seconds"] == 1200
    assert l1_end["ledger_entry_id"] is None

    l2 = client.post("/api/v1/sessions/admit", json={"mode": "audio_only"}, headers=headers).json()
    l2_end = client.post(
        f"/api/v1/sessions/{l2['session_id']}/finish", json={"billable_seconds": 600}, headers=headers
    ).json()
    assert l2_end["deducted_seconds"] == 0
    assert l2_end["remaining_seconds"] == 1200

    # Burn the full monthly grant, then avatar admit must offer free audio.
    sid = _admit_avatar(client, headers).json()["session_id"]
    client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)
    client.post(f"/api/v1/sessions/{sid}/finish", json={"billable_seconds": 1200}, headers=headers)
    degraded = _admit_avatar(client, headers).json()
    assert degraded["status"] == "degraded_audio"
    assert degraded["suggested_action"] == "continue_audio_chat"
    assert degraded["remaining_seconds"] == 0

    # Ledger history stays clean: a single deduction for the single L3 session.
    ledger = client.get("/api/v1/ledger/me", headers=headers).json()
    assert len([e for e in ledger["entries"] if e["event_type"] == "session_deduct"]) == 1


def test_queue_cancel_frees_the_waiting_line(client):
    """Voluntary queue cancellation drops the parent and keeps FIFO intact."""
    _, h1 = login_and_consent(client, phone="+8613700003001")
    _, h2 = login_and_consent(client, phone="+8613700003002")
    _, h3 = login_and_consent(client, phone="+8613700003003")

    assert _admit_avatar(client, h1).json()["status"] == "ready"
    assert _admit_avatar(client, h2).json()["status"] == "ready"
    q3 = _admit_avatar(client, h3).json()
    assert q3["status"] == "queued"

    cancel = client.post(f"/api/v1/sessions/{q3['session_id']}/cancel-queue", headers=h3)
    assert cancel.status_code == 200
    assert cancel.json()["cancelled"] is True

    assert client.get("/api/v1/sessions/queue/me", headers=h3).json()["status"] == "not_queued"
    # Cancelling again is a 409: the session is no longer queued.
    assert client.post(
        f"/api/v1/sessions/{q3['session_id']}/cancel-queue", headers=h3
    ).status_code == 409


def test_l1_text_session_never_enters_avatar_queue(client):
    """L1/L2 sessions bypass concurrency queueing entirely (free ladder rungs)."""
    _, h1 = login_and_consent(client, phone="+8613700004001")
    _, h2 = login_and_consent(client, phone="+8613700004002")
    _, h3 = login_and_consent(client, phone="+8613700004003")
    for h in (h1, h2):
        assert _admit_avatar(client, h).json()["status"] == "ready"
    # L1 text admits stay ready even with the avatar slots full.
    assert client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=h3).json()["status"] == "ready"
