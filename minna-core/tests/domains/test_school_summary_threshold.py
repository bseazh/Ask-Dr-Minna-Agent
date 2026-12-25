"""WP6.1 (P11 — Spec OPS-3): per-school open-alert threshold + CSV export.

The school summary stays counters-only; the new pair adds the ops worklist
knob: ``alert_threshold`` (per-school, NULL column = the default 3) and
``over_threshold`` (strictly above). The CSV export mirrors ``/summary``
one-to-one and carries no PII, same redline as the JSON.

F26 additions (D-F26-1/2/4 + RF4): the export is rewritten through
``csv.writer`` with ``escape_csv_cell`` on every cell (formula injection via
a crafted school id must arrive neutralised), and the two ops-facing integer
knobs gain sanity upper bounds (``MAX_ALERT_THRESHOLD`` /
``MAX_MEMBER_CAP`` = 100000 → 422 above).
"""
from __future__ import annotations

import csv
import io

import pytest
from sqlalchemy import text

from minna.db.session import get_engine
from minna.domains.safety_admin.persistence import DEFAULT_ALERT_THRESHOLD

from tests.conftest import login_and_consent, seed_account

CSV_HEADER_COLUMNS = [
    "school_id",
    "parent_count",
    "session_count",
    "billable_seconds",
    "manual_topup_seconds",
    "manual_topup_count",
    "open_alert_count",
    "alert_threshold",
    "over_threshold",
]

# Schools inserted by the escaping test (deleted again by the cleanup fixture:
# ``schools`` is seed data and survives the shared truncate).
RISKY_SCHOOL_IDS = ("=cmd|rm_rf", "-minus_school")


@pytest.fixture(autouse=True)
def restore_school_knobs():
    """The shared fixture truncates business tables but keeps ``schools`` rows
    (seed data, ON CONFLICT DO NOTHING) — every knob these tests touch is
    restored so the write never leaks into later test files."""
    yield
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "UPDATE schools SET alert_threshold = NULL, member_cap = NULL, "
                "pilot_started_at = NULL, pilot_ends_at = NULL, paused = false"
            )
        )
        # Children first: minute_ledger is append-only (row-level trigger
        # blocks DELETE), so the parent accounts can only go via TRUNCATE
        # (statement-level, allowed) — the same move conftest uses. CASCADE
        # clears every table FK-referencing users; the next test's reset
        # truncates them again anyway.
        conn.execute(text("TRUNCATE TABLE user_identities, users RESTART IDENTITY CASCADE"))
        for sid in RISKY_SCHOOL_IDS:
            conn.execute(text("DELETE FROM schools WHERE id = :sid"), {"sid": sid})


def _open_alerts(client, headers, count: int) -> None:
    for _ in range(count):
        res = client.post("/api/v1/emergency/trigger", json={}, headers=headers)
        assert res.status_code == 200


def _summary(client, ops_headers) -> dict:
    res = client.get("/api/v1/admin/schools/summary", headers=ops_headers)
    assert res.status_code == 200
    return res.json()["schools"]["sz_pilot"]


def _patch(client, ops_headers, value) -> object:
    return client.patch(
        "/api/v1/admin/schools/sz_pilot/alert-threshold",
        json={"alert_threshold": value},
        headers=ops_headers,
    )


def test_default_threshold_is_three_and_flag_is_strictly_above(client):
    _, parent_h = login_and_consent(client, phone="+8613800177201")
    _, ops_h = login_and_consent(client, phone="+8613800177202", role="ops")

    _open_alerts(client, parent_h, DEFAULT_ALERT_THRESHOLD - 1)  # 2 open
    bucket = _summary(client, ops_h)
    assert bucket["open_alert_count"] == 2
    assert bucket["alert_threshold"] == DEFAULT_ALERT_THRESHOLD == 3
    assert bucket["over_threshold"] is False  # at the threshold is NOT over

    _open_alerts(client, parent_h, 1)  # 3 open == threshold
    assert _summary(client, ops_h)["over_threshold"] is False

    _open_alerts(client, parent_h, 1)  # 4 open > 3
    assert _summary(client, ops_h)["over_threshold"] is True


def test_patch_threshold_round_trip_and_reset(client):
    _, parent_h = login_and_consent(client, phone="+8613800177203")
    _, ops_h = login_and_consent(client, phone="+8613800177204", role="ops")
    _open_alerts(client, parent_h, 4)  # over the default

    raised = _patch(client, ops_h, 10)
    assert raised.status_code == 200
    assert raised.json()["effective_threshold"] == 10
    bucket = _summary(client, ops_h)
    assert bucket["alert_threshold"] == 10
    assert bucket["over_threshold"] is False  # 4 <= 10

    reset = _patch(client, ops_h, None)
    assert reset.status_code == 200
    assert reset.json()["effective_threshold"] == DEFAULT_ALERT_THRESHOLD
    bucket = _summary(client, ops_h)
    assert bucket["alert_threshold"] == DEFAULT_ALERT_THRESHOLD
    assert bucket["over_threshold"] is True  # 4 > 3 again


def test_patch_validates_value_and_school(client):
    _, ops_h = login_and_consent(client, phone="+8613800177205", role="ops")

    assert _patch(client, ops_h, 0).status_code == 422
    assert _patch(client, ops_h, -3).status_code == 422

    missing = client.patch(
        "/api/v1/admin/schools/sz_ghost/alert-threshold",
        json={"alert_threshold": 5},
        headers=ops_h,
    )
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "SCHOOL_NOT_FOUND"


def test_parent_cannot_set_threshold(client):
    _, parent_h = login_and_consent(client, phone="+8613800177206")
    res = _patch(client, parent_h, 5)
    assert res.status_code == 403


def test_csv_export_mirrors_summary_without_pii(client):
    parent_phone = "+8613800177207"
    _, parent_h = login_and_consent(client, phone=parent_phone)
    _, ops_h = login_and_consent(client, phone="+8613800177208", role="ops")
    _, reviewer_h = login_and_consent(client, phone="+8613800177209", role="reviewer")
    _open_alerts(client, parent_h, 4)

    csv_res = client.get("/api/v1/admin/schools/summary/export", headers=ops_h)
    assert csv_res.status_code == 200
    assert csv_res.headers["content-type"].startswith("text/csv")
    assert "attachment" in csv_res.headers.get("content-disposition", "")

    lines = csv_res.text.strip().splitlines()
    assert lines[0] == (
        "school_id,parent_count,session_count,billable_seconds,"
        "manual_topup_seconds,manual_topup_count,open_alert_count,"
        "alert_threshold,over_threshold"
    )
    sz_row = next(line for line in lines[1:] if line.startswith("sz_pilot,"))
    cols = sz_row.split(",")
    assert cols[6] == "4"  # open_alert_count
    assert cols[7] == str(DEFAULT_ALERT_THRESHOLD)
    assert cols[8] == "true"  # 4 > 3

    # Reviewer may read the export too; a parent may not.
    assert client.get("/api/v1/admin/schools/summary/export", headers=reviewer_h).status_code == 200
    assert client.get("/api/v1/admin/schools/summary/export", headers=parent_h).status_code == 403

    # Same redline as the JSON summary: numbers only, no phone, no content.
    assert parent_phone not in csv_res.text


# ---------------------------------------------------------------------------
# F26 (D-F26-1/2): CSV export via csv.writer with formula-injection escaping
# ---------------------------------------------------------------------------

def _insert_school(school_id: str) -> None:
    """Schools have no create API — tests insert the row directly."""
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "INSERT INTO schools (id, code, name) VALUES (:id, :code, :name) "
                "ON CONFLICT (id) DO NOTHING"
            ),
            {"id": school_id, "code": school_id, "name": "注入测试学校"},
        )


def test_school_summary_csv_escapes_formula_leading_chars(client):
    """D-F26-1/2: the export writes rows through ``csv.writer`` and passes
    every cell through ``escape_csv_cell`` — a school id a spreadsheet would
    execute as a formula (``=``/``-`` leading) arrives with the ``'``
    neutralising prefix, and the whole body still parses as CSV (the header
    and 9 columns stay unchanged)."""
    # A parent in the school is what puts the id into the summary buckets
    # (the aggregates group over users/chat_sessions, not schools). One
    # phone per school: seed_account keeps the ORIGINAL school for an
    # existing phone, so sharing one would not cover both ids.
    for sid, phone in zip(RISKY_SCHOOL_IDS, ("+8613800177221", "+8613800177222")):
        _insert_school(sid)
        seed_account(phone=phone, school_id=sid)
    _, ops_h = login_and_consent(client, phone="+8613800177223", role="ops")

    res = client.get("/api/v1/admin/schools/summary/export", headers=ops_h)
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/csv")

    rows = list(csv.reader(io.StringIO(res.text)))
    assert rows[0] == CSV_HEADER_COLUMNS  # header unchanged by the rewrite
    assert all(len(row) == 9 for row in rows)  # whole body parses, 9 cols each

    for sid in RISKY_SCHOOL_IDS:
        exported = next(row for row in rows[1:] if row[0].lstrip("'") == sid)
        assert exported[0] == f"'{sid}"  # the spreadsheet-neutralising prefix

    # The JSON summary keeps the raw ids: escaping lives at the export boundary.
    summary = client.get("/api/v1/admin/schools/summary", headers=ops_h)
    assert summary.status_code == 200
    for sid in RISKY_SCHOOL_IDS:
        assert sid in summary.json()["schools"]


# ---------------------------------------------------------------------------
# F26 (RF4 / D-F26-4): sanity upper bounds on the ops integer knobs
# ---------------------------------------------------------------------------

def test_threshold_upper_bound(client):
    """``alert_threshold`` above 100000 is a typo or abuse → 422
    INVALID_THRESHOLD; exactly 100000 is accepted (boundary is inclusive)."""
    _, ops_h = login_and_consent(client, phone="+8613800177223", role="ops")

    huge = _patch(client, ops_h, 10**9)
    assert huge.status_code == 422
    assert huge.json()["detail"]["code"] == "INVALID_THRESHOLD"

    ok = _patch(client, ops_h, 100000)
    assert ok.status_code == 200
    assert ok.json()["effective_threshold"] == 100000


def test_member_cap_upper_bound(client):
    """``member_cap`` above 100000 → 422 INVALID_MEMBER_CAP; exactly 100000
    is accepted (boundary is inclusive)."""
    _, ops_h = login_and_consent(client, phone="+8613800177224", role="ops")

    def _put_cap(value: int):
        return client.put(
            "/api/v1/admin/schools/sz_pilot/pilot",
            json={"member_cap": value},
            headers=ops_h,
        )

    huge = _put_cap(10**9)
    assert huge.status_code == 422
    assert huge.json()["detail"]["code"] == "INVALID_MEMBER_CAP"

    ok = _put_cap(100000)
    assert ok.status_code == 200
    assert ok.json()["member_cap"] == 100000


def test_upper_bound_constants_are_pinned():
    """RF4: the bounds live as named constants on the safety_admin router so
    tests and ops docs can cite one number."""
    from minna.domains.safety_admin.router import MAX_ALERT_THRESHOLD, MAX_MEMBER_CAP

    assert MAX_ALERT_THRESHOLD == 100000
    assert MAX_MEMBER_CAP == 100000
