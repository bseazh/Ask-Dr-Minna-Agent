"""Domain 1 standalone tests: Auth merge + Consent 403 gate + Withdraw cascade delete.

The first three cases run on the in-memory store; the ``pg_*`` cases flip
``MINNA_STORE_BACKEND=postgres`` and exercise the same contracts against the real
``minna_dev`` database (skipped automatically when PostgreSQL is unreachable).
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from minna.db.session import get_engine, get_session_factory, is_pg_enabled
from minna.shared.contracts import CURRENT_CONSENT_VERSION
from minna.shared.identity import lookup_user
from minna.shared.security import decode_access_token, looks_like_jwt
from tests.conftest import login_and_consent

# Sentinel that must never survive a withdraw into any purged table or audit row.
SECRET_SENTINEL = "撤回密语-明天早饭吃包子"


def test_unconsented_parent_blocked_with_403(client):
    _, headers = login_and_consent(client, accept_consent=False)
    res = client.get("/api/v1/catalog/home", headers=headers)
    assert res.status_code == 403
    assert res.json()["detail"]["code"] == "CONSENT_REQUIRED"


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("get", "/api/v1/catalog/home", None),  # domain: catalog
        ("get", "/api/v1/plans", None),  # domain: plans_reports
        ("post", "/api/v1/sessions/admit", {"mode": "text"}),  # domain: sessions_ledger
        ("get", "/api/v1/billing/me", None),  # domain: safety_admin
        ("post", "/api/v1/chat/text", {"message": "你好"}),  # brain chat proxy
    ],
)
def test_unconsented_parent_blocked_on_every_business_domain(client, method, path, payload):
    """红线3 sampling: >= 4 business domains, every one 403 CONSENT_REQUIRED."""
    _, headers = login_and_consent(client, accept_consent=False)
    kwargs = {"json": payload} if payload is not None else {}
    res = getattr(client, method)(path, headers=headers, **kwargs)
    assert res.status_code == 403
    assert res.json()["detail"]["code"] == "CONSENT_REQUIRED"


def test_wechat_merges_into_phone_primary_account(client):
    phone_uid, _ = login_and_consent(client, phone="+8613900001111")
    wx = client.post("/api/v1/auth/wechat/callback", json={"openid": "wx_anon_001"})
    assert wx.status_code == 200
    assert wx.json()["needs_phone_bind"] is True
    wx_headers = {"Authorization": f"Bearer {wx.json()['access_token']}"}
    merged = client.post(
        "/api/v1/auth/merge-phone",
        json={"phone_e164": "+8613900001111", "otp_code": "654321"},
        headers=wx_headers,
    )
    assert merged.status_code == 200
    assert merged.json()["canonical_user_id"] == phone_uid
    assert merged.json()["balance_seconds"] == 1200


def test_withdraw_consent_deletes_plans_and_revokes_token(client):
    _, headers = login_and_consent(client, phone="+8613900002222")
    client.post(
        "/api/v1/plans",
        json={"session_id": "ses_1", "title": "猜动物叫声", "detail": "早起玩5分钟", "opt_in_confirmed": True},
        headers=headers,
    )
    w = client.post("/api/v1/consent/withdraw", headers=headers)
    assert w.status_code == 200
    assert w.json()["withdrawn"] is True
    # Revoked token can no longer access API.
    after = client.get("/api/v1/plans", headers=headers)
    assert after.status_code == 401


def test_withdraw_leaves_pending_request_for_purge_worker(client):
    """Memory parity: withdraw creates a ``pending`` request, not a terminal one.

    The async data-purge worker owns the remaining buckets (sessions / reports /
    proof rows + files); only it may flip the request forward."""
    from minna.shared.store import default_store

    _, headers = login_and_consent(client, phone="+8613900007777")
    w = client.post("/api/v1/consent/withdraw", headers=headers)
    assert w.status_code == 200
    request = default_store.deletion_requests[-1]
    assert request["status"] == "pending"
    assert request["trigger"] == "withdraw_consent"
    assert request.get("completed_at") is None


# ---------------------------------------------------------------------------
# Wave 1 additions: JWT issuing + dual-mode OTP endpoints (memory backend).
# ---------------------------------------------------------------------------


def test_sms_login_issues_signed_jwt(client):
    res = client.post(
        "/api/v1/auth/sms/verify",
        json={"phone_e164": "+8613900003333", "otp_code": "123456"},
    )
    assert res.status_code == 200
    body = res.json()
    token = body["access_token"]
    assert looks_like_jwt(token)
    claims = decode_access_token(token)
    assert claims is not None
    assert claims["sub"] == body["user_id"]
    assert claims["phone"] == "+8613900003333"
    assert body["needs_consent"] is True
    assert body["balance_seconds"] == 1200


def test_sms_login_rejects_wrong_dev_otp(client):
    res = client.post(
        "/api/v1/auth/sms/verify",
        json={"phone_e164": "+8613900004444", "otp_code": "999999"},
    )
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "INVALID_OTP"


def test_sms_send_dev_reports_without_echoing_code(client):
    res = client.post("/api/v1/auth/sms/send", json={"phone_e164": "+8613900005555"})
    assert res.status_code == 200
    body = res.json()
    assert body["sent"] is True
    assert body["backend"] == "dev"
    # The real OTP must never be echoed back by the send endpoint.
    assert "123456" not in res.text
    assert "000000" not in res.text


def test_sms_backend_tencent_without_env_is_unavailable(client, monkeypatch):
    monkeypatch.setenv("SMS_BACKEND", "tencent")
    sent = client.post("/api/v1/auth/sms/send", json={"phone_e164": "+8613900006666"})
    assert sent.status_code == 503
    assert sent.json()["detail"]["code"] == "SMS_BACKEND_UNAVAILABLE"
    verified = client.post(
        "/api/v1/auth/sms/verify",
        json={"phone_e164": "+8613900006666", "otp_code": "123456"},
    )
    assert verified.status_code == 503
    assert verified.json()["detail"]["code"] == "SMS_BACKEND_UNAVAILABLE"


def test_wechat_callback_exchanges_code_via_mock_adapter(client):
    res = client.post("/api/v1/auth/wechat/callback", json={"code": "wx_code_abc"})
    assert res.status_code == 200
    body = res.json()
    assert body["openid"].startswith("wx_mock_")
    assert body["needs_phone_bind"] is True


# ---------------------------------------------------------------------------
# Wave 1 additions: PostgreSQL backend (Spec 02 Step 2/3).
# ---------------------------------------------------------------------------

# (table, owner column) pairs enabling a full teardown of self-created rows.
_PG_TABLES_BY_USER: tuple[tuple[str, str], ...] = (
    ("minute_ledger", "user_id"),
    ("chat_messages", "user_id"),
    ("chat_sessions", "user_id"),
    ("action_plans", "user_id"),
    ("session_reports", "user_id"),
    ("payment_proofs", "user_id"),
    ("consent_records", "user_id"),
    ("deletion_requests", "user_id"),
    ("user_identities", "user_id"),
    ("users", "id"),
)


def _pg_phone() -> str:
    """Unique phone per test so reruns never collide with the UNIQUE key."""
    return f"+86137{uuid.uuid4().hex[:8]}"


@pytest.fixture()
def pg_backend(monkeypatch):
    """Route the app to PostgreSQL for the duration of one test."""
    monkeypatch.setenv("MINNA_STORE_BACKEND", "postgres")
    try:
        with get_session_factory()() as session:
            session.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - local PG not running
        pytest.skip(f"postgres unavailable: {exc}")
    assert is_pg_enabled() is True
    yield


@pytest.fixture()
def pg_users(pg_backend):
    """Track user ids created by the test and purge every related PG row."""
    created: list[str] = []
    yield created
    if not created:
        return
    ids = list(dict.fromkeys(created))
    with get_engine().begin() as conn:
        # minute_ledger is append-only by trigger; lift the guard only inside
        # this transaction so test rows can be removed, then restore it.
        conn.exec_driver_sql(
            "ALTER TABLE minute_ledger DISABLE TRIGGER trg_minute_ledger_append_only"
        )
        try:
            for table, column in _PG_TABLES_BY_USER:
                conn.execute(
                    text(f"DELETE FROM {table} WHERE {column} = ANY(:ids)"),
                    {"ids": ids},
                )
            # audit_logs has no user_id: it references the user via target/actor.
            conn.execute(
                text("DELETE FROM audit_logs WHERE target_id = ANY(:ids) OR actor_id = ANY(:ids)"),
                {"ids": ids},
            )
        finally:
            conn.exec_driver_sql(
                "ALTER TABLE minute_ledger ENABLE TRIGGER trg_minute_ledger_append_only"
            )


def test_pg_register_and_consent_persist_for_new_process(client, pg_users):
    phone = _pg_phone()
    res = client.post("/api/v1/auth/sms/verify", json={"phone_e164": phone, "otp_code": "123456"})
    assert res.status_code == 200
    body = res.json()
    uid = body["user_id"]
    pg_users.append(uid)
    # Access token is a signed JWT bound to the phone-primary account.
    assert looks_like_jwt(body["access_token"])
    assert decode_access_token(body["access_token"])["sub"] == uid
    assert body["needs_consent"] is True
    assert body["balance_seconds"] == 1200

    headers = {"Authorization": f"Bearer {body['access_token']}"}
    # Unconsented parents stay gated (T-02-01).
    assert client.get("/api/v1/catalog/home", headers=headers).status_code == 403
    # Stale policy versions are rejected with 400.
    stale = client.post(
        "/api/v1/consent/accept", json={"policy_version": "1999.01-v1"}, headers=headers
    )
    assert stale.status_code == 400
    assert stale.json()["detail"]["code"] == "STALE_POLICY_VERSION"
    assert client.post("/api/v1/consent/accept", json={}, headers=headers).status_code == 200

    # "Restart" semantics: a brand-new lookup (fresh session/process) must see
    # the persisted consent version and the initial 1200s ledger grant.
    row = lookup_user(uid)
    assert row["consent_version"] == CURRENT_CONSENT_VERSION
    assert row["status"] == "active"
    with get_session_factory()() as session:
        ledger = session.execute(
            text(
                "SELECT delta_seconds, balance_after_seconds FROM minute_ledger "
                "WHERE user_id = :uid AND idempotency_key = :key"
            ),
            {"uid": uid, "key": f"grant:{uid}:initial"},
        ).first()
    assert ledger is not None
    assert tuple(ledger) == (1200, 1200)

    # Same phone always resolves to the same account (phone is the primary key).
    again = client.post(
        "/api/v1/auth/sms/verify", json={"phone_e164": phone, "otp_code": "000000"}
    ).json()
    assert again["user_id"] == uid
    assert again["needs_consent"] is False
    assert again["balance_seconds"] == 1200


def test_pg_wechat_merges_into_phone_primary_account(client, pg_users):
    phone = _pg_phone()
    phone_body = client.post(
        "/api/v1/auth/sms/verify", json={"phone_e164": phone, "otp_code": "123456"}
    ).json()
    phone_uid = phone_body["user_id"]
    pg_users.append(phone_uid)
    assert phone_body["balance_seconds"] == 1200

    wx = client.post(
        "/api/v1/auth/wechat/callback", json={"openid": f"wx_pg_{uuid.uuid4().hex[:8]}"}
    ).json()
    wx_uid = wx["user_id"]
    pg_users.append(wx_uid)
    assert wx["needs_phone_bind"] is True

    merged = client.post(
        "/api/v1/auth/merge-phone",
        json={"phone_e164": phone, "otp_code": "123456"},
        headers={"Authorization": f"Bearer {wx['access_token']}"},
    )
    assert merged.status_code == 200
    assert merged.json()["canonical_user_id"] == phone_uid
    # Balance and plans survive the merge (redline #1).
    assert merged.json()["balance_seconds"] == 1200
    assert lookup_user(wx_uid)["status"] == "merged"
    with get_session_factory()() as session:
        identities = session.execute(
            text("SELECT provider FROM user_identities WHERE user_id = :uid"),
            {"uid": phone_uid},
        ).scalars().all()
    assert sorted(identities) == ["phone", "wechat"]


def test_pg_withdraw_purges_rows_and_revokes_jwt(client, pg_users):
    phone = _pg_phone()
    body = client.post(
        "/api/v1/auth/sms/verify", json={"phone_e164": phone, "otp_code": "123456"}
    ).json()
    uid = body["user_id"]
    token = body["access_token"]
    pg_users.append(uid)
    headers = {"Authorization": f"Bearer {token}"}
    assert client.post("/api/v1/consent/accept", json={}, headers=headers).status_code == 200

    # Seed conversation + plan rows directly in PostgreSQL (business routers of
    # other domains still run on the memory store in this stage).
    with get_session_factory()() as session:
        session.execute(
            text(
                "INSERT INTO chat_sessions (id, school_id, user_id, mode) "
                "VALUES (:sid, 'sz_pilot', :uid, 'text')"
            ),
            {"sid": f"chs_pg_{uid[-8:]}", "uid": uid},
        )
        session.execute(
            text(
                "INSERT INTO chat_messages (id, school_id, session_id, user_id, role, content) "
                "VALUES (:mid, 'sz_pilot', :sid, :uid, 'parent', '孩子早上不肯起床怎么办')"
            ),
            {"mid": f"msg_pg_{uid[-8:]}", "sid": f"chs_pg_{uid[-8:]}", "uid": uid},
        )
        session.execute(
            text(
                "INSERT INTO action_plans (id, school_id, user_id, session_id, title, detail, opt_in_confirmed) "
                "VALUES (:pid, 'sz_pilot', :uid, :sid, '晨起过渡', '先共情再给选择', true)"
            ),
            {"pid": f"pln_pg_{uid[-8:]}", "uid": uid, "sid": f"chs_pg_{uid[-8:]}"},
        )
        session.commit()

    w = client.post("/api/v1/consent/withdraw", headers=headers)
    assert w.status_code == 200
    assert w.json()["withdrawn"] is True

    # Cascade delete cleared chat_messages / action_plans for this user only;
    # the deletion request waits for the purge worker as ``pending``.
    with get_session_factory()() as session:
        remaining = session.execute(
            text(
                "SELECT "
                "(SELECT count(*) FROM chat_messages WHERE user_id = :uid) AS msgs, "
                "(SELECT count(*) FROM action_plans WHERE user_id = :uid) AS plans, "
                "(SELECT count(*) FROM deletion_requests WHERE user_id = :uid AND status = 'pending') AS dels, "
                "(SELECT count(*) FROM consent_records WHERE user_id = :uid AND action = 'withdrawn') AS withdrawn"
            ),
            {"uid": uid},
        ).first()
    assert tuple(remaining) == (0, 0, 1, 1)
    # Token watermark moved past every outstanding JWT (Spec 02 redline #3).
    assert lookup_user(uid)["token_invalid_before"] is not None
    # The original JWT is now dead (T-02-03).
    after = client.get("/api/v1/plans", headers=headers)
    assert after.status_code == 401


def test_pg_withdraw_full_cascade_via_purge_worker(client, pg_users):
    """Wave 4 gate (Spec 08 §二): the whole withdraw chain on real PostgreSQL.

    POST /consent/withdraw must (a) wipe chat_messages/action_plans inline,
    (b) revoke the JWT so business endpoints return 401, and (c) leave a
    ``pending`` deletion request; the data-purge worker then deletes
    chat_sessions / session_reports / payment_proofs, physically removes the
    stored proof file, flips the request to ``purged`` and writes a
    counts-only audit row. A second tick is a no-op (idempotent).
    """
    from minna.db.adapters import get_storage
    from minna.worker import data_purge

    phone = _pg_phone()
    body = client.post(
        "/api/v1/auth/sms/verify", json={"phone_e164": phone, "otp_code": "123456"}
    ).json()
    uid = body["user_id"]
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    pg_users.append(uid)
    assert client.post("/api/v1/consent/accept", json={}, headers=headers).status_code == 200

    # Conversation, report and plan artefacts owned by the user.
    with get_session_factory()() as session:
        session.execute(
            text(
                "INSERT INTO chat_sessions (id, school_id, user_id, mode) "
                "VALUES (:sid, 'sz_pilot', :uid, 'text')"
            ),
            {"sid": f"chs_{uid[-8:]}", "uid": uid},
        )
        session.execute(
            text(
                "INSERT INTO chat_messages (id, school_id, session_id, user_id, role, content) "
                "VALUES (:mid, 'sz_pilot', :sid, :uid, 'parent', :content)"
            ),
            {"mid": f"msg_{uid[-8:]}", "sid": f"chs_{uid[-8:]}", "uid": uid, "content": SECRET_SENTINEL},
        )
        session.execute(
            text(
                "INSERT INTO session_reports (id, school_id, user_id, session_id, report_status, content) "
                "VALUES (:rid, 'sz_pilot', :uid, :sid, 'ready', :content)"
            ),
            {"rid": f"rep_{uid[-8:]}", "sid": f"chs_{uid[-8:]}", "uid": uid, "content": SECRET_SENTINEL},
        )
        session.execute(
            text(
                "INSERT INTO action_plans (id, school_id, user_id, session_id, title, detail, opt_in_confirmed) "
                "VALUES (:pid, 'sz_pilot', :uid, :sid, '晨起过渡', '先共情再给选择', true)"
            ),
            {"pid": f"pln_{uid[-8:]}", "uid": uid, "sid": f"chs_{uid[-8:]}"},
        )
        session.commit()

    # A real proof file through the storage adapter, exactly like the multipart
    # upload endpoint writes it, plus its payment_proofs metadata row.
    storage = get_storage()
    storage_key, _checksum = storage.save("proof.png", b"\x89PNG-withdraw-proof", prefix="payment_proofs")
    proof_path = Path(storage.root) / storage_key
    assert proof_path.exists()
    with get_session_factory()() as session:
        session.execute(
            text(
                "INSERT INTO payment_proofs (id, school_id, user_id, proof_type, storage_key, "
                "declared_seconds, status) VALUES (:pay, 'sz_pilot', :uid, 'screenshot', :key, 300, 'pending')"
            ),
            {"pay": f"pay_{uid[-8:]}", "uid": uid, "key": storage_key},
        )
        session.commit()

    # --- withdraw: immediate effects ----------------------------------------
    w = client.post("/api/v1/consent/withdraw", headers=headers)
    assert w.status_code == 200
    assert w.json()["withdrawn"] is True
    del_id = w.json()["deletion_request_id"]

    with get_session_factory()() as session:
        phase1 = session.execute(
            text(
                "SELECT "
                "(SELECT count(*) FROM chat_messages WHERE user_id = :uid), "
                "(SELECT count(*) FROM action_plans WHERE user_id = :uid), "
                "(SELECT count(*) FROM chat_sessions WHERE user_id = :uid), "
                "(SELECT count(*) FROM session_reports WHERE user_id = :uid), "
                "(SELECT count(*) FROM payment_proofs WHERE user_id = :uid), "
                "(SELECT status FROM deletion_requests WHERE id = :del)"
            ),
            {"uid": uid, "del": del_id},
        ).one()
    # Inline: messages/plans gone at once; the rest waits for the purge worker.
    assert tuple(phase1) == (0, 0, 1, 1, 1, "pending")

    # The revoked JWT is locked out of every business domain (Spec 02 redline #3).
    for path in ("/api/v1/plans", "/api/v1/catalog/home", "/api/v1/billing/me"):
        assert client.get(path, headers=headers).status_code == 401

    # --- purge worker: full cascade + file removal ---------------------------
    summary = data_purge.process_pending_once()
    assert summary["backend"] == "postgres"
    mine = [row for row in summary["processed"] if row["request_id"] == del_id]
    assert mine, "the withdraw-created request must be drained by this tick"
    purged = mine[0]["purged_rows"]
    assert purged["chat_messages"] == 0  # already gone from the inline wipe
    assert purged["chat_sessions"] == 1
    assert purged["action_plans"] == 0  # already gone from the inline wipe
    assert purged["session_reports"] == 1
    assert purged["payment_proofs"] == 1
    assert mine[0]["proof_files_removed"] == 1

    with get_session_factory()() as session:
        phase2 = session.execute(
            text(
                "SELECT "
                "(SELECT count(*) FROM chat_messages WHERE user_id = :uid), "
                "(SELECT count(*) FROM chat_sessions WHERE user_id = :uid), "
                "(SELECT count(*) FROM action_plans WHERE user_id = :uid), "
                "(SELECT count(*) FROM session_reports WHERE user_id = :uid), "
                "(SELECT count(*) FROM payment_proofs WHERE user_id = :uid)"
            ),
            {"uid": uid},
        ).one()
        request_row = session.execute(
            text("SELECT status, completed_at FROM deletion_requests WHERE id = :del"),
            {"del": del_id},
        ).one()
        audit = session.execute(
            text(
                "SELECT detail FROM audit_logs WHERE action = 'data_purge_completed' "
                "AND target_id = :uid ORDER BY created_at DESC LIMIT 1"
            ),
            {"uid": uid},
        ).scalar_one()
    # All five cascade targets are physically empty for this user.
    assert tuple(phase2) == (0, 0, 0, 0, 0)
    assert request_row.status == "purged"
    assert request_row.completed_at is not None
    # The audit row carries counts only — never the conversation text.
    assert SECRET_SENTINEL not in json.dumps(audit, ensure_ascii=False)
    # The uploaded proof file is physically gone from the storage root.
    assert not proof_path.exists()

    # Idempotent: a second tick has nothing left to do for this request.
    again = data_purge.process_pending_once()
    assert all(row["request_id"] != del_id for row in again["processed"])
