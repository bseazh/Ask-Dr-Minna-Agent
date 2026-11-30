"""Domain 6 standalone tests: Safety Alerts, Manual Billing Verification & School Summary.

Locks the Spec 07 redlines as automated assertions:
  - T-07-01  emergency alerts never claim "notified" before real ops acknowledgement
  - T-07-02  manual payment verification credits once, repeated review -> 409
  - T-07-03  school summary is aggregate-only, zero PII
"""
from __future__ import annotations

from minna.domains.safety_admin.alerts import is_high_risk, raise_alert_from_high_risk
from minna.shared.store import default_store
from tests.conftest import login_and_consent


def test_emergency_alert_never_claims_notified_before_delivery(client):
    _, parent_h = login_and_consent(client, phone="+8613600001001", school_id="sz_pilot")
    _, ops_h = login_and_consent(client, phone="+8613600009001", role="ops")

    resources = client.get("/api/v1/emergency/resources").json()
    assert resources["staff_notified"] is False
    assert {h["region"] for h in resources["hotlines"]} == {"CN", "MO"}

    trig = client.post("/api/v1/emergency/trigger", json={"session_id": "ses_emg"}, headers=parent_h).json()
    assert trig["show_notified_badge"] is False

    # Redline: open alert must not pretend delivery happened anywhere in the payload.
    alerts = client.get("/api/v1/admin/alerts", headers=ops_h).json()["alerts"]
    assert len(alerts) == 1
    assert alerts[0]["status"] == "open"
    assert alerts[0]["delivery_confirmed"] is False
    aid = alerts[0]["id"]

    upd = client.patch(
        f"/api/v1/admin/alerts/{aid}",
        json={"status": "acknowledged", "handled_note": "On-call counselor reviewing"},
        headers=ops_h,
    ).json()
    assert upd["alert"]["delivery_confirmed"] is True

    # Status filter + audit trail entries for create/claim.
    open_only = client.get("/api/v1/admin/alerts?status=open", headers=ops_h).json()
    assert open_only["alerts"] == []
    assert any(log["action"] == "safety_alert_created" for log in default_store.audit_logs)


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

    # T-07-02 redline: second approval must 409 and never double-credit.
    again = client.post(
        f"/api/v1/admin/billing/proofs/{proof['id']}/verify",
        json={"approved": True},
        headers=ops_h,
    )
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "PROOF_ALREADY_PROCESSED"
    topups = [
        e for e in default_store.minute_ledger if e["event_type"] == "manual_topup"
    ]
    assert len(topups) == 1
    assert topups[0]["idempotency_key"] == f"manual_topup:{proof['id']}"

    # Rejected proofs are final too: a later approve attempt also 409s.
    proof2 = client.post(
        "/api/v1/billing/proofs",
        json={"proof_cos_key": "proofs/receipt_02.png", "claimed_amount_cents": 500, "requested_minutes": 10},
        headers=parent_h,
    ).json()
    rej = client.post(
        f"/api/v1/admin/billing/proofs/{proof2['id']}/verify",
        json={"approved": False, "reject_reason": "receipt unreadable"},
        headers=ops_h,
    ).json()
    assert rej["status"] == "rejected"
    late = client.post(
        f"/api/v1/admin/billing/proofs/{proof2['id']}/verify",
        json={"approved": True},
        headers=ops_h,
    )
    assert late.status_code == 409

    # T-07-03 redline: aggregate-only school summary, zero PII anywhere in the body.
    summary = client.get("/api/v1/admin/schools/summary", headers=ops_h).json()
    mo = summary["schools"]["mo_pilot"]
    assert mo["parent_count"] == 1
    body_text = str(summary)
    assert "+8613600001002" not in body_text
    assert "receipt" not in body_text
    allowed_keys = {"school_id", "parent_count", "session_count", "billable_seconds", "open_alert_count"}
    assert all(set(row.keys()) <= allowed_keys for row in summary["schools"].values())


def test_brain_high_risk_interception_auto_creates_open_alert(client):
    _, parent_h = login_and_consent(client, phone="+8613600001003", school_id="sz_pilot")
    _, ops_h = login_and_consent(client, phone="+8613600009003", role="ops")
    uid, _ = login_and_consent(client, phone="+8613600001004", school_id="sz_pilot")

    assert is_high_risk("孩子说想死，我该怎么办") is True
    assert is_high_risk("孩子不肯写作业") is False

    created = raise_alert_from_high_risk(
        default_store,
        user_id=uid,
        school_id="sz_pilot",
        session_id="ses_brain",
        utterance="孩子说想死，我该怎么办",
        source="brain_intercept",
    )
    assert created is not None
    assert created["status"] == "open"
    assert created["delivery_confirmed"] is False

    # Non high-risk utterances must not create alerts.
    assert (
        raise_alert_from_high_risk(
            default_store, user_id=uid, school_id="sz_pilot", session_id="ses_brain", utterance="今天孩子心情不错"
        )
        is None
    )

    alerts = client.get("/api/v1/admin/alerts", headers=ops_h).json()["alerts"]
    assert len(alerts) == 1
    # Privacy redline: raw utterance never reaches the stored alert or audit log.
    assert "想死" not in str(alerts[0])
    assert alerts[0]["message_hash"] and alerts[0]["message_hash"] != "想死"


def test_payment_proof_upload_dual_mode_and_full_verification(client, monkeypatch, tmp_path):
    monkeypatch.setenv("PROOF_STORAGE_MODE", "local")
    monkeypatch.setenv("PROOF_LOCAL_DIR", str(tmp_path))
    _, parent_h = login_and_consent(client, phone="+8613600001005", school_id="sz_pilot")
    _, ops_h = login_and_consent(client, phone="+8613600009005", role="ops")

    up = client.post(
        "/api/v1/billing/proofs/upload",
        files={"file": ("receipt.png", b"\x89PNG-fake-bytes", "image/png")},
        headers=parent_h,
    )
    assert up.status_code == 200
    body = up.json()
    assert body["proof_cos_key"].startswith("proofs/")
    assert body["storage_mode"] == "local"
    stored = (tmp_path / body["proof_cos_key"]).read_bytes()
    assert stored == b"\x89PNG-fake-bytes"

    empty = client.post(
        "/api/v1/billing/proofs/upload",
        files={"file": ("receipt.png", b"", "image/png")},
        headers=parent_h,
    )
    assert empty.status_code == 400

    proof = client.post(
        "/api/v1/billing/proofs",
        json={"proof_cos_key": body["proof_cos_key"], "claimed_amount_cents": 3000, "requested_minutes": 5},
        headers=parent_h,
    ).json()
    pending = client.get("/api/v1/admin/billing/proofs?status=pending", headers=ops_h).json()["proofs"]
    assert [p["id"] for p in pending] == [proof["id"]]

    verified = client.post(
        f"/api/v1/admin/billing/proofs/{proof['id']}/verify",
        json={"approved": True},
        headers=ops_h,
    ).json()
    assert verified["status"] == "approved"
    assert verified["new_balance_seconds"] == 1200 + 5 * 60


def test_data_purge_worker_physically_removes_personal_content(client, monkeypatch, tmp_path):
    from minna.domains.safety_admin.storage import LocalProofStorage
    from minna.worker.data_purge import DataPurgeWorker

    monkeypatch.setenv("PROOF_STORAGE_MODE", "local")
    monkeypatch.setenv("PROOF_LOCAL_DIR", str(tmp_path))
    uid, parent_h = login_and_consent(client, phone="+8613600001006", school_id="sz_pilot")
    ops_h = {"Authorization": "Bearer none"}  # worker path needs no admin session

    # Seed personal content: an uploaded proof, a session, and a chat message.
    up = client.post(
        "/api/v1/billing/proofs/upload",
        files={"file": ("receipt.png", b"png-bytes", "image/png")},
        headers=parent_h,
    ).json()
    proof = client.post(
        "/api/v1/billing/proofs",
        json={"proof_cos_key": up["proof_cos_key"], "claimed_amount_cents": 100, "requested_minutes": 1},
        headers=parent_h,
    ).json()
    ses = client.post(
        "/api/v1/sessions/admit", json={"mode": "text"}, headers=parent_h
    ).json()["session_id"]
    default_store.chat_messages.append({"id": "cm_1", "user_id": uid, "content": "hello"})
    default_store.action_plans["plan_1"] = {"id": "plan_1", "user_id": uid, "title": "p"}

    storage = LocalProofStorage(tmp_path)
    worker = DataPurgeWorker(default_store, storage)
    req = worker.enqueue(uid, "sz_pilot")

    results = worker.run_once()
    assert len(results) == 1 and results[0].status == "completed"
    assert results[0].deletion_request_id == req["id"]
    assert results[0].removed["payment_proofs"] == 1
    assert results[0].removed["chat_messages"] == 1
    assert results[0].removed["action_plans"] == 1
    assert results[0].removed["sessions"] == 1

    assert proof["id"] not in default_store.payment_proofs
    assert ses not in default_store.sessions
    assert all(m["user_id"] != uid for m in default_store.chat_messages)
    assert "plan_1" not in default_store.action_plans
    assert not (tmp_path / up["proof_cos_key"]).exists()  # uploaded file physically gone
    assert default_store.users[uid]["status"] == "purged"
    assert default_store.users[uid]["phone_e164"] is None

    # Append-only financial ledger survives the purge (compliance retention).
    assert any(e["user_id"] == uid for e in default_store.minute_ledger)

    # Idempotent: re-running finds nothing pending and removes nothing further.
    second_pass = worker.run_once()
    assert second_pass == []
    assert len(default_store.deletion_requests) == 1

    # A purged account can no longer authenticate.
    res = client.get("/api/v1/ledger/me", headers=parent_h)
    assert res.status_code == 401
