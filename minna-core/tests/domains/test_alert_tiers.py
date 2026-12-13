"""WP6.2b (P7/Q-6): alert triage tiers.

Every alert lands in one of three bands at creation time — ``urgent`` /
``followup`` / ``watch`` (the last one is reserved, never auto-assigned
today). The rule lives in ``persistence.tier_for`` and mirrors the migration
0008 backfill; the desk list sorts ``urgent`` to the top so the on-call desk
reads by severity, not just by time.
"""
from __future__ import annotations

from minna.domains.safety_admin import persistence

from tests.conftest import login_and_consent

INTERNAL_HEADERS = {"X-Internal-Token": "core-internal-token"}


def _report_guardrail(client, user_id: str) -> dict:
    res = client.post(
        "/api/v1/admin/alerts/internal-report",
        json={
            "user_id": user_id,
            "session_id": None,
            "school_id": "sz_pilot",
            "reason_code": "self_harm_or_abuse",
        },
        headers=INTERNAL_HEADERS,
    )
    assert res.status_code == 200, res.text
    return res.json()


def _manual_trigger(client, headers, category: str) -> dict:
    res = client.post(
        "/api/v1/emergency/trigger",
        json={"trigger_category": category},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    return res.json()


def _tiers_newest_first(client, ops_headers) -> list[str]:
    res = client.get("/api/v1/admin/alerts", headers=ops_headers)
    assert res.status_code == 200
    alerts = res.json()["alerts"]
    return [a["tier"] for a in alerts], alerts


def test_tier_for_rule_matrix():
    """The rule the migration backfill mirrors: guardrail always urgent,
    manual bodily-safety codes urgent, manual ``other`` followup."""
    assert persistence.tier_for("guardrail", "self_harm_or_abuse") == "urgent"
    assert persistence.tier_for("guardrail", "other") == "urgent"
    assert persistence.tier_for("parent_trigger", "self_harm_or_abuse") == "urgent"
    assert persistence.tier_for("parent_trigger", "child_at_risk") == "urgent"
    assert persistence.tier_for("parent_trigger", "medical_emergency") == "urgent"
    assert persistence.tier_for("parent_trigger", "weapons_or_violence") == "urgent"
    assert persistence.tier_for("parent_trigger", "other") == "followup"
    assert "watch" in persistence.TIERS  # reserved band exists


def test_guardrail_report_is_urgent_and_manual_other_is_followup(client, monkeypatch):
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "core-internal-token")
    _, parent_h = login_and_consent(client, phone="+861777009001")
    _, ops_h = login_and_consent(client, phone="+861777009002", role="ops")

    urgent = _report_guardrail(client, "usr_guardrail_probe")
    assert urgent["alert_id"]
    manual = _manual_trigger(client, parent_h, "other")
    assert manual["alert_id"]

    tiers, alerts = _tiers_newest_first(client, ops_h)
    by_id = {a["id"]: a for a in alerts}
    assert by_id[urgent["alert_id"]]["tier"] == "urgent"
    assert by_id[manual["alert_id"]]["tier"] == "followup"


def test_manual_bodily_safety_codes_are_urgent(client):
    _, parent_h = login_and_consent(client, phone="+861777009003")
    _, ops_h = login_and_consent(client, phone="+861777009004", role="ops")

    medical = _manual_trigger(client, parent_h, "medical_emergency")
    child = _manual_trigger(client, parent_h, "child_at_risk")

    _, alerts = _tiers_newest_first(client, ops_h)
    by_id = {a["id"]: a for a in alerts}
    assert by_id[medical["alert_id"]]["tier"] == "urgent"
    assert by_id[child["alert_id"]]["tier"] == "urgent"


def test_list_sorts_urgent_above_followup(client):
    """An urgent alert created EARLIER still lists above a newer followup
    (Q-6 置顶): the desk sorts by severity, not by time. (The followup is
    minted second on purpose — plain created_at DESC would flip them.)"""
    _, parent_h = login_and_consent(client, phone="+861777009005")
    _, ops_h = login_and_consent(client, phone="+861777009006", role="ops")

    urgent = _manual_trigger(client, parent_h, "medical_emergency")
    followup = _manual_trigger(client, parent_h, "other")

    tiers, alerts = _tiers_newest_first(client, ops_h)
    assert alerts[0]["id"] == urgent["alert_id"]
    assert alerts[1]["id"] == followup["alert_id"]
    assert tiers[0] == "urgent" and tiers[1] == "followup"
