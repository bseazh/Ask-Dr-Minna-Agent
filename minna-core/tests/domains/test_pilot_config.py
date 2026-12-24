"""WP6.2b (P6/Q-5): pilot configuration — window, member cap, pause.

Q-5 ruling: start/end dates required (saved together by ops), member cap
defaults changeable, pause is ops-only; a paused or out-of-window school
cannot start NEW conversations while anything already in flight is
untouched. Queue promotion re-runs the same gate (G-19) so a queued parent
can't sneak into a live session through the hangup drain.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from minna.domains.safety_admin import persistence as safety
from minna.domains.sessions_ledger import persistence as pg
from minna.domains.sessions_ledger import router as sessions_router

from db_helpers import db_scalar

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
    # F19 (D-F19-4): validation unchanged — an explicit `"paused": null` is
    # still a 422 (only an ABSENT paused key means "keep the stored value").
    assert _put_pilot(client, ops_h, paused=None).status_code == 422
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

    # N4 fix: windows are computed from the gate's OWN anchor (the UTC+8
    # school date) — a machine-local ``date.today()`` runs one day ahead of
    # it on a +8 host between 16:00–24:00 UTC, which made this fixture write
    # an "expired" window whose end day still counted as today at the gate.
    today = safety._pilot_today()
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

    # N4 fix: same anchor discipline — the gate reads ``_pilot_today()``,
    # so the fixture must write its "not yet started" window from it too.
    today = safety._pilot_today()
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
    """Direct gate matrix (date-level granularity, injectable ``today``)."""
    assert safety.pilot_admission_error(SCHOOL, today=date(2026, 12, 13)) is None
    with safety.get_engine().begin() as conn:
        conn.execute(safety.text("UPDATE schools SET paused = true WHERE id = :sid"), {"sid": SCHOOL})
    assert safety.pilot_admission_error(SCHOOL, today=date(2026, 12, 13)) == "PILOT_PAUSED"
    with safety.get_engine().begin() as conn:
        conn.execute(safety.text("UPDATE schools SET paused = false WHERE id = :sid"), {"sid": SCHOOL})
    assert safety.pilot_admission_error("sz_ghost", today=date(2026, 12, 13)) is None


# ---------------------------------------------------------------------------
# F19 (D-F19-4): the PUT is a *partial* update — a key absent from the JSON
# body keeps the stored value; only explicit values (or explicit nulls) write.
# ---------------------------------------------------------------------------


def test_partial_put_does_not_clear_paused(client):
    """The audit defect: a PUT omitting ``paused`` used to fall back to the
    model default ``False`` and silently LIFT the pause."""
    _, ops_h = login_and_consent(client, phone="+861777010016", role="ops")

    assert _put_pilot(
        client, ops_h,
        pilot_started_at="2026-12-01",
        pilot_ends_at="2027-02-28",
        member_cap=80,
        paused=True,
    ).status_code == 200

    # PUT that mentions only member_cap: paused must stay true, window intact.
    res = client.put(
        f"/api/v1/admin/schools/{SCHOOL}/pilot",
        json={"member_cap": 120},
        headers=ops_h,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["member_cap"] == 120
    assert body["paused"] is True
    assert body["pilot_started_at"] == "2026-12-01"
    assert body["pilot_ends_at"] == "2027-02-28"

    read = _get_pilot(client, ops_h)
    assert read.status_code == 200
    assert read.json()["paused"] is True
    assert read.json()["member_cap"] == 120


def test_partial_put_keeps_cap_when_omitted(client):
    """Carried characterization from Task 5 (D-F19-4): a PUT omitting
    ``member_cap`` keeps the stored cap — pausing the school must not
    silently reset the member limit to unlimited/NULL."""
    _, ops_h = login_and_consent(client, phone="+861777010027", role="ops")

    assert _put_pilot(
        client, ops_h,
        pilot_started_at="2026-12-01",
        pilot_ends_at="2027-02-28",
        member_cap=80,
    ).status_code == 200

    # PUT that mentions only paused: the cap survives untouched.
    res = client.put(
        f"/api/v1/admin/schools/{SCHOOL}/pilot",
        json={"paused": True},
        headers=ops_h,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["member_cap"] == 80
    assert body["paused"] is True

    read = _get_pilot(client, ops_h)
    assert read.status_code == 200
    assert read.json()["member_cap"] == 80


def test_partial_put_keeps_window_when_dates_omitted(client):
    """A PUT omitting the dates must not wipe the window (the gate would go
    off and unconfigured-forever semantics would sneak in)."""
    _, ops_h = login_and_consent(client, phone="+861777010017", role="ops")

    assert _put_pilot(
        client, ops_h,
        pilot_started_at="2026-12-01",
        pilot_ends_at="2027-02-28",
    ).status_code == 200

    # PUT that mentions only paused: the window survives untouched.
    res = client.put(
        f"/api/v1/admin/schools/{SCHOOL}/pilot",
        json={"paused": True},
        headers=ops_h,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["pilot_started_at"] == "2026-12-01"
    assert body["pilot_ends_at"] == "2027-02-28"
    assert body["paused"] is True

    read = _get_pilot(client, ops_h)
    assert read.status_code == 200
    assert read.json()["pilot_started_at"] == "2026-12-01"
    assert read.json()["pilot_ends_at"] == "2027-02-28"

    # Dates are a unit: clearing requires BOTH explicit nulls; a lone null
    # next to a surviving half is still the Q-5 "fill them together" 422.
    lone_null = client.put(
        f"/api/v1/admin/schools/{SCHOOL}/pilot",
        json={"paused": False, "pilot_ends_at": None},
        headers=ops_h,
    )
    assert lone_null.status_code == 422
    assert lone_null.json()["detail"]["code"] == "PILOT_WINDOW_REQUIRED"


def test_put_still_supports_full_replace(client):
    """Control: a body carrying every field still writes all of them,
    explicit nulls included — the old whole-document contract is preserved."""
    _, ops_h = login_and_consent(client, phone="+861777010018", role="ops")

    assert _put_pilot(
        client, ops_h,
        pilot_started_at="2026-01-01",
        pilot_ends_at="2026-06-30",
        member_cap=10,
        paused=True,
    ).status_code == 200

    res = _put_pilot(client, ops_h)  # the helper sends all four keys
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["pilot_started_at"] is None
    assert body["pilot_ends_at"] is None
    assert body["member_cap"] is None
    assert body["paused"] is False

    read = _get_pilot(client, ops_h)
    read_body = read.json()
    assert read_body["pilot_started_at"] is None
    assert read_body["pilot_ends_at"] is None
    assert read_body["member_cap"] is None
    assert read_body["paused"] is False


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


# ---------------------------------------------------------------------------
# F19 (D-F19-3): real calendar validation. The regex shape-check alone let
# impossible dates (2026-02-30, month 13, Feb 29 in a non-leap year) reach
# the DATE column and explode as a raw PostgreSQL failure (a 500 in
# production). The router must answer 422 INVALID_PILOT_DATE instead.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("started", "ends"),
    [
        ("2026-02-30", "2026-03-05"),  # February 30th does not exist
        ("2026-13-01", "2026-13-10"),  # month 13
        ("2026-02-29", "2026-03-05"),  # Feb 29 in a non-leap year (2026)
    ],
)
def test_pilot_config_rejects_impossible_dates(client, started, ends):
    """D-F19-3: an impossible calendar date is a 422 INVALID_PILOT_DATE,
    raised before anything is written — never a DATE-column failure."""
    _, ops_h = login_and_consent(client, phone="+861777010019", role="ops")

    res = _put_pilot(client, ops_h, pilot_started_at=started, pilot_ends_at=ends)
    assert res.status_code == 422, res.text
    assert res.json()["detail"]["code"] == "INVALID_PILOT_DATE"

    # Nothing was written: the school's window is still unconfigured.
    read = _get_pilot(client, ops_h)
    assert read.status_code == 200
    assert read.json()["pilot_started_at"] is None
    assert read.json()["pilot_ends_at"] is None


def test_pilot_config_accepts_leap_day(client):
    """Negative control for D-F19-3: real calendar validation must not
    over-block — the genuine leap day 2028-02-29 is accepted verbatim."""
    _, ops_h = login_and_consent(client, phone="+861777010019", role="ops")

    res = _put_pilot(
        client, ops_h, pilot_started_at="2028-02-29", pilot_ends_at="2028-03-31"
    )
    assert res.status_code == 200, res.text
    assert res.json()["pilot_started_at"] == "2028-02-29"
    assert res.json()["pilot_ends_at"] == "2028-03-31"
    assert _get_pilot(client, ops_h).json()["pilot_started_at"] == "2028-02-29"


# ---------------------------------------------------------------------------
# C-4 window boundaries (characterization — the gate already behaves this
# way; the pins make the ruling explicit): 「含结束日」 — admitting stays
# allowed on the end day itself (today == ends) and on the start day
# (today == started); blocking begins the day after the end (today > ends)
# and before the start (today < started). Unit legs ride the injectable
# ``pilot_admission_error(school, today=...)`` seam; the admit-route legs
# use FIXED far-past / far-future windows so they never read the wall clock
# (the legacy date.today() admit tests above were the known N4 date-flakes;
# Task 7 re-anchored them to the gate's own ``_pilot_today()``).
# ---------------------------------------------------------------------------

_WINDOW_START = date(2030, 5, 1)
_WINDOW_END = date(2030, 6, 30)


def _set_window(client, ops_h, started: date, ends: date) -> None:
    res = _put_pilot(
        client, ops_h, pilot_started_at=started.isoformat(), pilot_ends_at=ends.isoformat()
    )
    assert res.status_code == 200, res.text


def test_pilot_gate_last_day_allows_admit(client):
    """C-4: the end day itself is still inside the window."""
    _, ops_h = login_and_consent(client, phone="+861777010020", role="ops")
    _set_window(client, ops_h, _WINDOW_START, _WINDOW_END)

    # End day (and the day before it) admit at unit level.
    assert safety.pilot_admission_error(SCHOOL, today=_WINDOW_END) is None
    assert safety.pilot_admission_error(SCHOOL, today=_WINDOW_END - timedelta(days=1)) is None

    # Real parent-admit route under a fixed wide-open window (2000-01-01..
    # 2099-12-31 certainly contains the real date): an in-window parent
    # admits 200 through the actual route, deterministically.
    _set_window(client, ops_h, date(2000, 1, 1), date(2099, 12, 31))
    _, parent_h = login_and_consent(client, phone="+861777010021")
    admit = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=parent_h)
    assert admit.status_code == 200, admit.text


def test_pilot_gate_day_after_end_blocks(client):
    """C-4: blocking starts the day after the end — today > ends."""
    _, ops_h = login_and_consent(client, phone="+861777010022", role="ops")
    _set_window(client, ops_h, _WINDOW_START, _WINDOW_END)

    # The first day past the end is the blocking boundary at unit level.
    assert safety.pilot_admission_error(SCHOOL, today=_WINDOW_END + timedelta(days=1)) == "PILOT_ENDED"

    # Real parent-admit route against a fixed long-expired window (ended
    # 2020-01-01, safely in the past for any realistic wall clock): new
    # admits are refused 403 PILOT_ENDED, deterministically.
    _set_window(client, ops_h, date(2019, 1, 1), date(2020, 1, 1))
    _, parent_h = login_and_consent(client, phone="+861777010023")
    blocked = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=parent_h)
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "PILOT_ENDED"


def test_pilot_gate_first_day_allows_admit(client):
    """C-4: the start day itself is inside the window; the day before it
    is not (today < started)."""
    _, ops_h = login_and_consent(client, phone="+861777010024", role="ops")
    _set_window(client, ops_h, _WINDOW_START, _WINDOW_END)

    assert safety.pilot_admission_error(SCHOOL, today=_WINDOW_START) is None
    assert (
        safety.pilot_admission_error(SCHOOL, today=_WINDOW_START - timedelta(days=1))
        == "PILOT_NOT_STARTED"
    )


# ---------------------------------------------------------------------------
# F19 (D-F19-2, RT3): the gate's "today" must be the SCHOOL's date — fixed
# UTC+8 (both pilot schools, Shenzhen/Macau, live at +8). Between UTC
# 16:00–24:00 the plain UTC date is still "yesterday" in school terms, so
# the old ``utcnow().date()`` default mis-dated the window by a day.
#
# Deterministic approach (the task contract's "simplest robust" path): the
# real wall clock is never read. ``monkeypatch`` pins the module-level
# ``utcnow`` helper (persistence.py) to a fixed instant where the UTC date
# and the +8 date DIFFER — 2026-06-15 20:30 UTC == 2026-06-16 04:30 +08 —
# the windows are written through the real ops PUT relative to that
# instant, and admission is driven through the real parent-admit route.
# ---------------------------------------------------------------------------

_FIXED_INSTANT = datetime(2026, 6, 15, 20, 30, tzinfo=timezone.utc)
# At that instant: UTC date = 2026-06-15, school (+08) date = 2026-06-16.


def test_pilot_gate_uses_school_timezone(client, monkeypatch):
    """The gate dates itself by the school's UTC+8 calendar, not raw UTC."""
    monkeypatch.setattr(safety, "utcnow", lambda: _FIXED_INSTANT)

    # The anchor itself: at the pinned instant the school date is 06-16.
    assert safety._pilot_today() == date(2026, 6, 16)

    _, parent_h = login_and_consent(client, phone="+861777010025")
    _, ops_h = login_and_consent(client, phone="+861777010026", role="ops")

    # Window ending on the SCHOOL date (06-16): the end day itself is still
    # inside the window (C-4 含结束日) → admit allowed at that instant.
    _set_window(client, ops_h, date(2026, 6, 1), date(2026, 6, 16))
    ok = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=parent_h)
    assert ok.status_code == 200, ok.text

    # Mirror: window ending on the UTC date (06-15). The school's date is
    # already 06-16, so the gate must block. The pre-fix default (raw UTC
    # 06-15) would have ALLOWED this admit — the exact D-F19-2 defect.
    _set_window(client, ops_h, date(2026, 6, 1), date(2026, 6, 15))
    blocked = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=parent_h)
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "PILOT_ENDED"

    # Contrast (injected ``today=`` replays the OLD UTC-date judgment at the
    # same instant against the same stored window): it says "allowed", while
    # the un-injected default (the +8 school date) says "blocked". The
    # divergence is the anchor, nothing else.
    assert safety.pilot_admission_error(SCHOOL, today=date(2026, 6, 15)) is None
    assert safety.pilot_admission_error(SCHOOL) == "PILOT_ENDED"


# ---------------------------------------------------------------------------
# N1 (audit-day4): the ENGINE admit channel checked balance/queue but never
# the pilot gate — a paused or out-of-window school could start fresh L3
# sessions through ``/api/v1/internal/sessions/admit``, bypassing the gate
# the parent door enforces (its docstring even claimed "same gates"). The
# engine refusal must carry the SAME status and code as the parent admit
# (403 + {"code": ...}) so the engine can explain it the same way.
# ---------------------------------------------------------------------------


def _internal_headers(monkeypatch, token="pilot-gate-internal-token") -> dict[str, str]:
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", token)
    return {"X-Internal-Token": token}


def test_engine_admit_respects_pilot_gate(client, monkeypatch):
    token_h = _internal_headers(monkeypatch)
    user_id, parent_h = login_and_consent(client, phone="+861777010028")
    _, ops_h = login_and_consent(client, phone="+861777010029", role="ops")

    def engine_admit(session_id: str):
        return client.post(
            "/api/v1/internal/sessions/admit",
            json={"session_id": session_id, "user_id": user_id, "school_id": SCHOOL},
            headers=token_h,
        )

    # Control: the unconfigured school (the autouse fixture reset the pilot
    # columns) still admits through the engine channel exactly as before —
    # the new gate must not over-block schools the pilot never configured.
    control = engine_admit("engine-pilot-control")
    assert control.status_code == 200, control.text
    assert control.json()["status"] == "ready"
    # Hang the control session up so the later refusals below are judged by
    # the pilot gate alone (not the one-live-avatar-per-parent rule).
    pg.update_session("engine-pilot-control", status="ended", ended_at=None)

    # Paused: BOTH doors refuse, same status, same code.
    assert _put_pilot(client, ops_h, paused=True).status_code == 200
    parent_blocked = client.post(
        "/api/v1/sessions/admit", json={"mode": "text"}, headers=parent_h
    )
    assert parent_blocked.status_code == 403
    assert parent_blocked.json()["detail"]["code"] == "PILOT_PAUSED"
    engine_blocked = engine_admit("engine-pilot-paused")
    assert engine_blocked.status_code == 403, engine_blocked.text
    assert engine_blocked.json()["detail"]["code"] == "PILOT_PAUSED"

    # Expired and not-yet-started windows refuse the engine door too (fixed
    # far-past / far-future windows — never reads the wall clock, the Task 7
    # N4 discipline).
    assert _put_pilot(client, ops_h, paused=False).status_code == 200
    _set_window(client, ops_h, date(2019, 1, 1), date(2020, 1, 1))
    ended = engine_admit("engine-pilot-ended")
    assert ended.status_code == 403, ended.text
    assert ended.json()["detail"]["code"] == "PILOT_ENDED"

    _set_window(client, ops_h, date(2099, 1, 1), date(2099, 12, 31))
    not_started = engine_admit("engine-pilot-not-started")
    assert not_started.status_code == 403, not_started.text
    assert not_started.json()["detail"]["code"] == "PILOT_NOT_STARTED"

    # No refused admit left a session row behind.
    assert (
        db_scalar(
            "SELECT count(*) FROM chat_sessions WHERE id IN "
            "('engine-pilot-paused', 'engine-pilot-ended', 'engine-pilot-not-started')"
        )
        == 0
    )
