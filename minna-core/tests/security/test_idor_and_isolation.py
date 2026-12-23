"""Wave 5 M2 · 魔鬼级安全渗透套件：IDOR 越权 / RBAC 越权 / 两校隔离 / 并发幂等压测。

红线矩阵（Spec 10 M2，Phase 4 起全部跑在 PostgreSQL 测试库上）：

- IDOR：家长 A 用自己的 JWT 读写/删除家长 B 的 ``action_plans`` /
  ``session_reports`` / ``minute_ledger`` / ``payment_proofs`` / ``chat_sessions``
  -> 每一次都必须 403 或 404，且 B 的余额/数据零变化。
- RBAC：普通家长（以及越梯次的 uploader/reviewer）调 ``/api/v1/admin/*``
  -> 全部 403 ``FORBIDDEN_ROLE``；伪造提权 JWT / 错误密钥 JWT -> 401/403。
- 两校隔离：``sz_pilot`` 与 ``mo_pilot`` 的每行数据 school_id 严格归属，
  跨校读写 404，学校汇总两桶互不串库。
- 并发幂等（``asyncio.gather`` 20 并发打 ASGI app，同步端点落 anyio 线程池
  真实并发）：数字人准入在 ``max_concurrent_avatar=1`` 下严格放行 1 个、
  其余精准排队无竞态；20 并发重复 ``finish`` 只写 1 条 ``session_deduct``；
  20 并发重复核实同一付款凭证只写 1 条 ``manual_topup``。

brain(:18100) / OpenViking(:1933) 全程不被触碰：本套件只打业务 API 与
测试库；报告在挂断时当场生成，不经过任何队列。
"""
from __future__ import annotations

import asyncio
import time

import httpx
import jwt as pyjwt
from httpx import ASGITransport

from minna.api.app import create_app
from minna.shared.security import jwt_secret
from tests.db_helpers import db_rows
from tests.conftest import login_and_consent

# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------


def _detail(res) -> str:
    detail = res.json().get("detail")
    return detail["code"] if isinstance(detail, dict) else str(detail)


def _admit_audio(client, headers) -> str:
    res = client.post("/api/v1/sessions/admit", json={"mode": "audio_only"}, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()["session_id"]


def _save_plan(client, headers, title: str = "起床小游戏") -> dict:
    res = client.post(
        "/api/v1/plans",
        json={"session_id": "ses_seed", "title": title, "detail": "猜动物叫声", "opt_in_confirmed": True},
        headers=headers,
    )
    assert res.status_code == 200 and res.json()["saved"] is True, res.text
    return res.json()["plan"]


def _submit_proof(client, headers, requested_seconds: int) -> dict:
    res = client.post(
        "/api/v1/billing/proofs",
        json={"storage_key": "proofs/receipt.png", "requested_seconds": requested_seconds},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    return res.json()


def _login_ops(client, phone: str, school_id: str = "sz_pilot") -> dict[str, str]:
    _, headers = login_and_consent(client, phone=phone, school_id=school_id, role="ops")
    return headers


# ---------------------------------------------------------------------------
# a) IDOR 越权：家长 A 的 JWT 打家长 B 的五种资源
# ---------------------------------------------------------------------------


def test_idor_action_plans_read_update_delete_foreign_404(client):
    _, a_headers = login_and_consent(client, phone="+8613510000001")
    _, b_headers = login_and_consent(client, phone="+8613510000002")

    plan = _save_plan(client, a_headers)
    foreign_patch = client.patch(
        f"/api/v1/plans/{plan['id']}", json={"title": "被篡改的标题"}, headers=b_headers
    )
    foreign_delete = client.delete(f"/api/v1/plans/{plan['id']}", headers=b_headers)
    assert foreign_patch.status_code == 404, foreign_patch.text
    assert foreign_delete.status_code == 404, foreign_delete.text
    assert _detail(foreign_patch) == "PLAN_NOT_FOUND"
    assert _detail(foreign_delete) == "PLAN_NOT_FOUND"

    # B 的计划列表里永远看不到 A 的计划，A 的计划也原封未动。
    assert client.get("/api/v1/plans", headers=b_headers).json()["plans"] == []
    mine = client.get("/api/v1/plans", headers=a_headers).json()["plans"]
    assert [p["id"] for p in mine] == [plan["id"]]
    assert mine[0]["title"] == "起床小游戏"


def test_idor_session_reports_generate_and_read_foreign_404(client):
    _, a_headers = login_and_consent(client, phone="+8613510000011")
    _, b_headers = login_and_consent(client, phone="+8613510000012")

    a_sid = _admit_audio(client, a_headers)
    created = client.post(f"/api/v1/sessions/{a_sid}/report", json={}, headers=a_headers)
    assert created.status_code == 200
    assert created.json()["report_status"] == "ready"
    assert created.json()["summary_zh"]

    # B 生成 / 轮询 A 会话上的报告：全部 404（缺失与越权不可区分）。
    foreign_gen = client.post(f"/api/v1/sessions/{a_sid}/report", json={}, headers=b_headers)
    foreign_read = client.get(f"/api/v1/sessions/{a_sid}/report", headers=b_headers)
    assert foreign_gen.status_code == 404 and foreign_read.status_code == 404
    assert _detail(foreign_read) == "REPORT_NOT_FOUND"

    # B 的报告历史只含 B 自己（这里是 0 条），A 的报告 id 零暴露。
    assert client.get("/api/v1/reports", headers=b_headers).json()["reports"] == []
    mine = client.get("/api/v1/reports", headers=a_headers).json()["reports"]
    assert [r["session_id"] for r in mine] == [a_sid]


def test_idor_chat_sessions_every_mutation_404_and_zero_deduction(client):
    _, a_headers = login_and_consent(client, phone="+8613510000021")
    _, b_headers = login_and_consent(client, phone="+8613510000022")

    a_sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=a_headers
    ).json()["session_id"]

    probes = [
        ("POST", f"/api/v1/sessions/{a_sid}/first-utterance", None),
        ("POST", f"/api/v1/sessions/{a_sid}/pause", None),
        ("POST", f"/api/v1/sessions/{a_sid}/resume", None),
        ("POST", f"/api/v1/sessions/{a_sid}/tick?elapsed_seconds=10", None),
        ("POST", f"/api/v1/sessions/{a_sid}/finish", {"billable_seconds": 300}),
        ("POST", f"/api/v1/sessions/{a_sid}/messages", {"content": "越权写入"}),
    ]
    for method, url, body in probes:
        res = client.request(method, url, json=body, headers=b_headers)
        assert res.status_code == 404, f"{method} {url} -> {res.status_code}"
        assert _detail(res) == "SESSION_NOT_FOUND"

    # A 的会话未被终结、余额分毫未扣，账本里没有 B 造成的扣减行。
    assert client.get("/api/v1/ledger/me", headers=a_headers).json()["remaining_seconds"] == 1200
    session = db_rows("chat_sessions", where="id = :sid", params={"sid": a_sid})[0]
    assert session["status"] == "ready" and int(session["billable_seconds"]) == 0
    assert db_rows("minute_ledger", where="event_type = 'session_deduct'") == []


def test_idor_minute_ledger_only_own_entries_visible(client):
    a_id, a_headers = login_and_consent(client, phone="+8613510000031")
    b_id, b_headers = login_and_consent(client, phone="+8613510000032")

    a_sid = client.post(
        "/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=a_headers
    ).json()["session_id"]
    client.post(f"/api/v1/sessions/{a_sid}/finish", json={"billable_seconds": 300}, headers=a_headers)

    a_ledger = client.get("/api/v1/ledger/me", headers=a_headers).json()
    b_ledger = client.get("/api/v1/ledger/me", headers=b_headers).json()

    # 账本没有"按 user_id 查别人"的入口；/me 视图必须严格只含自己的流水。
    assert a_ledger["entries"] and {e["user_id"] for e in a_ledger["entries"]} == {a_id}
    assert a_ledger["remaining_seconds"] == 900
    # B 只有自己的注册赠款，A 的扣减流水对 B 完全不可见。
    assert [e["user_id"] for e in b_ledger["entries"]] == [b_id]
    assert [e["event_type"] for e in b_ledger["entries"]] == ["monthly_grant"]
    assert b_ledger["remaining_seconds"] == 1200
    # store 层：流水各归各家，互不污染。
    for entry in db_rows("minute_ledger"):
        expected = {a_id, b_id}
        assert entry["user_id"] in expected
        assert entry["school_id"] == "sz_pilot"


def test_idor_payment_proofs_isolated_and_cross_verify_blocked(client):
    _, a_headers = login_and_consent(client, phone="+8613510000041")
    _, b_headers = login_and_consent(client, phone="+8613510000042")

    proof = _submit_proof(client, a_headers, requested_seconds=600)

    # B 的账单页看不到 A 的凭证；B 用家长路径与 admin 路径核实 A 的凭证都 403。
    assert client.get("/api/v1/billing/me", headers=b_headers).json()["proofs"] == []
    parent_path = client.post(
        f"/api/v1/billing/proofs/{proof['id']}/verify", json={"approved": True}, headers=b_headers
    )
    admin_path = client.post(
        f"/api/v1/admin/billing/proofs/{proof['id']}/verify",
        json={"approved": True},
        headers=b_headers,
    )
    assert parent_path.status_code == 403 and admin_path.status_code == 403
    assert _detail(parent_path) == "FORBIDDEN_ROLE"

    # 凭证仍 pending、余额未动，A 自己的账单页能看到自己的凭证。
    mine = client.get("/api/v1/billing/me", headers=a_headers).json()
    assert [p["id"] for p in mine["proofs"]] == [proof["id"]]
    assert mine["proofs"][0]["status"] == "pending"
    assert mine["balance_seconds"] == 1200


# ---------------------------------------------------------------------------
# b) RBAC 越权：普通家长 / 越梯次角色打 /api/v1/admin/*
# ---------------------------------------------------------------------------

_ADMIN_PROBES: tuple[tuple[str, str, dict | None], ...] = (
    ("POST", "/api/v1/admin/knowledge/upload",
     {"title": "越权上传", "asset_type": "pdf", "license_source": "public", "ov_resource_uri": "local://x"}),
    ("GET", "/api/v1/admin/knowledge/versions", None),
    ("GET", "/api/v1/admin/knowledge/versions/ver_fake/preview", None),
    ("POST", "/api/v1/admin/knowledge/jobs/tick", {}),
    ("POST", "/api/v1/admin/knowledge/versions/ver_fake/review", {"decision": "approved"}),
    ("GET", "/api/v1/admin/alerts", None),
    ("PATCH", "/api/v1/admin/alerts/alt_fake", {"status": "acknowledged"}),
    ("GET", "/api/v1/admin/billing/proofs", None),
    ("POST", "/api/v1/admin/billing/proofs/pay_fake/verify", {"approved": True}),
    ("POST", "/api/v1/billing/proofs/pay_fake/verify", {"approved": True}),
    ("GET", "/api/v1/admin/schools/summary", None),
    # C-3 (Task 10): the parent-request worklist and its two ops-only
    # transitions. execute carries the second confirmation — a parent must
    # never reach it, let alone with confirm=true.
    ("GET", "/api/v1/admin/requests", None),
    ("POST", "/api/v1/admin/requests/preq_fake/accept", None),
    ("POST", "/api/v1/admin/requests/preq_fake/execute", {"confirm": True}),
)


def test_rbac_parent_blocked_from_every_admin_endpoint(client):
    _, parent_headers = login_and_consent(client, phone="+8613520000001")
    for method, url, body in _ADMIN_PROBES:
        res = client.request(method, url, json=body, headers=parent_headers)
        assert res.status_code == 403, f"{method} {url} -> {res.status_code} {res.text}"
        assert _detail(res) == "FORBIDDEN_ROLE", f"{method} {url} -> {_detail(res)}"


def _login_raw_role(client, phone: str, role: str, school_id: str = "sz_pilot") -> dict[str, str]:
    """Staff token via the fixture seam (WP2): the account is seeded straight
    into the DB and the token comes from password login — never from the OTP
    endpoint trusting a request-supplied ``role``."""
    from tests.conftest import login_and_consent

    _, headers = login_and_consent(client, phone=phone, school_id=school_id, role=role)
    return headers


def test_rbac_role_ladder_uploader_reviewer_cannot_cross(client):
    """审发分离红线：uploader 不能审核任何版本，reviewer 不能上传，
    两者都不能核实付款（OPS 专属）或看学校汇总。"""
    uploader = _login_raw_role(client, "+8613520000011", "uploader")
    reviewer = _login_raw_role(client, "+8613520000012", "reviewer")

    uploaded = client.post(
        "/api/v1/admin/knowledge/upload",
        json={"title": "合规上传", "asset_type": "pdf", "license_source": "CC-BY"},
        headers=uploader,
    )
    assert uploaded.status_code == 200, uploaded.text
    version_id = uploaded.json()["version_id"]

    cross: list[tuple[str, str, object, dict[str, str]]] = [
        ("POST", f"/api/v1/admin/knowledge/versions/{version_id}/review",
         {"decision": "approved"}, uploader),  # uploader 不能审核
        ("GET", "/api/v1/admin/schools/summary", None, uploader),
        ("POST", "/api/v1/admin/billing/proofs/pay_fake/verify", {"approved": True}, uploader),
        ("POST", "/api/v1/admin/knowledge/upload",
         {"title": "reviewer 越权上传", "asset_type": "pdf", "license_source": "CC-BY"}, reviewer),
        ("POST", "/api/v1/admin/billing/proofs/pay_fake/verify", {"approved": True}, reviewer),
    ]
    for method, url, body, headers in cross:
        res = client.request(method, url, json=body, headers=headers)
        assert res.status_code == 403, f"{method} {url} -> {res.status_code}"
        assert _detail(res) == "FORBIDDEN_ROLE"

    # reviewer 能看告警台（合法），但不能借此核实付款。
    assert client.get("/api/v1/admin/alerts", headers=reviewer).status_code == 200


def test_forged_jwt_privilege_escalation_rejected(client):
    """自签名提权 JWT（role=ops / 错误密钥）一律 401/403，无法越进 admin 面。"""
    _, parent_headers = login_and_consent(client, phone="+8613520000021")

    now = int(time.time())
    elevated = pyjwt.encode(
        {"school": "sz_pilot", "role": "ops", "iat": now, "exp": now + 600,
         "jti": "forged-elevated-jti", "sub": "forged-sub"},
        jwt_secret(),
        algorithm="HS256",
    )
    wrong_secret = pyjwt.encode(
        {"school": "sz_pilot", "role": "ops", "iat": now, "exp": now + 600,
         "jti": "forged-wrong-key", "sub": "forged-sub"},
        "attacker-owned-secret-0123456789abcdefgh",
        algorithm="HS256",
    )
    for label, token in (("elevated-claims", elevated), ("wrong-secret", wrong_secret)):
        res = client.get(
            "/api/v1/admin/schools/summary", headers={"Authorization": f"Bearer {token}"}
        )
        assert res.status_code in (401, 403), f"{label} -> {res.status_code} {res.text}"
    # 真实签发的家长 JWT 仍然正常，业务没有被误伤。
    assert client.get("/api/v1/ledger/me", headers=parent_headers).status_code == 200


# ---------------------------------------------------------------------------
# c) 两校隔离：sz_pilot 与 mo_pilot 互不串库
# ---------------------------------------------------------------------------


def test_two_school_entities_carry_strict_school_attribution(client):
    _, sz_headers = login_and_consent(client, phone="+8613530000001", school_id="sz_pilot")
    _, mo_headers = login_and_consent(client, phone="+8613530000002", school_id="mo_pilot")

    sz_sid = _admit_audio(client, sz_headers)
    mo_sid = _admit_audio(client, mo_headers)
    sz_plan = _save_plan(client, sz_headers, title="sz计划")
    mo_plan = _save_plan(client, mo_headers, title="mo计划")
    sz_proof = _submit_proof(client, sz_headers, requested_seconds=600)
    mo_proof = _submit_proof(client, mo_headers, requested_seconds=300)

    # 每一行的 school_id 都严格归属创建者学校，无一行串校。
    assert db_rows("chat_sessions", where="id = :sid", params={"sid": sz_sid})[0]["school_id"] == "sz_pilot"
    assert db_rows("chat_sessions", where="id = :sid", params={"sid": mo_sid})[0]["school_id"] == "mo_pilot"
    assert db_rows("action_plans", where="id = :pid", params={"pid": sz_plan["id"]})[0]["school_id"] == "sz_pilot"
    assert db_rows("action_plans", where="id = :pid", params={"pid": mo_plan["id"]})[0]["school_id"] == "mo_pilot"
    assert db_rows("payment_proofs", where="id = :pid", params={"pid": sz_proof["id"]})[0]["school_id"] == "sz_pilot"
    assert db_rows("payment_proofs", where="id = :pid", params={"pid": mo_proof["id"]})[0]["school_id"] == "mo_pilot"
    for entry in db_rows("minute_ledger"):
        assert entry["school_id"] in {"sz_pilot", "mo_pilot"}

    # 跨校家长互相看不到/改不了对方任何资源（404）。
    foreign_patch = client.patch(
        f"/api/v1/plans/{sz_plan['id']}", json={"title": "串校改写"}, headers=mo_headers
    )
    foreign_report = client.post(f"/api/v1/sessions/{sz_sid}/report", json={}, headers=mo_headers)
    assert foreign_patch.status_code == 404 and foreign_report.status_code == 404
    assert [p["id"] for p in client.get("/api/v1/plans", headers=mo_headers).json()["plans"]] == [
        mo_plan["id"]
    ]
    assert [
        p["id"] for p in client.get("/api/v1/billing/me", headers=mo_headers).json()["proofs"]
    ] == [mo_proof["id"]]


def test_two_school_summary_buckets_never_mix(client):
    _, sz_headers = login_and_consent(client, phone="+8613530000011", school_id="sz_pilot")
    _, mo_headers = login_and_consent(client, phone="+8613530000012", school_id="mo_pilot")
    ops_headers = _login_ops(client, "+8613530000019", school_id="sz_pilot")

    _admit_audio(client, sz_headers)
    _admit_audio(client, mo_headers)
    _save_plan(client, sz_headers)
    _save_plan(client, mo_headers)
    sz_proof = _submit_proof(client, sz_headers, requested_seconds=600)
    mo_proof = _submit_proof(client, mo_headers, requested_seconds=300)
    assert client.post(
        f"/api/v1/admin/billing/proofs/{sz_proof['id']}/verify",
        json={"approved": True},
        headers=ops_headers,
    ).status_code == 200
    assert client.post(
        f"/api/v1/admin/billing/proofs/{mo_proof['id']}/verify",
        json={"approved": True},
        headers=ops_headers,
    ).status_code == 200

    summary = client.get(
        "/api/v1/admin/schools/summary", headers=ops_headers
    ).json()["schools"]
    sz, mo = summary["sz_pilot"], summary["mo_pilot"]
    # 两桶各自只统计自己的数据：人数/会话/入账分毫不串。
    assert sz["parent_count"] == 1 and mo["parent_count"] == 1
    assert sz["session_count"] == 1 and mo["session_count"] == 1
    assert sz["manual_topup_count"] == 1 and mo["manual_topup_count"] == 1
    assert sz["manual_topup_seconds"] == 600 and mo["manual_topup_seconds"] == 300

    # 账本流水归属：600s 记在 sz 名下、300s 记在 mo 名下。
    ledger_schools = {
        e["school_id"]: int(e["delta_seconds"])
        for e in db_rows("minute_ledger", where="event_type = 'manual_topup'")
    }
    assert ledger_schools == {"sz_pilot": 600, "mo_pilot": 300}


# ---------------------------------------------------------------------------
# d) 并发幂等压测：asyncio.gather 20 并发打真实 ASGI 栈
# ---------------------------------------------------------------------------


async def _async_login(
    ac: httpx.AsyncClient, phone: str, school_id: str, role: str
) -> dict[str, str]:
    res = await ac.post(
        "/api/v1/auth/sms/verify",
        json={"phone_e164": phone, "otp_code": "123456", "school_id": school_id, "role": role},
    )
    assert res.status_code == 200, res.text
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    if role == "parent":
        await ac.post("/api/v1/consent/accept", json={}, headers=headers)
    return headers


def _fire_concurrent(n: int, attack):
    """Open one event loop + ASGI transport and fire ``n`` truly concurrent requests.

    Sync FastAPI endpoints run in anyio's threadpool, so all n requests are
    genuinely in flight at once — this is what makes the M9 cap and the
    ledger/proof idempotency gates observable under stress."""
    app = create_app()

    async def _main():
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://asgi-test") as ac:
            return await asyncio.gather(*[attack(ac, i) for i in range(n)])

    return asyncio.run(_main())


def test_concurrent_admit_cap_is_never_oversubscribed(client, monkeypatch):
    """20 并发数字人准入 @ max_concurrent_avatar=1：严格放行 1、19 个精准排队。"""
    monkeypatch.setenv("MINNA_MAX_CONCURRENT_AVATAR", "1")

    async def _attack(ac, i):
        headers = await _async_login(ac, f"+8613540000{i:03d}", "sz_pilot", "parent")
        return await ac.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers)

    responses = _fire_concurrent(20, _attack)
    assert all(r.status_code == 200 for r in responses), [r.text for r in responses]
    statuses = [r.json()["status"] for r in responses]
    ready = [r for r, s in zip(responses, statuses) if s == "ready"]
    queued = [r for r, s in zip(responses, statuses) if s == "queued"]

    assert len(ready) == 1, f"cap=1 却放行了 {len(ready)} 个: {statuses}"
    assert len(queued) == 19
    # 排队无竞态：每个 position 恰好一人，1..19 不重不漏。
    positions = sorted(r.json()["queue_position"] for r in queued)
    assert positions == list(range(1, 20))
    # store 实况与响应一致：活跃数字人会话恰好 1 个、队列恰好 19 人。
    assert len(db_rows("chat_sessions", where="mode = 'avatar_video' AND status = 'ready'")) == 1
    assert len(db_rows("chat_sessions", where="status = 'queued'")) == 19


def test_concurrent_finish_deducts_exactly_once(client):
    """同一会话 20 并发重复回调 finish：minute_ledger 严格只扣 1 次。"""

    async def _attack(ac, _i):
        headers = await _async_login(ac, "+8613541000001", "sz_pilot", "parent")
        admit = await ac.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers)
        sid = admit.json()["session_id"]
        return await asyncio.gather(
            *[
                ac.post(
                    f"/api/v1/sessions/{sid}/finish",
                    json={"billable_seconds": 300},
                    headers=headers,
                )
                for _ in range(20)
            ]
        )

    batches = _fire_concurrent(1, _attack)
    responses = batches[0]
    assert all(r.status_code == 200 for r in responses), [r.text for r in responses]
    bodies = [r.json() for r in responses]

    entry_ids = {b["ledger_entry_id"] for b in bodies}
    assert len(entry_ids) == 1 and None not in entry_ids
    assert {b["deducted_seconds"] for b in bodies} == {300}
    assert {b["remaining_seconds"] for b in bodies} == {900}

    deducts = db_rows("minute_ledger", where="event_type = 'session_deduct'")
    assert len(deducts) == 1, f"扣减写了 {len(deducts)} 行"
    assert int(deducts[0]["delta_seconds"]) == -300
    assert deducts[0]["idempotency_key"].startswith("session_deduct:")
    assert int(deducts[0]["balance_after_seconds"]) == 900


def test_concurrent_verify_credits_exactly_once(client):
    """20 并发重复核实同一付款凭证：manual_topup 严格只入账 1 次。"""
    from tests.conftest import fixture_password, seed_account

    # ops 号由夹具直写库造出（WP2）：OTP 接口不再被用来造管理员。
    seed_account("+8613542000009", role="ops")

    async def _scenario():
        app = create_app()
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://asgi-test") as ac:
            # 种子阶段（串行）：先固定住 proof 与 ops 身份，再开并发。
            parent = await _async_login(ac, "+8613542000001", "sz_pilot", "parent")
            submitted = await ac.post(
                "/api/v1/billing/proofs",
                json={"storage_key": "proofs/receipt.png", "requested_seconds": 600},
                headers=parent,
            )
            assert submitted.status_code == 200, submitted.text
            proof_id = submitted.json()["id"]
            ops_login = await ac.post(
                "/api/v1/auth/password/login",
                json={"account": "+8613542000009", "password": fixture_password("ops")},
            )
            assert ops_login.status_code == 200, ops_login.text
            ops = {"Authorization": f"Bearer {ops_login.json()['access_token']}"}

            responses = await asyncio.gather(
                *[
                    ac.post(
                        f"/api/v1/admin/billing/proofs/{proof_id}/verify",
                        json={"approved": True},
                        headers=ops,
                    )
                    for _ in range(20)
                ]
            )
            return proof_id, ops, responses

    proof_id, ops, responses = asyncio.run(_scenario())
    codes = [r.status_code for r in responses]
    approved = [r for r in responses if r.status_code == 200]
    conflicts = [r for r in responses if r.status_code == 409]
    assert len(approved) == 1, f"恰好 1 次核实成功，实际 {codes}"
    assert len(conflicts) == 19, codes
    assert _detail(conflicts[0]) == "PROOF_ALREADY_PROCESSED"

    # 三处一致：响应里的入账 id、账本行、余额都只发生一次。
    topups = db_rows("minute_ledger", where="event_type = 'manual_topup'")
    assert len(topups) == 1
    assert int(topups[0]["delta_seconds"]) == 600
    assert topups[0]["idempotency_key"] == f"manual_topup:{proof_id}"
    assert {r.json()["ledger_entry_id"] for r in approved} == {topups[0]["id"]}
    assert {r.json()["new_balance_seconds"] for r in approved} == {1800}

    # 幂等收口：事后单独再核实一次仍是 409，余额不再变化。
    async def _late_probe():
        transport = ASGITransport(app=create_app())
        async with httpx.AsyncClient(transport=transport, base_url="http://asgi-test") as ac:
            return await ac.post(
                f"/api/v1/admin/billing/proofs/{proof_id}/verify",
                json={"approved": True},
                headers=ops,
            )

    late = asyncio.run(_late_probe())
    assert late.status_code == 409
    assert len(db_rows("minute_ledger", where="event_type = 'manual_topup'")) == 1
