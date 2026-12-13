"""WP6.2b (P6/Q-5): pilot configuration — window, member cap, pause.

Q-5 ruling: start/end dates required (saved together by ops), member cap
defaults changeable, pause is ops-only; a paused or out-of-window school
cannot start NEW conversations while anything already in flight is
untouched. Queue promotion re-runs the same gate (G-19) so a queued parent
can't sneak into a live session through the hangup drain.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from minna.domains.safety_admin import persistence as safety
from minna.domains.sessions_ledger import persistence as pg
from minna.domains.sessions_ledger import router as sessions_router

from tests.conftest import login_and_consent

SCHOOL = "sz_pilot"


@pytest.fixture(autouse=True)
def reset_pilot_config():
    """The shared fixture truncates business tables but keeps ``schools`` rows
    (they are seed data) — so every test here restores the pilot columns it
    touched, or the paused/window state leaks into later tests."""
    yield
    with safety.get_engine().begin() as conn:
        conn.execute(
            safety.text(
                "UPDATE schools SET pilot_started_at = NULL, pilot_ends_at = NULL, "
                "member_cap = NULL, paused = false"
            )
        )


def _put_pilot(client, ops_h, **overrides):
    payload = {
        "pilot_started_at": None,
        "pilot_ends_at": None,
        "member_cap": None,
        "paused": False,
    }
    payload.update(overrides)
    return client.put(f"/api/v1/admin/schools/{SCHOOL}/pilot", json=payload, headers=ops_h)


def _get_pilot(client, ops_h):
    return client.get(f"/api/v1/admin/schools/{SCHOOL}/pilot", headers=ops_h)


def test_pilot_config_round_trip(client):
    _, ops_h = login_and_consent(client, phone="+861777010001", role="ops")

    res = _put_pilot(
        client, ops_h,
        pilot_started_at="2026-12-01",
        pilot_ends_at="2027-02-28",
        member_cap=80,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["pilot_started_at"] == "2026-12-01"
    assert body["pilot_ends_at"] == "2027-02-28"
    assert body["member_cap"] == 80
    assert body["paused"] is False
    assert body["parent_count"] >= 0

    read = _get_pilot(client, ops_h)
    assert read.status_code == 200
    assert read.json()["pilot_ends_at"] == "2027-02-28"


def test_pilot_config_validation(client):
    _, ops_h = login_and_consent(client, phone="+861777010002", role="ops")

    # only one half of the window → 422 (Q-5: 起止必填)
    assert _put_pilot(client, ops_h, pilot_started_at="2026-12-01").status_code == 422
    assert _put_pilot(client, ops_h, pilot_ends_at="2027-02-28").status_code == 422
    # end not after start → 422
    assert _put_pilot(
        client, ops_h, pilot_started_at="2026-12-01", pilot_ends_at="2026-12-01"
    ).status_code == 422
    # malformed date → 422
    assert _put_pilot(
        client, ops_h, pilot_started_at="2026/12/01", pilot_ends_at="2027-02-28"
    ).status_code == 422
    # cap must be >= 1
    assert _put_pilot(client, ops_h, member_cap=0).status_code == 422
    # unknown school → 404
    assert client.put(
        "/api/v1/admin/schools/sz_ghost/pilot",
        json={"paused": False},
        headers=ops_h,
    ).status_code == 404
    assert client.get(
        "/api/v1/admin/schools/sz_ghost/pilot", headers=ops_h
    ).status_code == 404


def test_unconfigured_school_is_not_gated(client):
    _, parent_h = login_and_consent(client, phone="+861777010003")
    res = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=parent_h)
    assert res.status_code == 200  # NULL dates + not paused → gate off


def test_paused_school_cannot_start_new_conversation(client):
    _, parent_h = login_and_consent(client, phone="+861777010004")
    _, ops_h = login_and_consent(client, phone="+861777010005", role="ops")

    first = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=parent_h)
    assert first.status_code == 200
    sid = first.json()["session_id"]

    assert _put_pilot(client, ops_h, paused=True).status_code == 200

    # NEW admits are refused …
    blocked = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=parent_h)
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "PILOT_PAUSED"

    # … but the conversation already in flight is untouched (Q-5).
    message = client.post(
        f"/api/v1/sessions/{sid}/messages",
        json={"role": "parent", "content": "今天孩子肯自己穿鞋了。"},
        headers=parent_h,
    )
    assert message.status_code == 200, message.text

    # ops-only switch: a parent cannot flip it back
    unpause = client.put(
        f"/api/v1/admin/schools/{SCHOOL}/pilot",
        json={"paused": False},
        headers=parent_h,
    )
    assert unpause.status_code in (401, 403)


def test_expired_window_blocks_new_admits(client):
    _, parent_h = login_and_consent(client, phone="+861777010006")
    _, ops_h = login_and_consent(client, phone="+861777010007", role="ops")

    today = date.today()
    assert _put_pilot(
        client, ops_h,
        pilot_started_at=(today - timedelta(days=10)).isoformat(),
        pilot_ends_at=(today - timedelta(days=1)).isoformat(),
    ).status_code == 200

    blocked = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=parent_h)
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "PILOT_ENDED"

    # window back in the future → admission works again
    assert _put_pilot(
        client, ops_h,
        pilot_started_at=(today - timedelta(days=1)).isoformat(),
        pilot_ends_at=(today + timedelta(days=30)).isoformat(),
    ).status_code == 200
    assert client.post(
        "/api/v1/sessions/admit", json={"mode": "text"}, headers=parent_h
    ).status_code == 200


def test_not_yet_started_window_blocks_new_admits(client):
    _, parent_h = login_and_consent(client, phone="+861777010008")
    _, ops_h = login_and_consent(client, phone="+861777010009", role="ops")

    today = date.today()
    assert _put_pilot(
        client, ops_h,
        pilot_started_at=(today + timedelta(days=1)).isoformat(),
        pilot_ends_at=(today + timedelta(days=30)).isoformat(),
    ).status_code == 200

    blocked = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=parent_h)
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "PILOT_NOT_STARTED"


def test_queue_promotion_respects_pilot_gate(client, monkeypatch):
    """G-19: a queued parent of a paused school must NOT be promoted by the
    hangup drain — promotion is the back door around ``admit_session``."""
    monkeypatch.setenv("MINNA_MAX_CONCURRENT_AVATAR", "1")
    _, parent_a_h = login_and_consent(client, phone="+861777010010")
    _, parent_b_h = login_and_consent(client, phone="+861777010011")
    _, ops_h = login_and_consent(client, phone="+861777010012", role="ops")

    # A occupies the single slot; B queues.
    a = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=parent_a_h
    )
    assert a.status_code == 200 and a.json()["status"] == "ready"
    b = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=parent_b_h
    )
    assert b.status_code == 200 and b.json()["status"] == "queued"
    b_sid = b.json()["session_id"]

    assert _put_pilot(client, ops_h, paused=True).status_code == 200

    # A hangs up: the drain runs, but B stays queued while the school paused.
    pg.update_session(a.json()["session_id"], status="ended", ended_at=None)
    assert sessions_router._maybe_promote_next_queued_pg() is None
    assert pg.fetch_session(b_sid)["status"] == "queued"

    # Unpause → the same drain promotes B.
    assert _put_pilot(client, ops_h, paused=False).status_code == 200
    assert sessions_router._maybe_promote_next_queued_pg() == b_sid
    assert pg.fetch_session(b_sid)["status"] == "ready"


def test_member_cap_blocks_registration_at_ceiling(client):
    """Q-5: the cap counts parent accounts; registration is the only door."""
    _, ops_h = login_and_consent(client, phone="+861777010013", role="ops")

    # Register parent #1 through the real invite flow (cap 1).
    invite = client.post(
        "/api/v1/admin/invites",
        json={"school_id": SCHOOL, "max_uses": 5},
        headers=ops_h,
    )
    assert invite.status_code == 200, invite.text
    code = invite.json()["code"]

    assert _put_pilot(client, ops_h, member_cap=1).status_code == 200

    first = client.post(
        "/api/v1/auth/register",
        json={
            "phone": "17770010014",
            "country_code": "+86",
            "password": "pilot-pass-1",
            "invite_code": code,
        },
    )
    assert first.status_code == 200, first.text

    # School is now at its cap → the second signup is refused (403), and the
    # invite quota slot it would have burned is intact (one transaction).
    second = client.post(
        "/api/v1/auth/register",
        json={
            "phone": "17770010015",
            "country_code": "+86",
            "password": "pilot-pass-2",
            "invite_code": code,
        },
    )
    assert second.status_code == 403
    assert second.json()["detail"]["code"] == "PILOT_MEMBER_CAP_REACHED"

    # Raising the cap lets the same code through (quota was not burned).
    assert _put_pilot(client, ops_h, member_cap=5).status_code == 200
    third = client.post(
        "/api/v1/auth/register",
        json={
            "phone": "17770010015",
            "country_code": "+86",
            "password": "pilot-pass-2",
            "invite_code": code,
        },
    )
    assert third.status_code == 200, third.text


def test_pilot_gate_unit_levels(client):
    """Direct gate matrix (UTC-date granularity, injectable ``today``)."""
    assert safety.pilot_admission_error(SCHOOL, today=date(2026, 12, 13)) is None
    with safety.get_engine().begin() as conn:
        conn.execute(safety.text("UPDATE schools SET paused = true WHERE id = :sid"), {"sid": SCHOOL})
    assert safety.pilot_admission_error(SCHOOL, today=date(2026, 12, 13)) == "PILOT_PAUSED"
    with safety.get_engine().begin() as conn:
        conn.execute(safety.text("UPDATE schools SET paused = false WHERE id = :sid"), {"sid": SCHOOL})
    assert safety.pilot_admission_error("sz_ghost", today=date(2026, 12, 13)) is None


def test_member_cap_defaults_to_50_for_new_school_rows(client):
    """F19 close-out (Q-5): 「人数上限默认 50、可改」. Migration 0010 sets the
    column default, so a school row inserted without a cap starts bounded at
    50 while rows ops explicitly left NULL stay unlimited (sz_pilot is reset
    to NULL by the autouse fixture)."""
    with safety.get_engine().begin() as conn:
        conn.execute(
            safety.text(
                "INSERT INTO schools (id, code, name) VALUES ('sz_cap_default', 'CAPD', '默认帽学校') "
                "ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name"
            )
        )
    try:
        with safety.get_engine().begin() as conn:
            cap = conn.execute(
                safety.text("SELECT member_cap FROM schools WHERE id = 'sz_cap_default'")
            ).scalar_one()
        assert cap == 50
    finally:
        with safety.get_engine().begin() as conn:
            conn.execute(safety.text("DELETE FROM schools WHERE id = 'sz_cap_default'"))
