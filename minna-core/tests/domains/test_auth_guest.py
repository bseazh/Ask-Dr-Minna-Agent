"""访客入口（specs/auth-consent AC-AU-09）：点链接即以「访客」身份进入。

不需要手机号 / 密码 / 邀请码。访客是一个真实的、独立的家长账号——每次
``POST /api/v1/auth/guest`` 都新建一个，对话 / 记忆 / 额度互不相通，绝不是所有
访客共用一个账号。全部用例走真库（``MINNA_DATABASE_URL`` 指向的测试库）。

每条用例对应「生产代码哪一行改了它就会挂」：

- 开关默认关闭          -> ``service.guest_entry_enabled`` 的真值集合（未设置即关）
- 独立的无手机号家长账号 -> ``service.create_guest_account`` 的建号与 ``guest`` 身份行
- 欢迎额度 1200 秒      -> ``create_guest_account`` 对 ``_grant_initial_minutes_pg`` 的调用
- 同意门                -> 访客 ``consent_version=None`` + 现有 ``require_consented_parent``
- 每日上限              -> ``service.guest_daily_limit`` / ``service.guest_day_window_utc`` / 计数 SQL
- 并发不超发            -> ``create_guest_account`` 计数前的事务级 advisory 锁
- ``/auth/me`` 标记     -> ``service.is_guest_user`` 与 ``MeResponse.guest``
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from db_helpers import db_execute, db_rows, db_scalar
from minna.domains.auth_consent import service
from minna.shared.identity import lookup_user
from minna.shared.security import decode_access_token, looks_like_jwt
from tests.conftest import login_and_consent

GUEST_URL = "/api/v1/auth/guest"
# 每日上限按 UTC+8 自然日统计：这里独立于生产代码再算一遍时区，
# 免得用例拿被测函数自己的结果去验证被测函数。
GUEST_DAY_TZ = timezone(timedelta(hours=8))


@pytest.fixture()
def guest_entry_on(monkeypatch):
    """打开访客开关，并把每日上限恢复成「未设置 = 默认 100」。"""
    monkeypatch.setenv("MINNA_GUEST_ENTRY_ENABLED", "1")
    monkeypatch.delenv("MINNA_GUEST_DAILY_LIMIT", raising=False)


def _enter(client) -> dict:
    """以访客身份进入一次，返回 200 的响应体。"""
    res = client.post(GUEST_URL)
    assert res.status_code == 200, res.text
    return res.json()


def _bearer(body: dict) -> dict:
    return {"Authorization": f"Bearer {body['access_token']}"}


def test_guest_entry_disabled_by_default(client, monkeypatch):
    """开关未设置 = 关闭：404 GUEST_ENTRY_DISABLED，且一行数据都不建。"""
    monkeypatch.delenv("MINNA_GUEST_ENTRY_ENABLED", raising=False)
    tables = ("users", "user_identities", "minute_ledger", "consent_records")
    before = {t: db_scalar(f"SELECT count(*) FROM {t}") for t in tables}

    res = client.post(GUEST_URL)

    assert res.status_code == 404, res.text
    assert res.json()["detail"] == {"code": "GUEST_ENTRY_DISABLED"}
    assert "access_token" not in res.text
    after = {t: db_scalar(f"SELECT count(*) FROM {t}") for t in tables}
    assert after == before, f"开关关闭时不得创建任何数据：{before} -> {after}"


def test_guest_entry_enabled_creates_isolated_guest_parent(client, guest_entry_on):
    """开关打开：每次进入都是一个新的无手机号家长账号，带访客标记与 1200 秒欢迎额度。"""
    body = _enter(client)
    uid = body["user_id"]

    # 前六个字段与登录响应同形。
    assert looks_like_jwt(body["access_token"])
    assert decode_access_token(body["access_token"])["sub"] == uid
    assert body["role"] == "parent"
    assert body["school_id"] == "sz_pilot"
    assert body["needs_consent"] is True  # 访客必须自己走知情同意，不替他同意
    assert body["balance_seconds"] == 1200
    assert body["guest"] is True

    headers = _bearer(body)
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200, me.text
    assert me.json()["user_id"] == uid
    assert me.json()["role"] == "parent"
    assert me.json()["guest"] is True
    assert me.json()["display_account"] == "guest"
    assert me.json()["phone_masked"] is None
    assert me.json()["balance_seconds"] == 1200

    # 库里：phone_e164 为 NULL、家长、活跃、未同意，身份表只有一条 provider='guest'。
    row = db_rows("users", where="id = :uid", params={"uid": uid})[0]
    assert row["phone_e164"] is None
    assert row["role"] == "parent"
    assert row["status"] == "active"
    assert row["school_id"] == "sz_pilot"
    assert row["consent_version"] is None
    identities = db_rows("user_identities", where="user_id = :uid", params={"uid": uid})
    assert [(i["provider"], i["provider_uid"]) for i in identities] == [("guest", uid)]

    # 欢迎额度 = 注册 / OTP 登录同一条幂等账本行（同 delta、同幂等键）。
    ledger = db_rows("minute_ledger", where="user_id = :uid", params={"uid": uid})
    assert [
        (entry["delta_seconds"], entry["balance_after_seconds"], entry["idempotency_key"])
        for entry in ledger
    ] == [(1200, 1200, f"grant:{uid}:initial")]

    # 再进一次是另一个账号，绝不是同一个；两个令牌各指各的 user_id。
    other = _enter(client)
    assert other["user_id"] != uid
    me_other = client.get("/api/v1/auth/me", headers=_bearer(other))
    assert me_other.json()["user_id"] == other["user_id"]
    assert db_scalar("SELECT count(*) FROM users WHERE phone_e164 IS NULL") == 2

    # 数据隔离：各自同意后，A 存的计划 B 看不到。
    for token_body in (body, other):
        accepted = client.post("/api/v1/consent/accept", json={}, headers=_bearer(token_body))
        assert accepted.status_code == 200, accepted.text
    saved = client.post(
        "/api/v1/plans",
        json={"session_id": "ses_guest_a", "title": "猜动物叫声", "detail": "早起玩5分钟", "opt_in_confirmed": True},
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    assert client.get("/api/v1/plans", headers=headers).json()["plans"]
    assert client.get("/api/v1/plans", headers=_bearer(other)).json()["plans"] == []


def test_guest_entry_ignores_role_and_school_in_request(client, guest_entry_on):
    """本接口没有请求体：就算客户端硬塞 role / school_id，也一律不采信（A9 同口径）。"""
    res = client.post(GUEST_URL, json={"role": "ops", "school_id": "mo_pilot", "phone_e164": "+8613800000000"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["role"] == "parent"
    assert body["school_id"] == "sz_pilot"
    row = db_rows("users", where="id = :uid", params={"uid": body["user_id"]})[0]
    assert row["role"] == "parent"
    assert row["school_id"] == "sz_pilot"
    assert row["phone_e164"] is None


def test_guest_is_gated_by_consent_until_accepted(client, guest_entry_on):
    """访客在鉴权上就是普通家长：未同意前业务接口照旧 403 CONSENT_REQUIRED，同意后放行。"""
    body = _enter(client)
    headers = _bearer(body)

    blocked = client.get("/api/v1/catalog/home", headers=headers)
    assert blocked.status_code == 403, blocked.text
    assert blocked.json()["detail"]["code"] == "CONSENT_REQUIRED"
    # 没有谁替访客点过同意。
    assert lookup_user(body["user_id"])["consent_version"] is None

    accepted = client.post("/api/v1/consent/accept", json={}, headers=headers)
    assert accepted.status_code == 200, accepted.text
    assert lookup_user(body["user_id"])["consent_version"] == accepted.json()["policy_version"]
    assert client.get("/api/v1/catalog/home", headers=headers).status_code == 200


def test_guest_daily_limit_reached(client, monkeypatch):
    """MINNA_GUEST_DAILY_LIMIT=2：前两次 200，第三次 429 GUEST_DAILY_LIMIT_REACHED，users 只多 2 行。"""
    monkeypatch.setenv("MINNA_GUEST_ENTRY_ENABLED", "1")
    monkeypatch.setenv("MINNA_GUEST_DAILY_LIMIT", "2")
    before = db_scalar("SELECT count(*) FROM users")

    first = client.post(GUEST_URL)
    second = client.post(GUEST_URL)
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json()["user_id"] != second.json()["user_id"]

    third = client.post(GUEST_URL)
    assert third.status_code == 429, third.text
    assert third.json()["detail"] == {"code": "GUEST_DAILY_LIMIT_REACHED"}
    assert "access_token" not in third.text
    assert db_scalar("SELECT count(*) FROM users") == before + 2


def test_guest_daily_limit_counts_only_today_utc_plus_8(client, monkeypatch):
    """每日上限按 UTC+8 自然日统计：昨天进入的访客不占今天的名额。"""
    monkeypatch.setenv("MINNA_GUEST_ENTRY_ENABLED", "1")
    monkeypatch.setenv("MINNA_GUEST_DAILY_LIMIT", "2")

    yesterday = _enter(client)
    # 把这位访客标记行的时间挪到「今天（UTC+8）零点」前一秒 = 昨天。
    local_midnight = datetime.now(GUEST_DAY_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    just_before_today = local_midnight.astimezone(timezone.utc) - timedelta(seconds=1)
    db_execute(
        "UPDATE user_identities SET created_at = :ts WHERE provider = 'guest' AND user_id = :uid",
        {"ts": just_before_today, "uid": yesterday["user_id"]},
    )

    # 今天的名额仍是完整的 2 个。
    today = [_enter(client), _enter(client)]
    assert len({entry["user_id"] for entry in today} | {yesterday["user_id"]}) == 3
    fourth = client.post(GUEST_URL)
    assert fourth.status_code == 429, fourth.text
    assert fourth.json()["detail"] == {"code": "GUEST_DAILY_LIMIT_REACHED"}


def test_concurrent_guest_entry_never_oversubscribes_daily_limit(client, monkeypatch):
    """并发不超发：上限 3，20 路同时进入恰好 3 个成功（口径同邀请码核销 A9-5）。

    少了计数前的事务级 advisory 锁，各路会各自读到旧计数而一起越过上限
    （竞态用例：去掉锁时大概率变红，不是每跑必红）。"""
    from minna.api.app import create_app

    monkeypatch.setenv("MINNA_GUEST_ENTRY_ENABLED", "1")
    monkeypatch.setenv("MINNA_GUEST_DAILY_LIMIT", "3")

    async def _scenario():
        transport = httpx.ASGITransport(app=create_app())
        async with httpx.AsyncClient(transport=transport, base_url="http://asgi-test") as ac:
            responses = await asyncio.gather(*[ac.post(GUEST_URL) for _ in range(20)])
        return [r.status_code for r in responses], [r.json() for r in responses]

    codes, bodies = asyncio.run(_scenario())
    assert codes.count(200) == 3, f"恰 3 个访客进入，实际 {codes}"
    assert codes.count(429) == 17, f"其余 17 个必须 429，实际 {codes}"
    refused = [bodies[i] for i, code in enumerate(codes) if code == 429]
    assert all(b["detail"] == {"code": "GUEST_DAILY_LIMIT_REACHED"} for b in refused)
    admitted = [bodies[i] for i, code in enumerate(codes) if code == 200]
    assert len({b["user_id"] for b in admitted}) == 3
    assert db_scalar("SELECT count(*) FROM users") == 3


def test_regular_parent_is_not_marked_guest(client):
    """普通登录账号的 /auth/me 里 guest 必须是 false——防止把所有人都标成访客。"""
    uid, headers = login_and_consent(client, phone="+8613800177777")
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200, me.text
    assert me.json()["user_id"] == uid
    assert me.json()["guest"] is False
    assert me.json()["display_account"] == "+86****7777"
    assert me.json()["phone_masked"] == "+86****7777"

    # 带 username 别名的试点账号同样不是访客，别名照旧优先。
    from minna.domains.admin_users import service as admin_service
    from minna.shared.store import default_store

    admin_service.ensure_default_accounts(default_store)
    login = client.post(
        "/api/v1/auth/password/login", json={"account": "parent", "password": "Minna2026!"}
    )
    assert login.status_code == 200, login.text
    pilot = client.get("/api/v1/auth/me", headers=_bearer(login.json())).json()
    assert pilot["guest"] is False
    assert pilot["display_account"] == "parent"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1", True),
        ("true", True),
        ("TRUE", True),
        (" On ", True),  # 去空白、大小写不敏感
        ("Yes", True),
        ("", False),
        ("0", False),
        ("false", False),
        ("off", False),
        ("no", False),
        ("2", False),  # 只有 1/true/on/yes 算打开
        ("yes,1", False),
    ],
)
def test_guest_entry_switch_is_explicit_opt_in(monkeypatch, raw, expected):
    """开关是显式 opt-in：只有 1/true/on/yes（大小写不敏感）算打开，其余一律关闭。"""
    monkeypatch.setenv("MINNA_GUEST_ENTRY_ENABLED", raw)
    assert service.guest_entry_enabled() is expected


def test_guest_entry_switch_unset_means_disabled(monkeypatch):
    monkeypatch.delenv("MINNA_GUEST_ENTRY_ENABLED", raising=False)
    assert service.guest_entry_enabled() is False


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("3", 3),
        (" 7 ", 7),
        ("0", 0),  # 合法整数：运营用它临时关门
        ("abc", 100),
        ("-1", 100),
        ("1.5", 100),
        ("", 100),
    ],
)
def test_guest_daily_limit_env_parsing(monkeypatch, raw, expected):
    """MINNA_GUEST_DAILY_LIMIT：非负整数照用，非法值回退默认 100。"""
    monkeypatch.setenv("MINNA_GUEST_DAILY_LIMIT", raw)
    assert service.guest_daily_limit() == expected


def test_guest_daily_limit_defaults_to_100_when_unset(monkeypatch):
    monkeypatch.delenv("MINNA_GUEST_DAILY_LIMIT", raising=False)
    assert service.guest_daily_limit() == 100


@pytest.mark.parametrize(
    ("now_utc", "day_start_utc", "day_end_utc"),
    [
        # 2026-12-26 00:30（UTC+8）→ 当天 = [12-25 16:00Z, 12-26 16:00Z)
        ("2026-12-25T16:30:00+00:00", "2026-12-25T16:00:00+00:00", "2026-12-26T16:00:00+00:00"),
        # 2026-12-25 23:59:59（UTC+8）→ 仍算 25 日
        ("2026-12-25T15:59:59+00:00", "2026-12-24T16:00:00+00:00", "2026-12-25T16:00:00+00:00"),
        # 零点整点归新的一天
        ("2026-12-25T16:00:00+00:00", "2026-12-25T16:00:00+00:00", "2026-12-26T16:00:00+00:00"),
        # 跨年：2027-01-01 01:00（UTC+8）
        ("2026-12-31T17:00:00+00:00", "2026-12-31T16:00:00+00:00", "2027-01-01T16:00:00+00:00"),
    ],
)
def test_guest_day_window_is_utc_plus_8_natural_day(now_utc, day_start_utc, day_end_utc):
    """UTC+8 自然日 → UTC 上的左闭右开区间 [零点, 次日零点)。"""
    start, end = service.guest_day_window_utc(datetime.fromisoformat(now_utc))
    assert (start, end) == (datetime.fromisoformat(day_start_utc), datetime.fromisoformat(day_end_utc))
