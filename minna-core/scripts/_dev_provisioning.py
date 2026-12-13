"""WP2 第 11 步 (G-11) · 开发脚本共用的显式建号与密码登录工具。

播种默认账号下线后（WP2 第 7 步），开发脚本不再依赖固定验证码或仓库里写
死的账号密码登录：本模块按生产同一条链路显式建号——

  邀请码（invites.create_invite，领域服务直调）
  → POST /auth/register（邀请码注册家长，学校从邀请码带出）
  → POST /auth/password/login（密码登录）→ POST /consent/accept

手机号与密码每次运行随机生成，不写进仓库、不打印；仅存活在进程内存里。
ops 类员工账号走 bootstrap_staff_from_env（生产同一入口），同样随机凭据。

仅限本机开发/测试脚本使用。生产只读自检 ``scripts/e2e_prod_verify.py``
不能建号，凭据一律来自环境变量，不得 import 本模块。
"""
from __future__ import annotations

import secrets
import string
from typing import Any

import httpx

_PASSWORD_ALPHABET = string.ascii_letters + string.digits


def random_password() -> str:
    """≥12 位、必含字母和数字的临时密码（满足注册强度规则，不落盘不打印）。"""
    while True:
        raw = "".join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(12))
        if any(c.isdigit() for c in raw) and any(c.isalpha() for c in raw):
            return raw


class PhoneSeries:
    """一次运行内互不重复的随机 +86 测试手机号（1[3-9] + 9 位，合法格式）。"""

    def __init__(self) -> None:
        self._run = secrets.randbelow(10**6)  # 6 位运行流水
        self._next = 0

    def next(self) -> str:
        self._next += 1
        assert self._next <= 999, "PhoneSeries supports up to 999 numbers per run"
        return f"+8613{self._run:06d}{self._next:03d}"


def mint_invite(school_id: str, *, max_uses: int) -> str:
    """领域服务直调生成在用邀请码（1 天有效；旧在用码自动停用）。"""
    from minna.domains.admin_users import invites as invites_service

    row = invites_service.create_invite(None, school_id=school_id, max_uses=max_uses, ttl_days=1)
    return str(row["code"])


def register_parent(
    base: str,
    client: httpx.Client,
    *,
    invite_code: str,
    phone: str,
    password: str,
) -> dict[str, Any]:
    """邀请码注册一个家长账号并完成知情同意，返回登录态。

    ``phone`` 是 E.164（+86 前缀）；注册接口吃本地号码 + 国家码，这里拆开。
    返回 ``{"user_id", "headers", "phone", "password"}``，headers 带 Bearer。
    """
    res = client.post(
        f"{base}/api/v1/auth/register",
        json={
            "phone": phone.removeprefix("+86"),
            "country_code": "+86",
            "password": password,
            "invite_code": invite_code,
        },
        timeout=15,
    )
    res.raise_for_status()
    body = res.json()
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    accept = client.post(f"{base}/api/v1/consent/accept", json={}, headers=headers, timeout=15)
    accept.raise_for_status()
    return {
        "user_id": str(body["user_id"]),
        "headers": headers,
        "phone": phone,
        "password": password,
    }


def password_login(base: str, client: httpx.Client, *, phone: str, password: str) -> dict[str, Any]:
    """密码登录并补知情同意，返回与 register_parent 同形的登录态。"""
    res = client.post(
        f"{base}/api/v1/auth/password/login",
        json={"account": phone, "password": password},
        timeout=15,
    )
    res.raise_for_status()
    body = res.json()
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    accept = client.post(f"{base}/api/v1/consent/accept", json={}, headers=headers, timeout=15)
    accept.raise_for_status()
    return {
        "user_id": str(body["user_id"]),
        "headers": headers,
        "phone": phone,
        "password": password,
    }


def provision_parents(
    base: str,
    client: httpx.Client,
    *,
    school_id: str,
    count: int,
    phones: PhoneSeries | None = None,
) -> list[dict[str, Any]]:
    """显式建 ``count`` 个家长（共用一枚大名额邀请码），返回登录态列表。"""
    invite_code = mint_invite(school_id, max_uses=max(count, 1))
    series = phones or PhoneSeries()
    return [
        register_parent(
            base, client, invite_code=invite_code,
            phone=series.next(), password=random_password(),
        )
        for _ in range(count)
    ]


def bootstrap_ops_account() -> tuple[str, str]:
    """走生产 bootstrap 入口显式建首个 ops 账号，返回 (phone, password)。

    凭据随机生成并塞进环境变量后调 ``bootstrap_staff_from_env``——与生产
    建首个员工账号是同一段代码，随机手机号保证幂等重跑不撞已有账号。
    ``bootstrap_staff_from_env`` 对 reviewer 那一对同样缺一即交互输入，
    所以这里把两对都给足，脚本里永远不会阻塞在 stdin。
    """
    import os

    from minna.domains.admin_users import service as admin_users_service

    phone = PhoneSeries().next()
    password = random_password()
    os.environ["MINNA_BOOTSTRAP_OPS_PHONE"] = phone
    os.environ["MINNA_BOOTSTRAP_OPS_PASSWORD"] = password
    os.environ.setdefault("MINNA_BOOTSTRAP_REVIEWER_PHONE", PhoneSeries().next())
    os.environ.setdefault("MINNA_BOOTSTRAP_REVIEWER_PASSWORD", random_password())
    admin_users_service.bootstrap_staff_from_env()
    return phone, password
