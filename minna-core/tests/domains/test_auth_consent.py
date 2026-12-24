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

from minna.db.session import get_engine, get_session_factory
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


def test_wp7_wording_matches_actual_retrieval(client):
    """WP7 (A12): the policy text must describe the real retrieval behaviour —
    the avatar answers MAINLY from Dr Minna's library and falls back to general
    parenting knowledge with a reminder to consult a professional — in both
    languages, and never again claim it answers "only" from the library."""
    res = client.get("/api/v1/consent/latest")
    assert res.status_code == 200
    payload = res.json()

    # The rewording ships with a version bump (2026.11-v2 -> 2026.12-v1).
    assert payload["policy_version"] == "2026.12-v1"

    assert "只根据" not in payload["summary_zh"]
    assert all("只根据" not in item for item in payload["body_zh"])
    assert "主要根据" in payload["body_zh"][1]
    assert "一般育儿常识" in payload["body_zh"][1]
    assert "咨询专业人士" in payload["body_zh"][1]
    assert "主要根据" in payload["summary_zh"]

    assert "only from" not in payload["summary_en"]
    assert all("only from" not in item for item in payload["body_en"])
    assert "mainly from" in payload["body_en"][1]
    assert "general parenting knowledge" in payload["body_en"][1]

    # The rewording keeps the card opener prefixes, so grouping still works
    # (otherwise the frontend would silently fall back to the flat list).
    assert [g["key"] for g in payload["groups"]] == ["avatar", "data", "names"]


def test_wp7_version_bump_forces_reconsent(client):
    """WP7 (A12): bumping the policy version locks an existing parent out with
    403 CONSENT_REQUIRED (naming the required version) until they accept the
    new text once — then access is restored without re-registering."""
    uid, headers = login_and_consent(
        client, phone="+8617770077001", accept_consent=False
    )
    # Simulate a parent who accepted the previous policy version.
    from sqlalchemy import select

    from minna.db.models import User

    with get_session_factory()() as db:
        row = db.scalar(select(User).where(User.id == uid))
        row.consent_version = "2026.11-v2"
        db.commit()

    res = client.get("/api/v1/catalog/home", headers=headers)
    assert res.status_code == 403
    detail = res.json()["detail"]
    assert detail["code"] == "CONSENT_REQUIRED"
    assert detail["required_version"] == "2026.12-v1"

    # Accepting the new text (default = current version) restores access.
    accepted = client.post("/api/v1/consent/accept", json={}, headers=headers)
    assert accepted.status_code == 200
    assert accepted.json()["policy_version"] == "2026.12-v1"
    assert client.get("/api/v1/catalog/home", headers=headers).status_code == 200


def test_consent_latest_groups_into_three_cards(client):
    """WP4.1 (G-23): the flat policy body is also returned as three explainer
    cards for the consent page; the flat fields stay for backwards compat."""
    res = client.get("/api/v1/consent/latest")
    assert res.status_code == 200
    payload = res.json()

    # Flat fields survive untouched — older clients keep working.
    assert payload["body_zh"], "flat zh list must stay"
    assert len(payload["body_zh"]) == len(payload["body_en"])

    groups = payload["groups"]
    assert [g["key"] for g in groups] == ["avatar", "data", "names"]
    assert [g["title_zh"] for g in groups] == ["关于 AI 分身", "关于你的资料", "关于称呼"]

    # Bilingual parity: every card has the same number of zh/en items, and the
    # flat lists are exactly the concatenation of the card items.
    for g in groups:
        assert len(g["items_zh"]) == len(g["items_en"])
        assert g["items_zh"] and g["items_en"]
        assert not any(item.startswith("关于") for item in g["items_zh"]), (
            "opener prefix must be stripped from card items"
        )
    # No line lost or reordered: re-attaching each card's opener to its first
    # item reproduces the flat zh list exactly (prefix-stripped round trip).
    rebuilt = []
    for g in groups:
        items = list(g["items_zh"])
        items[0] = f"{g['title_zh']}：{items[0]}"
        rebuilt.extend(items)
    assert rebuilt == payload["body_zh"]


def test_consent_accept_nickname_roundtrip(client):
    """B3 (UI 对齐 2026-12-24): the optional 「你希望 AI 分身怎么称呼你？」answer
    rides /consent/accept, is trimmed, persists on the users row, and comes
    back from /consent/latest together with the already-accepted flag — while
    anonymous callers keep getting the plain public copy."""
    uid, headers = login_and_consent(client, phone="+8617700111222", accept_consent=False)

    anon = client.get("/api/v1/consent/latest").json()
    assert anon["accepted"] is False
    assert anon["nickname"] is None

    before = client.get("/api/v1/consent/latest", headers=headers).json()
    assert before["accepted"] is False

    res = client.post(
        "/api/v1/consent/accept", json={"nickname": "  小豆丁  "}, headers=headers
    )
    assert res.status_code == 200

    after = client.get("/api/v1/consent/latest", headers=headers).json()
    assert after["accepted"] is True
    assert after["nickname"] == "小豆丁"
    assert lookup_user(uid)["nickname"] == "小豆丁"

    # Withdraw deletes everything — the nickname is personal data and goes too.
    assert client.post("/api/v1/consent/withdraw", json={}, headers=headers).status_code == 200
    assert lookup_user(uid)["nickname"] is None


def test_consent_accept_nickname_optional_and_limit(client):
    """B3: absent / blank nickname stores NULL; >12 chars is a clean 400
    NICKNAME_TOO_LONG that half-writes nothing, and a legal retry succeeds."""
    uid, headers = login_and_consent(client, phone="+8617700111333", accept_consent=False)
    assert client.post("/api/v1/consent/accept", json={}, headers=headers).status_code == 200
    assert lookup_user(uid)["nickname"] is None
    assert client.get("/api/v1/consent/latest", headers=headers).json()["accepted"] is True

    uid2, headers2 = login_and_consent(client, phone="+8617700111444", accept_consent=False)
    bad = client.post(
        "/api/v1/consent/accept", json={"nickname": "一" * 13}, headers=headers2
    )
    assert bad.status_code == 400
    assert bad.json()["detail"]["code"] == "NICKNAME_TOO_LONG"
    # Blank-after-trim behaves like "not given" (stored NULL), never "".
    blank = client.post("/api/v1/consent/accept", json={"nickname": "   "}, headers=headers2)
    assert blank.status_code == 200
    assert lookup_user(uid2)["nickname"] is None
    ok = client.post("/api/v1/consent/accept", json={"nickname": "豆豆"}, headers=headers2)
    assert ok.status_code == 200
    assert lookup_user(uid2)["nickname"] == "豆豆"


def test_consent_latest_falls_back_when_openers_break(client, monkeypatch):
    """If a rewording drops the group opener prefix, groups come back empty
    (frontend falls back to the flat list) instead of misplacing lines."""
    from minna.domains import auth_consent

    monkeypatch.setattr(
        auth_consent.router,
        "_CONSENT_GROUP_MARKERS",
        [("avatar", "不存在的标题", "Nonexistent heading")],
    )
    groups = auth_consent.router._split_consent_groups(
        ["关于 AI 分身：第一条", "第二条"], ["About the avatar: first", "second"]
    )
    assert groups == []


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


def test_wechat_bypass_endpoints_are_gone(client):
    """G-1 下线（WP2 第 3 步）：微信回调 + 合并手机号两条登录旁路返回 404。

    ① 微信后端默认是假的，随便填 openid 就能建号拿令牌；② 配合①可接管任意
    账号（含管理员）。两个接口整个删除，不留开关。
    """
    phone_uid, _ = login_and_consent(client, phone="+8613900001111")
    wx = client.post("/api/v1/auth/wechat/callback", json={"openid": "wx_anon_001"})
    assert wx.status_code == 404, f"微信回调必须 404，实际 {wx.status_code}"
    merged = client.post(
        "/api/v1/auth/merge-phone",
        json={"phone_e164": "+8613900001111", "otp_code": "123456"},
        headers={"Authorization": "Bearer whatever"},
    )
    assert merged.status_code == 404, f"合并手机号必须 404，实际 {merged.status_code}"
    assert phone_uid  # 家长主账号不受影响，仍可正常登录使用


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
    """Withdraw creates a ``pending`` request, not a terminal one.

    The async data-purge worker owns the remaining buckets (sessions / reports /
    proof rows + files); only it may flip the request forward."""
    from db_helpers import db_rows

    _, headers = login_and_consent(client, phone="+8613900007777")
    w = client.post("/api/v1/consent/withdraw", headers=headers)
    assert w.status_code == 200
    request = db_rows("deletion_requests", order_by="requested_at, id")[-1]
    assert request["status"] == "pending"
    assert request["trigger"] == "withdraw_consent"
    assert request["completed_at"] is None


# ---------------------------------------------------------------------------
# Spec 16 M-A1: GET /auth/me（家长端全局顶栏账号中心）
# ---------------------------------------------------------------------------

def test_auth_me_returns_masked_profile_for_phone_parent(client):
    from minna.shared.contracts import CURRENT_CONSENT_VERSION

    user_id, headers = login_and_consent(client, phone="+8613800154321")
    res = client.get("/api/v1/auth/me", headers=headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["user_id"] == user_id
    assert body["display_account"] == "+86****4321"  # 无 username 别名时回退掩码号码
    assert body["phone_masked"] == "+86****4321"
    assert body["role"] == "parent"
    assert body["school_id"] == "sz_pilot"
    assert body["balance_seconds"] == 1200  # idempotent welcome grant
    assert body["consent_version"] == CURRENT_CONSENT_VERSION
    # 完整 E.164 永不离开 API：响应任何位置都不得出现未掩码号码。
    assert "+8613800154321" not in res.text


def test_auth_me_pilot_account_resolves_username_alias(client):
    from minna.domains.admin_users import service
    from minna.shared.store import default_store

    # WP2 step 7: login no longer seeds lazily — the pilot accounts are seeded
    # explicitly here, exactly like production boot (lifespan) does.
    service.ensure_default_accounts(default_store)
    login = client.post(
        "/api/v1/auth/password/login", json={"account": "parent", "password": "Minna2026!"}
    )
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    body = client.get("/api/v1/auth/me", headers=headers).json()
    assert body["display_account"] == "parent"
    assert body["role"] == "parent"
    assert body["balance_seconds"] >= 0
    assert body["consent_version"] is not None


def test_parent_center_flow_me_then_password_set_then_withdraw(client):
    """顶栏账号中心全链路：/auth/me -> 改密（新密码可重登）-> 撤回同意吊销 token。"""
    phone = "+8613800166666"
    _, headers = login_and_consent(client, phone=phone)

    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["phone_masked"] == "+86****6666"

    # 改密：家长端直接调用，返回 200 且新密码立即生效。
    changed = client.post(
        "/api/v1/auth/password/set", json={"new_password": "NewPass2026!"}, headers=headers
    )
    assert changed.status_code == 200, changed.text
    relogin = client.post(
        "/api/v1/auth/password/login", json={"account": phone, "password": "NewPass2026!"}
    )
    assert relogin.status_code == 200
    me2 = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {relogin.json()['access_token']}"})
    assert me2.status_code == 200

    # 撤回同意：可平滑调用，随后旧 token 全部吊销（401）。
    withdrawn = client.post("/api/v1/consent/withdraw", headers=headers)
    assert withdrawn.status_code == 200
    assert withdrawn.json()["withdrawn"] is True
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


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
    """G-1 下线：code 换 openid 的入口一并 404，mock adapter 不再暴露接口。"""
    res = client.post("/api/v1/auth/wechat/callback", json={"code": "wx_code_abc"})
    assert res.status_code == 404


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


def test_pg_wechat_bypass_endpoints_are_gone(client, pg_users):
    """G-1 下线的 PG 变体：两条旁路接口 404，家长验证码登录不受影响。"""
    phone = _pg_phone()
    phone_body = client.post(
        "/api/v1/auth/sms/verify", json={"phone_e164": phone, "otp_code": "123456"}
    ).json()
    phone_uid = phone_body["user_id"]
    pg_users.append(phone_uid)
    assert phone_body["balance_seconds"] == 1200

    wx = client.post(
        "/api/v1/auth/wechat/callback", json={"openid": f"wx_pg_{uuid.uuid4().hex[:8]}"}
    )
    assert wx.status_code == 404
    merged = client.post(
        "/api/v1/auth/merge-phone",
        json={"phone_e164": phone, "otp_code": "123456"},
        headers={"Authorization": "Bearer whatever"},
    )
    assert merged.status_code == 404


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


# ---------------------------------------------------------------------------
# Wave 8-B (Spec 14 T1.1/T1.2): default pilot accounts + phone registration.
# ---------------------------------------------------------------------------

DEFAULT_PILOT_ACCOUNTS = (
    ("parent", "+8613800138000", "Minna2026!", "parent", 1200),
    ("vip", "+8613900139000", "Minna2026!", "parent", 960),
    ("admin", "+8613800000000", "MinnaAdmin2026!", "ops", 0),
    ("reviewer", "+8613800000001", "MinnaReview2026!", "reviewer", 0),
)


def test_normalize_phone_or_account_matrix():
    from minna.domains.auth_consent.service import normalize_phone_or_account as n

    assert n("13800138000") == "+8613800138000"
    assert n("138 0013-8000") == "+8613800138000"
    assert n("(+86)13800138000".replace(")", "")) == "+8613800138000"
    assert n("+8613800138000") == "+8613800138000"
    assert n("91234567", "+852") == "+85291234567"
    assert n("9123 4567", "+853") == "+85391234567"
    assert n("+85291234567") == "+85291234567"
    assert n("parent") == "parent"
    assert n("vip") == "vip"
    assert n("") == ""
    assert n("12345") == "12345"  # not a phone; treated as a username lookup


def test_default_accounts_seed_once_and_login_by_every_shape(client):
    from db_helpers import admin_user_rows
    from minna.domains.admin_users import service
    from minna.shared.store import default_store

    service.ensure_default_accounts(default_store)
    for username, phone, password, role, balance in DEFAULT_PILOT_ACCOUNTS:
        by_name = client.post(
            "/api/v1/auth/password/login", json={"account": username, "password": password}
        )
        by_phone = client.post(
            "/api/v1/auth/password/login", json={"account": phone, "password": password}
        )
        bare = client.post(
            "/api/v1/auth/password/login",
            json={"account": phone.removeprefix("+86"), "password": password},
        )
        assert by_name.status_code == 200, (username, by_name.text)
        assert by_phone.status_code == 200, (phone, by_phone.text)
        assert bare.status_code == 200, (phone, bare.text)
        assert by_name.json()["role"] == role
        assert by_name.json()["user_id"] == by_phone.json()["user_id"] == bare.json()["user_id"]
        assert by_name.json()["balance_seconds"] == balance
        assert by_name.json()["needs_consent"] is False  # consent pre-accepted

    # Passwords live only as PBKDF2 hashes; no plaintext anywhere in the store.
    blob = repr([{k: v for k, v in row.items() if k != "_password_hash"} for row in admin_user_rows()])
    for _, _, password, _, _ in DEFAULT_PILOT_ACCOUNTS:
        assert password not in blob
    admin_row = next(r for r in admin_user_rows() if r["username"] == "admin")
    assert admin_row["_password_hash"].startswith("pbkdf2_sha256$")


def test_default_accounts_idempotent_and_password_change_survives(client):
    from minna.domains.admin_users import service
    from minna.shared.store import default_store

    service.ensure_default_accounts(default_store)
    count_first = len(default_store.users)
    service.ensure_default_accounts(default_store)
    assert len(default_store.users) == count_first  # no duplicates on rerun

    # Rotating the admin password must survive another seeding round.
    login = client.post(
        "/api/v1/auth/password/login", json={"account": "admin", "password": "MinnaAdmin2026!"}
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert (
        client.post(
            "/api/v1/auth/password/set", json={"new_password": "RotatedPass99"}, headers=headers
        ).status_code
        == 200
    )
    service.ensure_default_accounts(default_store)
    rotated = client.post(
        "/api/v1/auth/password/login", json={"account": "admin", "password": "RotatedPass99"}
    )
    stale = client.post(
        "/api/v1/auth/password/login", json={"account": "admin", "password": "MinnaAdmin2026!"}
    )
    assert rotated.status_code == 200
    assert stale.status_code == 401


def test_vip_account_carries_preset_plan_and_reports(client):
    from db_helpers import admin_user_rows
    from minna.domains.admin_users import service
    from minna.domains.plans_reports import service as plans_service
    from minna.shared.store import default_store

    service.ensure_default_accounts(default_store)
    accounts = {row["username"]: row["id"] for row in admin_user_rows()}
    vip_uid = accounts["vip"]
    plans = plans_service.list_plans(vip_uid)
    reports = plans_service.list_reports(vip_uid)
    assert len(plans) == 1
    assert plans[0]["title"] == "早上起床和孩子玩猜动物叫声小游戏"
    assert len(reports) == 2
    assert all(r["report_status"] == "ready" for r in reports)
    assert plans_service.list_plans(accounts["parent"]) == []  # plain parent has no preset plan


def test_sms_endpoints_accept_bare_and_hkmo_numbers(client):
    from minna.domains.admin_users import service
    from minna.shared.store import default_store

    service.ensure_default_accounts(default_store)
    # sms/send survives spaces/dashes and a bare 11-digit number.
    sent = client.post("/api/v1/auth/sms/send", json={"phone_e164": "138 0013-8000"})
    assert sent.status_code == 200
    # sms/verify with a bare 11-digit CN number lands on the preset parent.
    bare = client.post(
        "/api/v1/auth/sms/verify", json={"phone_e164": "13800138000", "otp_code": "123456"}
    )
    assert bare.status_code == 200
    canonical = client.post(
        "/api/v1/auth/sms/verify", json={"phone_e164": "+8613800138000", "otp_code": "123456"}
    )
    assert canonical.status_code == 200
    assert bare.json()["user_id"] == canonical.json()["user_id"]
    assert bare.json()["needs_consent"] is False  # preset parent already consented
    # Hong Kong 8-digit number auto-prefixed with +852.
    hk = client.post(
        "/api/v1/auth/sms/verify", json={"phone_e164": "91234567", "otp_code": "123456"}
    )
    assert hk.status_code == 200


def test_register_success_duplicate_and_upgrade_paths(client):
    """WP2 step 6: registration is invite-driven and creates NEW accounts only.

    成功路径要一个邀请码；重复注册 409；老账号（哪怕只有 OTP 身份）借注册
    补设密码的旧路径已下线——同样是 409。
    """
    from minna.domains.admin_users import invites, service
    from minna.shared.store import default_store

    service.ensure_default_accounts(default_store)
    invite = invites.create_invite(default_store, school_id="sz_pilot", max_uses=5)
    ok = client.post(
        "/api/v1/auth/register",
        json={
            "phone": "13512345678",
            "password": "Parent123",
            "invite_code": invite["code"],
            "display_name": "小明的妈妈",
        },
    )
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["role"] == "parent"
    assert body["school_id"] == "sz_pilot"
    assert body["needs_consent"] is True
    assert body["balance_seconds"] == 1200
    uid = body["user_id"]

    # The fresh account can log in immediately, by username-less bare phone.
    again = client.post(
        "/api/v1/auth/password/login", json={"account": "13512345678", "password": "Parent123"}
    )
    assert again.status_code == 200
    assert again.json()["user_id"] == uid

    # Registering the same number again is a 409, not a second account —
    # and the 409 fires BEFORE the invite redeem (the quota is untouched).
    dup = client.post(
        "/api/v1/auth/register",
        json={"phone": "13512345678", "password": "Other668", "invite_code": invite["code"]},
    )
    assert dup.status_code == 409
    assert dup.json()["detail"]["code"] == "PHONE_ALREADY_REGISTERED"
    row = invites.list_invites("sz_pilot")[0]
    assert row["code"] == invite["code"] and row["used_count"] == 1

    # An OTP-only account can no longer be password-enabled via registration:
    # that legacy upgrade path is gone (registration only creates accounts).
    otp_login = client.post(
        "/api/v1/auth/sms/verify", json={"phone_e164": "13599990000", "otp_code": "123456"}
    ).json()
    upgraded = client.post(
        "/api/v1/auth/register",
        json={"phone": "13599990000", "password": "Parent123", "invite_code": invite["code"]},
    )
    assert upgraded.status_code == 409
    assert upgraded.json()["detail"]["code"] == "PHONE_ALREADY_REGISTERED"


def test_register_rejects_invalid_phone_weak_password_and_bad_invite(client):
    from minna.domains.admin_users import service
    from minna.shared.store import default_store

    service.ensure_default_accounts(default_store)
    cases = (
        ({"phone": "12345", "password": "Parent123", "invite_code": "AAAA2222"},
         400, "INVALID_PHONE_FORMAT"),
        ({"phone": "12345678901", "password": "Parent123", "invite_code": "AAAA2222"},
         400, "INVALID_PHONE_FORMAT"),
        ({"phone": "13512345679", "password": "123", "invite_code": "AAAA2222"},
         400, "PASSWORD_TOO_WEAK"),
        ({"phone": "13512345680", "password": "Parent123", "invite_code": "ZZZZZZZZ"},
         400, "INVALID_INVITE_CODE"),
    )
    for payload, status, code in cases:
        res = client.post("/api/v1/auth/register", json=payload)
        assert res.status_code == status, (payload, res.text)
        assert res.json()["detail"]["code"] == code


def test_pg_default_accounts_register_and_idempotency(client, pg_users):
    from minna.domains.admin_users import invites, service
    from minna.domains.plans_reports import service as plans_service
    from minna.shared.store import default_store

    try:
        first = service.ensure_default_accounts(default_store)
        assert len(first) == 4
        second = service.ensure_default_accounts(default_store)
        assert {a["id"] for a in first} == {a["id"] for a in second}  # same rows, no dupes
        pg_users.extend(a["id"] for a in first)

        for username, phone, password, role, balance in DEFAULT_PILOT_ACCOUNTS:
            res = client.post(
                "/api/v1/auth/password/login", json={"account": username, "password": password}
            )
            assert res.status_code == 200, (username, res.text)
            assert res.json()["role"] == role
            assert res.json()["balance_seconds"] == balance

        vip_uid = next(a["id"] for a in first if a.get("username") == "vip")
        assert plans_service.list_plans(vip_uid)
        assert len(plans_service.list_reports(vip_uid)) == 2

        reg_invite = invites.create_invite(default_store, school_id="sz_pilot", max_uses=1)["code"]
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "phone": "13622223333",
                "password": "PgReg123456",
                "invite_code": reg_invite,
            },
        )
        assert reg.status_code == 200
        pg_users.append(reg.json()["user_id"])
        assert reg.json()["balance_seconds"] == 1200
    finally:
        pass  # pg_users fixture purges every row created above
