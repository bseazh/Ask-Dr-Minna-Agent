"""WP6.1 (P11 — Spec OPS-3): per-school open-alert threshold + CSV export.

The school summary stays counters-only; the new pair adds the ops worklist
knob: ``alert_threshold`` (per-school, NULL column = the default 3) and
``over_threshold`` (strictly above). The CSV export mirrors ``/summary``
one-to-one and carries no PII, same redline as the JSON.
"""
from __future__ import annotations

from minna.domains.safety_admin.persistence import DEFAULT_ALERT_THRESHOLD

from tests.conftest import login_and_consent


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
