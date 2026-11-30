"""Domain 6 standalone tests: Safety Alerts, Manual Billing Verification & School Summary."""
from __future__ import annotations

from tests.conftest import login_and_consent


def test_emergency_alert_never_claims_notified_before_delivery(client):
    _, parent_h = login_and_consent(client, phone="+8613600001001", school_id="sz_pilot")
    _, ops_h = login_and_consent(client, phone="+8613600009001", role="ops")

    trig = client.post("/api/v1/emergency/trigger", json={"session_id": "ses_emg"}, headers=parent_h).json()
    assert trig["show_notified_badge"] is False

    alerts = client.get("/api/v1/admin/alerts", headers=ops_h).json()["alerts"]
    assert len(alerts) == 1
    aid = alerts[0]["id"]
    upd = client.patch(
        f"/api/v1/admin/alerts/{aid}",
        json={"status": "acknowledged", "handled_note": "On-call counselor reviewing"},
        headers=ops_h,
    ).json()
    assert upd["alert"]["delivery_confirmed"] is True


def test_manual_payment_verification_and_school_summary(client):
    _, parent_h = login_and_consent(client, phone="+8613600001002", school_id="mo_pilot")
    _, ops_h = login_and_consent(client, phone="+8613600009002", role="ops")

    proof = client.post(
        "/api/v1/billing/proofs",
        json={"proof_cos_key": "proofs/receipt_01.png", "claimed_amount_cents": 9900, "requested_minutes": 30},
        headers=parent_h,
    ).json()
    verified = client.post(
        f"/api/v1/admin/billing/proofs/{proof['id']}/verify",
        json={"approved": True},
        headers=ops_h,
    ).json()
    assert verified["status"] == "approved"
    assert verified["new_balance_seconds"] == 1200 + 30 * 60

    summary = client.get("/api/v1/admin/schools/summary", headers=ops_h).json()["schools"]
    assert summary["mo_pilot"]["parent_count"] == 1
