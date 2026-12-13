"""Domain 6 tests: Safety Alerts, Manual Billing Verification & School Summary.

Spec 07 test plan:
- ``T-07-01`` a triggered emergency never advertises "notified" until a real
  on-call operator claims it (both store backends).
- ``T-07-02`` a 30-minute proof approves exactly once (+1800s) and a duplicate
  approve is ``409 PROOF_ALREADY_PROCESSED`` (both store backends).
- ``T-07-03`` the school summary is aggregate numbers only: the serialised body
  contains no phone number and no conversation text.

The first cases run on the in-memory store; the ``pg_*`` cases flip
``MINNA_STORE_BACKEND=postgres`` and exercise the same contracts against the
real ``safety_alerts`` / ``payment_proofs`` / ``minute_ledger`` / ``audit_logs``
tables, then purge every row they created (lifting the append-only trigger only
inside that cleanup transaction).
"""
from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import text

from minna.db.session import get_engine, get_session_factory
from minna.worker import data_purge
from tests.conftest import login_and_consent

PARENT_PHONE_MEM = "+8613600001001"
OPS_PHONE_MEM = "+8613600009001"
SECRET_SENTINEL = "隐私暗号ZEBRA-7788"
INTERNAL_TOKEN = "spec07-internal-token"


# ---------------------------------------------------------------------------
# Memory mode: emergency loop (T-07-01)
# ---------------------------------------------------------------------------

def test_emergency_alert_never_claims_notified_before_delivery(client):
    _, parent_h = login_and_consent(client, phone=PARENT_PHONE_MEM, school_id="sz_pilot")
    _, ops_h = login_and_consent(client, phone=OPS_PHONE_MEM, role="ops")

    trig = client.post("/api/v1/emergency/trigger", json={"session_id": "ses_emg"}, headers=parent_h).json()
    assert trig["show_notified_badge"] is False
    assert trig["delivery_confirmed"] is False

    # The resources endpoint can never advertise a notification either.
    resources = client.get("/api/v1/emergency/resources").json()
    assert resources["staff_notified"] is False
    assert resources["show_notified_badge"] is False
    numbers = {h["number"] for h in resources["hotlines"]}
    assert {"120", "110", "999"} <= numbers

    alerts = client.get("/api/v1/admin/alerts", headers=ops_h).json()["alerts"]
    assert len(alerts) == 1
    fresh = alerts[0]
    assert fresh["status"] == "open"
    assert fresh["delivery_confirmed"] is False
    aid = fresh["id"]
    upd = client.patch(
        f"/api/v1/admin/alerts/{aid}",
        json={"status": "acknowledged", "handled_note": "On-call counselor reviewing"},
        headers=ops_h,
    ).json()
    assert upd["alert"]["delivery_confirmed"] is True
    assert upd["alert"]["handled_by"] is not None

    done = client.patch(
        f"/api/v1/admin/alerts/{aid}", json={"status": "resolved"}, headers=ops_h
    ).json()["alert"]
    assert done["status"] == "resolved"
    assert done["delivery_confirmed"] is True
    assert done["resolved_at"] is not None


def test_alert_list_is_newest_first_and_parent_role_is_forbidden(client):
    _, parent_h = login_and_consent(client, phone="+8613600001003", school_id="sz_pilot")
    _, ops_h = login_and_consent(client, phone="+8613600009003", role="ops")

    assert client.get("/api/v1/admin/alerts", headers=parent_h).status_code == 403

    first = client.post("/api/v1/emergency/trigger", json={}, headers=parent_h).json()["alert_id"]
    second = client.post("/api/v1/emergency/trigger", json={}, headers=parent_h).json()["alert_id"]
    ids = [a["id"] for a in client.get("/api/v1/admin/alerts", headers=ops_h).json()["alerts"]]
    assert ids[0] == second and first in ids


def test_internal_report_alert_requires_internal_token(client, monkeypatch):
    """Brain -> alert channel: token gate plus reason-code-only payloads."""
    monkeypatch.delenv("MINNA_CORE_INTERNAL_TOKEN", raising=False)
    url = "/api/v1/admin/alerts/internal-report"
    body = {"user_id": "usr_missing", "reason_code": "self_harm_or_abuse"}
    assert client.post(url, json=body).status_code == 503

    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", INTERNAL_TOKEN)
    assert client.post(url, json=body).status_code == 401
    assert (
        client.post(url, json=body, headers={"X-Internal-Token": "wrong"}).status_code == 401
    )

    bad_code = client.post(
        url,
        json={"user_id": "usr_x", "reason_code": "孩子说不想活了"},
        headers={"X-Internal-Token": INTERNAL_TOKEN},
    )
    assert bad_code.status_code == 400
    assert bad_code.json()["detail"]["code"] == "INVALID_REASON_CODE"

    _, parent_h = login_and_consent(client, phone="+8613600001004", school_id="sz_pilot")
    uid, _ = login_and_consent(client, phone="+8613600001005", school_id="sz_pilot")
    trig = client.post("/api/v1/emergency/trigger", json={}, headers=parent_h).json()

    ok = client.post(
        url,
        json={"user_id": uid, "session_id": "ses_brain", "reason_code": "self_harm_or_abuse"},
        headers={"X-Internal-Token": INTERNAL_TOKEN},
    )
    assert ok.status_code == 200
    payload = ok.json()
    assert payload["show_notified_badge"] is False
    assert payload["delivery_confirmed"] is False

    _, ops_h = login_and_consent(client, phone="+8613600009004", role="ops")
    alerts = client.get("/api/v1/admin/alerts", headers=ops_h).json()["alerts"]
    by_source = {a["id"]: a for a in alerts}
    assert by_source[payload["alert_id"]]["source"] == "brain_internal"
    assert by_source[payload["alert_id"]]["trigger_category"] == "self_harm_or_abuse"
    assert by_source[trig["alert_id"]]["source"] == "parent_trigger"
    # The reason travels as a code: the raw Chinese sentence is nowhere in the table.
    assert all("不想活" not in json.dumps(a, ensure_ascii=False) for a in alerts)


# ---------------------------------------------------------------------------
# Memory mode: manual payment verification (T-07-02)
# ---------------------------------------------------------------------------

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


def test_proof_approve_credits_once_and_duplicate_is_409(client):
    """T-07-02: 30 minutes -> +1800s exactly once, second approve is a 409."""
    _, parent_h = login_and_consent(client, phone="+8613600001006", school_id="sz_pilot")
    _, ops_h = login_and_consent(client, phone="+8613600009005", role="ops")

    proof = client.post(
        "/api/v1/billing/proofs",
        json={"storage_key": "proofs/receipt_mem.png", "requested_seconds": 1800},
        headers=parent_h,
    ).json()
    assert proof["status"] == "pending"

    first = client.post(
        f"/api/v1/admin/billing/proofs/{proof['id']}/verify", json={"approved": True}, headers=ops_h
    )
    assert first.status_code == 200
    body = first.json()
    assert body["credited_seconds"] == 1800
    assert body["new_balance_seconds"] == 1200 + 1800

    second = client.post(
        f"/api/v1/admin/billing/proofs/{proof['id']}/verify", json={"approved": True}, headers=ops_h
    )
    assert second.status_code == 409
    assert second.json()["detail"]["code"] == "PROOF_ALREADY_PROCESSED"

    from db_helpers import db_rows

    topups = db_rows("minute_ledger", where="event_type = 'manual_topup'")
    assert len(topups) == 1
    assert topups[0]["idempotency_key"] == f"manual_topup:{proof['id']}"
    assert topups[0]["balance_after_seconds"] == 1200 + 1800

    mine = client.get("/api/v1/billing/me", headers=parent_h).json()
    assert mine["balance_seconds"] == 1200 + 1800
    assert [p["status"] for p in mine["proofs"]] == ["approved"]

    # Reject path: no ledger row, no balance change.
    other = client.post(
        "/api/v1/billing/proofs",
        json={"storage_key": "proofs/receipt_mem_2.png", "requested_minutes": 30},
        headers=parent_h,
    ).json()
    rejected = client.post(
        f"/api/v1/admin/billing/proofs/{other['id']}/verify",
        json={"approved": False, "reject_reason": "转账截图不清晰"},
        headers=ops_h,
    ).json()
    assert rejected["status"] == "rejected"
    from db_helpers import db_rows

    assert len(db_rows("minute_ledger", where="event_type = 'manual_topup'")) == 1
    assert client.get("/api/v1/billing/me", headers=parent_h).json()["balance_seconds"] == 1200 + 1800


def test_proof_multipart_upload_and_invalid_amount(client):
    _, parent_h = login_and_consent(client, phone="+8613600001007", school_id="sz_pilot")
    res = client.post(
        "/api/v1/billing/proofs",
        files={"file": ("receipt.png", b"fake-png-bytes", "image/png")},
        data={"requested_minutes": "30", "note": "微信转账30分钟"},
        headers=parent_h,
    )
    assert res.status_code == 200
    proof = res.json()
    assert proof["storage_key"].startswith("payment_proofs/")
    assert len(proof["checksum_sha256"]) == 64
    assert proof["requested_seconds"] == 1800
    assert proof["status"] == "pending"

    bad = client.post(
        "/api/v1/billing/proofs", json={"storage_key": "proofs/x.png", "requested_seconds": 0}, headers=parent_h
    )
    assert bad.status_code == 400
    missing = client.post("/api/v1/billing/proofs", json={"requested_minutes": 10}, headers=parent_h)
    assert missing.status_code == 400


# ---------------------------------------------------------------------------
# Memory mode: school summary zero PII (T-07-03)
# ---------------------------------------------------------------------------

def test_school_summary_is_numbers_only_zero_pii(client):
    """T-07-03: the serialised body carries counts only — no phone, no content."""
    _, parent_h = login_and_consent(client, phone="+8613600001008", school_id="sz_pilot")
    _, ops_h = login_and_consent(client, phone="+8613600009006", role="ops")

    # Only L3 avatar sessions accumulate billable seconds (L1/L2 are free).
    l3 = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=parent_h).json()
    client.post(f"/api/v1/sessions/{l3['session_id']}/first-utterance", headers=parent_h)
    client.post(
        f"/api/v1/sessions/{l3['session_id']}/messages",
        json={"role": "parent", "content": SECRET_SENTINEL},
        headers=parent_h,
    )
    client.post(
        f"/api/v1/sessions/{l3['session_id']}/finish",
        json={"billable_seconds": 300},
        headers=parent_h,
    )

    res = client.get("/api/v1/admin/schools/summary", headers=ops_h)
    assert res.status_code == 200
    raw = json.dumps(res.json(), ensure_ascii=False)
    assert "+8613600001008" not in raw
    assert PARENT_PHONE_MEM not in raw
    assert OPS_PHONE_MEM not in raw
    assert SECRET_SENTINEL not in raw
    summary = res.json()["schools"]
    assert summary["sz_pilot"]["session_count"] == 1
    assert summary["sz_pilot"]["billable_seconds"] == 300
    assert summary["sz_pilot"]["parent_count"] == 1
    for school in summary.values():
        # WP6.1 (P11) adds the threshold pair: an int knob plus its flag.
        assert isinstance(school["alert_threshold"], int)
        assert isinstance(school["over_threshold"], bool)
        assert all(
            isinstance(v, int) for k, v in school.items()
            if k not in ("alert_threshold", "over_threshold")
        )


# ---------------------------------------------------------------------------
# Data purge worker (M2 follow-through)
# ---------------------------------------------------------------------------

def test_data_purge_is_idempotent_and_audited(client):
    from db_helpers import db_execute, db_rows, db_scalar

    parent_id, _ = login_and_consent(client, phone="+8613600001009", school_id="sz_pilot")
    params = {"uid": parent_id}

    db_execute(
        "INSERT INTO chat_sessions (id, school_id, user_id, mode, status, billable_seconds) "
        "VALUES ('ses_purge', 'sz_pilot', :uid, 'text', 'ended', 60)",
        params,
    )
    db_execute(
        "INSERT INTO chat_messages (id, school_id, session_id, user_id, role, content) "
        "VALUES ('msg_purge', 'sz_pilot', 'ses_purge', :uid, 'parent', :content)",
        {**params, "content": SECRET_SENTINEL},
    )
    db_execute(
        "INSERT INTO action_plans (id, school_id, user_id, title) "
        "VALUES ('pln_purge', 'sz_pilot', :uid, 't')",
        params,
    )
    db_execute(
        "INSERT INTO session_reports (id, school_id, user_id, content) "
        "VALUES ('rep_purge', 'sz_pilot', :uid, :content)",
        {**params, "content": SECRET_SENTINEL},
    )
    db_execute(
        "INSERT INTO deletion_requests (id, school_id, user_id, trigger, status) "
        "VALUES ('del_purge', 'sz_pilot', :uid, 'withdraw_consent', 'pending')",
        params,
    )

    first = data_purge.process_pending_once()
    assert first["backend"] == "postgres"
    assert [row["request_id"] for row in first["processed"]] == ["del_purge"]
    assert first["failed"] == []
    assert db_rows("chat_messages", where="user_id = :uid", params=params) == []
    assert db_scalar("SELECT count(*) FROM chat_sessions WHERE user_id = :uid", params) == 0
    assert db_rows("action_plans", where="user_id = :uid", params=params) == []
    assert db_rows("session_reports", where="user_id = :uid", params=params) == []
    request = db_rows("deletion_requests", order_by="requested_at, id", where="id = 'del_purge'")[0]
    assert request["status"] == "purged"
    assert request["completed_at"] is not None
    audits = db_rows("audit_logs", where="action = 'data_purge_completed'")
    assert audits
    # No conversation text leaks into the audit trail.
    assert SECRET_SENTINEL not in json.dumps(audits, ensure_ascii=False, default=str)

    second = data_purge.process_pending_once()
    assert second["processed"] == []
    assert second["remaining"] == 0


def test_data_purge_removes_payment_proof_files(client):
    """M2 follow-through (PR #21 increment): withdrawing consent clears the
    uploaded proof file itself, not just the ``payment_proofs`` metadata row."""
    from db_helpers import db_execute, db_scalar
    from minna.db.adapters import get_storage

    parent_id, _ = login_and_consent(client, phone="+8613600001010", school_id="sz_pilot")
    params = {"uid": parent_id}

    storage = get_storage()
    storage_key, _checksum = storage.save("proof.png", b"\x89PNG-proof-bytes", prefix="payment_proofs")
    db_execute(
        "INSERT INTO payment_proofs (id, school_id, user_id, storage_key, status) "
        "VALUES ('pay_purge', 'sz_pilot', :uid, :key, 'pending')",
        {**params, "key": storage_key},
    )
    db_execute(
        "INSERT INTO deletion_requests (id, school_id, user_id, trigger, status) "
        "VALUES ('del_proof', 'sz_pilot', :uid, 'withdraw_consent', 'pending')",
        params,
    )

    first = data_purge.process_pending_once()
    assert first["processed"][0]["purged_rows"]["payment_proofs"] == 1
    assert first["processed"][0]["proof_files_removed"] == 1
    assert db_scalar("SELECT count(*) FROM payment_proofs WHERE user_id = :uid", params) == 0
    # The stored object is physically gone from the local storage root.
    with pytest.raises(OSError):
        storage.open(storage_key)
    # A second removal reports nothing left to delete.
    assert storage.remove(storage_key) is False


def test_data_purge_leaves_completed_requests_alone(client):
    from db_helpers import db_execute, db_rows

    parent_id, _ = login_and_consent(client, phone="+8613600001011", school_id="sz_pilot")
    db_execute(
        "INSERT INTO deletion_requests (id, school_id, user_id, trigger, status) "
        "VALUES ('del_done', 'sz_pilot', :uid, 'withdraw_consent', 'completed')",
        {"uid": parent_id},
    )
    summary = data_purge.process_pending_once()
    assert summary["processed"] == []
    assert db_rows("deletion_requests", order_by="requested_at, id", where="id = 'del_done'")[0][
        "status"
    ] == "completed"


# ---------------------------------------------------------------------------
# PostgreSQL mode (same contracts against the real tables)
# ---------------------------------------------------------------------------

_PG_TABLES_BY_USER = (
    ("safety_alerts", "user_id"),
    ("payment_proofs", "user_id"),
    ("chat_messages", "user_id"),
    ("chat_sessions", "user_id"),
    ("action_plans", "user_id"),
    ("session_reports", "user_id"),
    ("deletion_requests", "user_id"),
    ("consent_records", "user_id"),
    ("user_identities", "user_id"),
    ("minute_ledger", "user_id"),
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
def pg_rows(pg_backend):
    """Track every id the test creates and purge all related PG rows afterwards."""
    created: dict[str, list[str]] = {"users": [], "targets": []}
    yield created
    user_ids = list(dict.fromkeys(created["users"]))
    if not user_ids:
        return
    target_ids = list(dict.fromkeys(created["targets"] + user_ids))
    with get_engine().begin() as conn:
        # minute_ledger is append-only by trigger; lift the guard only inside
        # this transaction so test rows can be removed, then restore it.
        conn.exec_driver_sql("ALTER TABLE minute_ledger DISABLE TRIGGER trg_minute_ledger_append_only")
        try:
            for table, column in _PG_TABLES_BY_USER:
                conn.execute(text(f"DELETE FROM {table} WHERE {column} = ANY(:ids)"), {"ids": user_ids})
            conn.execute(
                text("DELETE FROM audit_logs WHERE target_id = ANY(:tids) OR actor_id = ANY(:ids)"),
                {"tids": target_ids, "ids": user_ids},
            )
        finally:
            conn.exec_driver_sql("ALTER TABLE minute_ledger ENABLE TRIGGER trg_minute_ledger_append_only")


def _register_pg_user(client, pg_rows: dict[str, list[str]], phone: str, role: str = "parent") -> dict:
    """WP2 第 3 步后验证码接口只建家长：员工号由夹具直写库造出再自签令牌。"""
    from tests.conftest import login_and_consent

    uid, headers = login_and_consent(client, phone=phone, role=role)
    pg_rows["users"].append(uid)
    return {"user_id": uid, "headers": headers}


def test_pg_emergency_claim_loop_persists(client, pg_rows):
    """T-07-01 on postgres: pending until a real claim, then delivered."""
    parent = _register_pg_user(client, pg_rows, _pg_phone())
    ops = _register_pg_user(client, pg_rows, _pg_phone(), role="ops")

    client.post("/api/v1/consent/accept", json={}, headers=parent["headers"])
    trig = client.post(
        "/api/v1/emergency/trigger", json={"session_id": "ses_pg_emg"}, headers=parent["headers"]
    ).json()
    pg_rows["targets"].append(trig["alert_id"])
    assert trig["show_notified_badge"] is False

    alerts = client.get("/api/v1/admin/alerts", headers=ops["headers"]).json()["alerts"]
    assert alerts and alerts[0]["id"] == trig["alert_id"]
    assert alerts[0]["delivery_confirmed"] is False

    upd = client.patch(
        f"/api/v1/admin/alerts/{trig['alert_id']}",
        json={"status": "acknowledged", "handled_note": "ops on it"},
        headers=ops["headers"],
    ).json()["alert"]
    assert upd["delivery_confirmed"] is True
    assert upd["handled_by"] == ops["user_id"]
    assert upd["acknowledged_at"] is not None

    with get_session_factory()() as session:
        row = session.execute(
            text("SELECT status, delivery_status, acknowledged_by, acknowledged_at FROM safety_alerts WHERE id = :aid"),
            {"aid": trig["alert_id"]},
        ).one()
        audit = session.execute(
            text(
                "SELECT count(*) FROM audit_logs WHERE target_type = 'safety_alert' "
                "AND target_id = :aid AND action = 'alert_acknowledged'"
            ),
            {"aid": trig["alert_id"]},
        ).scalar_one()
    assert row.status == "acknowledged"
    assert row.delivery_status == "delivered"
    assert row.acknowledged_by == ops["user_id"]
    assert row.acknowledged_at is not None
    assert audit == 1


def test_pg_proof_approve_credits_once(client, pg_rows):
    """T-07-02 on postgres: one atomic credit, duplicate approve is a 409."""
    parent = _register_pg_user(client, pg_rows, _pg_phone())
    ops = _register_pg_user(client, pg_rows, _pg_phone(), role="ops")
    client.post("/api/v1/consent/accept", json={}, headers=parent["headers"])

    base = client.get("/api/v1/billing/me", headers=parent["headers"]).json()["balance_seconds"]
    proof = client.post(
        "/api/v1/billing/proofs",
        files={"file": ("receipt_pg.png", b"pg-proof-bytes", "image/png")},
        data={"requested_minutes": "30"},
        headers=parent["headers"],
    ).json()
    pg_rows["targets"].append(proof["id"])
    assert proof["status"] == "pending"

    first = client.post(
        f"/api/v1/admin/billing/proofs/{proof['id']}/verify", json={"approved": True}, headers=ops["headers"]
    )
    assert first.status_code == 200
    body = first.json()
    assert body["credited_seconds"] == 1800
    assert body["new_balance_seconds"] == base + 1800

    second = client.post(
        f"/api/v1/admin/billing/proofs/{proof['id']}/verify", json={"approved": True}, headers=ops["headers"]
    )
    assert second.status_code == 409
    assert second.json()["detail"]["code"] == "PROOF_ALREADY_PROCESSED"

    with get_session_factory()() as session:
        rows = session.execute(
            text(
                "SELECT delta_seconds, balance_after_seconds, idempotency_key FROM minute_ledger "
                "WHERE user_id = :uid AND event_type = 'manual_topup'"
            ),
            {"uid": parent["user_id"]},
        ).all()
    assert len(rows) == 1  # exactly one credit, never two
    assert rows[0].delta_seconds == 1800
    assert rows[0].balance_after_seconds == base + 1800
    assert rows[0].idempotency_key == f"manual_topup:{proof['id']}"

    rejected = client.post(
        "/api/v1/billing/proofs",
        json={"storage_key": "proofs/pg_reject.png", "requested_seconds": 600},
        headers=parent["headers"],
    ).json()
    pg_rows["targets"].append(rejected["id"])
    rej = client.post(
        f"/api/v1/admin/billing/proofs/{rejected['id']}/verify",
        json={"approved": False, "reject_reason": "凭证不清晰"},
        headers=ops["headers"],
    ).json()
    assert rej["status"] == "rejected"
    with get_session_factory()() as session:
        count = session.execute(
            text("SELECT count(*) FROM minute_ledger WHERE user_id = :uid AND event_type = 'manual_topup'"),
            {"uid": parent["user_id"]},
        ).scalar_one()
        proof_row = session.execute(
            text("SELECT status, reviewed_by FROM payment_proofs WHERE id = :pid"), {"pid": rejected["id"]}
        ).one()
    assert count == 1  # reject never writes a ledger row
    assert proof_row.status == "rejected"
    assert proof_row.reviewed_by == ops["user_id"]

    mine = client.get("/api/v1/billing/me", headers=parent["headers"]).json()
    assert mine["balance_seconds"] == base + 1800
    assert sorted(p["status"] for p in mine["proofs"]) == ["approved", "rejected"]


def test_pg_internal_report_and_school_summary_zero_pii(client, pg_rows, monkeypatch):
    """T-07-03 on postgres: brain channel works and the summary stays number-only."""
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", INTERNAL_TOKEN)
    parent_phone = _pg_phone()
    parent = _register_pg_user(client, pg_rows, parent_phone)
    ops = _register_pg_user(client, pg_rows, _pg_phone(), role="ops")
    client.post("/api/v1/consent/accept", json={}, headers=parent["headers"])

    reported = client.post(
        "/api/v1/admin/alerts/internal-report",
        json={"user_id": parent["user_id"], "session_id": "ses_pg_brain", "reason_code": "child_at_risk"},
        headers={"X-Internal-Token": INTERNAL_TOKEN},
    )
    assert reported.status_code == 200
    pg_rows["targets"].append(reported.json()["alert_id"])

    l3 = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=parent["headers"]).json()
    client.post(f"/api/v1/sessions/{l3['session_id']}/first-utterance", headers=parent["headers"])
    client.post(
        f"/api/v1/sessions/{l3['session_id']}/messages",
        json={"role": "parent", "content": SECRET_SENTINEL},
        headers=parent["headers"],
    )
    client.post(
        f"/api/v1/sessions/{l3['session_id']}/finish", json={"billable_seconds": 120}, headers=parent["headers"]
    )

    res = client.get("/api/v1/admin/schools/summary", headers=ops["headers"])
    assert res.status_code == 200
    raw = json.dumps(res.json(), ensure_ascii=False)
    assert SECRET_SENTINEL not in raw
    assert parent_phone not in raw  # no phone number in the aggregate body
    schools = res.json()["schools"]
    # The pilot DB is shared, so only relative figures are stable here.
    assert any(
        row["session_count"] >= 1 and row["billable_seconds"] >= 120 for row in schools.values()
    )
    assert all(isinstance(v, int) for row in schools.values() for v in row.values())

    alerts = client.get("/api/v1/admin/alerts", headers=ops["headers"]).json()["alerts"]
    brain_alerts = [a for a in alerts if a["source"] == "brain_internal"]
    assert brain_alerts and brain_alerts[0]["trigger_category"] == "child_at_risk"
    assert SECRET_SENTINEL not in json.dumps(alerts, ensure_ascii=False)


def test_pg_data_purge_purges_pending_rows(client, pg_rows):
    """Spec 07 Step 3 on postgres: physical DELETE + purged + audit, idempotent."""
    parent = _register_pg_user(client, pg_rows, _pg_phone())
    client.post("/api/v1/consent/accept", json={}, headers=parent["headers"])
    uid = parent["user_id"]

    l1 = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=parent["headers"]).json()
    client.post(
        f"/api/v1/sessions/{l1['session_id']}/messages",
        json={"role": "parent", "content": SECRET_SENTINEL},
        headers=parent["headers"],
    )
    client.post(
        f"/api/v1/sessions/{l1['session_id']}/finish", json={"billable_seconds": 30}, headers=parent["headers"]
    )
    with get_session_factory()() as session:
        session.execute(
            text(
                "INSERT INTO deletion_requests (id, school_id, user_id, trigger, status) "
                "VALUES ('del_pg_test', 'sz_pilot', :uid, 'withdraw_consent', 'pending')"
            ),
            {"uid": uid},
        )
        session.commit()

    first = data_purge.process_pending_once()
    assert first["backend"] == "postgres"
    assert any(row["request_id"] == "del_pg_test" for row in first["processed"])
    purged = [row for row in first["processed"] if row["request_id"] == "del_pg_test"][0]["purged_rows"]
    assert purged["chat_messages"] >= 1
    assert purged["chat_sessions"] >= 1

    with get_session_factory()() as session:
        assert session.execute(
            text("SELECT count(*) FROM chat_messages WHERE user_id = :uid"), {"uid": uid}
        ).scalar_one() == 0
        assert session.execute(
            text("SELECT count(*) FROM chat_sessions WHERE user_id = :uid"), {"uid": uid}
        ).scalar_one() == 0
        status = session.execute(
            text("SELECT status, completed_at FROM deletion_requests WHERE id = 'del_pg_test'")
        ).one()
        audit = session.execute(
            text(
                "SELECT detail FROM audit_logs WHERE action = 'data_purge_completed' "
                "AND target_id = :uid ORDER BY created_at DESC LIMIT 1"
            ),
            {"uid": uid},
        ).scalar_one()
    assert status.status == "purged"
    assert status.completed_at is not None
    assert SECRET_SENTINEL not in json.dumps(audit, ensure_ascii=False)

    second = data_purge.process_pending_once()
    assert all(row["request_id"] != "del_pg_test" for row in second["processed"])
