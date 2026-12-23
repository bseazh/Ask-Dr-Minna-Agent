#!/usr/bin/env python
"""改前 / 改后证据采集（F11 / F14 / C-3 / F22，周三 9 条缺陷键）。

对「PYTHONPATH 指向的那套代码 + MINNA_DATABASE_URL 指向的那个库」跑固定场景，
结果以 JSON 打到 stdout（诊断走 stderr）。同一个脚本两边各跑一次：

    # 改后（本分支工作区 + minna_evidence）
    cd docs/reports/milestone-1/features/_day3-evidence
    PYTHONPATH=<repo>/minna-core \
    MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_evidence' \
    MINNA_EVIDENCE_SIDE=after \
    <repo>/cv-engine/.venv/bin/python capture.py > after.json

    # 改前（基线 24c9a80 worktree + minna_base_evidence，alembic head 0010）
    PYTHONPATH=/tmp/minna-base/minna-core \
    MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_base_evidence' \
    MINNA_EVIDENCE_SIDE=before \
    <repo>/cv-engine/.venv/bin/python capture.py > before.json

场景键固定：D-F11-1 D-F11-5 D-F11-4 D-F14-1 D-F14-2 C-3 D-F22-1 D-F22-2 D-F22-3。
每个场景输出「输入 / 状态码或返回 / 库里的结果」。所有手机号均为假号段
（+86138/139/177xxxx 测试号），不含任何真实个人信息；日志不落对话正文。

并发缺陷（D-F11-4 / D-F14-1）与对应测试一样用栅栏/事件把两个操作卡在出事的
时间点上——不是靠概率碰运气。打点函数在两套代码里同名同签名：
  - D-F11-4: minna.domains.memory_commit.service.memory_enabled_for_user
  - D-F14-1: minna.domains.parent_requests.service._utcnow（先查后插之间的点）

本脚本会对目标库 TRUNCATE 业务表：默认拒绝（default-deny）——MINNA_DATABASE_URL
未设置、或指向两个证据库（minna_evidence / minna_base_evidence）以外的任何库时，
在任何引擎建立之前直接退出（wipe 的缺省回退是 minna_dev，绝不允许碰到）。
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

# ---- 环境先于任何 minna 导入固定下来（对齐 tests/conftest.py 的夹具）----
os.environ["MINNA_ENV"] = "development"
os.environ.setdefault("MINNA_MEMORY_UPDATE", "0")
os.environ["MINNA_LONGTERM_MEMORY_ENABLED"] = "1"

# ---- 默认拒（default-deny）：wipe() 会 TRUNCATE 业务表，只允许两个证据库 ----
ALLOWED_EVIDENCE_DBS = ("minna_evidence", "minna_base_evidence")


def _guard_evidence_db() -> str:
    """在任何引擎/连接建立之前校验 MINNA_DATABASE_URL 指向的库名。"""
    raw = os.environ.get("MINNA_DATABASE_URL", "").strip()
    if not raw:
        sys.exit(
            "拒绝执行：MINNA_DATABASE_URL 未设置。wipe() 会 TRUNCATE 业务表，"
            "未显式指定证据库时默认拒绝（get_engine() 的缺省回退是 minna_dev）。"
            "请显式指向 minna_evidence 或 minna_base_evidence。"
        )
    dbname = raw.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
    if dbname not in ALLOWED_EVIDENCE_DBS:
        sys.exit(
            f"拒绝执行：MINNA_DATABASE_URL 指向 {dbname!r}；本脚本只允许 "
            f"{', '.join(ALLOWED_EVIDENCE_DBS)}（TRUNCATE 保护，default-deny）。"
        )
    return dbname


EVIDENCE_DB = _guard_evidence_db()

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from minna.api.app import create_app  # noqa: E402
from minna.db.session import get_engine  # noqa: E402

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.ERROR)

SIDE = os.environ.get("MINNA_EVIDENCE_SIDE", "unknown")

# 与 tests/conftest.py 的 BUSINESS_TABLES 对齐（schools 不清，alembic_version 不动）。
# parent_memory_off_periods 只在改后存在——wipe 按库里实际存在的表裁剪。
WIPE_TABLES = (
    "audit_logs",
    "payment_proofs",
    "safety_alerts",
    "minute_ledger",
    "session_memory",
    "session_reports",
    "action_plans",
    "memory_commit_jobs",
    "parent_memory_settings",
    "parent_memory_off_periods",
    "chat_messages",
    "chat_sessions",
    "media_catalog_items",
    "knowledge_reviews",
    "knowledge_versions",
    "knowledge_assets",
    "deletion_requests",
    "survey_participations",
    "consent_records",
    "school_invites",
    "user_identities",
    "users",
    "job_queue",
)
SCHOOL_SEEDS = (
    {"id": "sz_pilot", "code": "sz_pilot", "name": "深圳试点学校"},
    {"id": "mo_pilot", "code": "mo_pilot", "name": "澳门试点学校"},
)


def wipe() -> None:
    """清空本场景会弄脏的业务表并补种试点学校（对齐 reset_postgres 的种子）。"""
    with get_engine().connect() as conn:
        present = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public'"
                )
            )
        }
    targets = [t for t in WIPE_TABLES if t in present]
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE TABLE {', '.join(targets)} RESTART IDENTITY CASCADE"))
        for school in SCHOOL_SEEDS:
            conn.execute(
                text(
                    "INSERT INTO schools (id, code, name) VALUES (:id, :code, :name) "
                    "ON CONFLICT (id) DO NOTHING"
                ),
                school,
            )


def sql_scalar(sql: str, params: dict | None = None) -> Any:
    with get_engine().connect() as conn:
        return conn.execute(text(sql), params or {}).scalar()


def sql_rows(sql: str, params: dict | None = None) -> list[dict]:
    with get_engine().connect() as conn:
        return [dict(r) for r in conn.execute(text(sql), params or {}).mappings()]


def db_try(label: str, fn) -> tuple[str, str]:
    """跑一个只读查询；改前库没有的表（如 parent_memory_off_periods）标 n/a。"""
    try:
        return label, fn()
    except Exception as exc:  # noqa: BLE001 — 证据采集要照常往下走
        return label, f"n/a（{type(exc).__name__}）"


# ---- 账号播种（复制 tests/conftest.py seed_account 的最小形态）-------------


def seed_account(phone: str, school_id: str = "sz_pilot", role: str = "parent") -> str:
    from sqlalchemy import select

    from minna.db.models import User, UserIdentity
    from minna.db.session import get_session_factory
    from minna.domains.admin_users.service import hash_password
    from minna.shared.store import new_id

    pw = "ParentTest2026a" if role == "parent" else "OpsTest2026a"
    factory = get_session_factory()
    with factory() as db:
        row = db.scalar(select(User).where(User.phone_e164 == phone))
        if row is None:
            uid = new_id("usr")
            db.add(
                User(
                    id=uid, school_id=school_id, phone_e164=phone, role=role,
                    consent_version=None, status="active",
                )
            )
            db.add(UserIdentity(id=new_id("ide"), school_id=school_id, user_id=uid,
                                provider="phone", provider_uid=phone))
            db.add(UserIdentity(id=new_id("ide"), school_id=school_id, user_id=uid,
                                provider="password_hash", provider_uid=f"{uid}:{hash_password(pw)}"))
            if role == "parent":
                from minna.domains.auth_consent.service import _grant_initial_minutes_pg

                _grant_initial_minutes_pg(db, uid, school_id)
            db.commit()
            return uid
        db.commit()
        return row.id


def make_account(client: TestClient, phone: str, role: str = "parent") -> tuple[str, dict]:
    """播种 + 直接签发 token（与 conftest.login_and_consent 同一条路径）+ 同意书。"""
    from minna.db.models import User
    from minna.db.session import get_session_factory
    from minna.domains.auth_consent import service as auth_service
    from minna.shared.store import default_store

    uid = seed_account(phone, role=role)
    from sqlalchemy import select as _select

    with get_session_factory()() as db:
        row = db.scalar(_select(User).where(User.id == uid))
        user = {
            "id": row.id, "school_id": row.school_id, "phone_e164": row.phone_e164,
            "role": row.role, "consent_version": row.consent_version,
        }
    token = auth_service.issue_access_token(default_store, user)
    headers = {"Authorization": f"Bearer {token}"}
    if role == "parent":
        res = client.post("/api/v1/consent/accept", json={}, headers=headers)
        assert res.status_code == 200, res.text
    return uid, headers


def detail_code(resp) -> str | None:
    """错误响应里 UI 能解释的 code（detail 为 dict 时）。"""
    try:
        body = resp.json()
    except Exception:  # noqa: BLE001
        return None
    detail = body.get("detail")
    if isinstance(detail, dict):
        return str(detail.get("code"))
    return None


def step_of(call: str, resp) -> dict:
    return {"call": call, "status": resp.status_code, "code": detail_code(resp)}


def admit_and_finish(client: TestClient, headers: dict, mode: str = "text") -> str:
    sid = client.post("/api/v1/sessions/admit", json={"mode": mode}, headers=headers).json()["session_id"]
    res = client.post(f"/api/v1/sessions/{sid}/finish", json={}, headers=headers)
    assert res.status_code == 200, res.text
    return sid


def code_tree_sha() -> str | None:
    """PYTHONPATH 指向的那套代码树的 git 提交号。"""
    import minna

    root = os.path.dirname(os.path.dirname(os.path.abspath(minna.__file__)))
    try:
        out = subprocess.run(
            ["git", "-C", root, "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=10, check=True,
        )
        return out.stdout.strip()
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# 场景
# ---------------------------------------------------------------------------


def scenario_d_f11_5(client: TestClient) -> dict:
    """PUT 记忆开关收到非布尔：改前 200 并把开关写坏；改后 422 且原值不动。"""
    phone = "+8613800138001"
    _, headers = make_account(client, phone)
    before = client.get("/api/v1/memory/setting", headers=headers)
    refused = client.put("/api/v1/memory/setting", json={"memory_enabled": "false"}, headers=headers)
    after = client.get("/api/v1/memory/setting", headers=headers)

    def _setting():
        v = sql_scalar("SELECT memory_enabled FROM parent_memory_settings WHERE user_id = "
                       "(SELECT id FROM users WHERE phone_e164 = :p)", {"p": phone})
        return "无行（缺行=开）" if v is None else f"memory_enabled={v}"

    return {
        "input": f"PUT /api/v1/memory/setting  body={{\"memory_enabled\": \"false\"}}（家长 {phone}，假号段）",
        "result": (
            f"{refused.status_code}"
            + (f"（{detail_code(refused)}）" if detail_code(refused) else "")
            + f"，GET 回读 memory_enabled={after.json().get('memory_enabled')}"
        ),
        "steps": [
            step_of("GET /memory/setting（改前初值）", before),
            step_of("PUT body={\"memory_enabled\": \"false\"}", refused),
            step_of("GET /memory/setting（之后）", after),
        ],
        "db": dict([db_try("parent_memory_settings.memory_enabled", _setting)]),
    }


def scenario_d_f11_1(client: TestClient) -> dict:
    """关闭期间结束的会话，重开后是否被补提交进长期记忆。"""
    from minna.domains.memory_commit import service as mcs

    phone = "+8613800138002"
    _, headers = make_account(client, phone)
    off = client.put("/api/v1/memory/setting", json={"memory_enabled": False}, headers=headers)
    closed_sid = admit_and_finish(client, headers)
    jobs_after_finish = sql_rows(
        "SELECT status FROM memory_commit_jobs WHERE session_id = :sid AND kind = 'commit'",
        {"sid": closed_sid},
    )
    on = client.put("/api/v1/memory/setting", json={"memory_enabled": True}, headers=headers)
    backfilled = mcs.enqueue_ended_sessions()
    jobs_after_reopen = sql_rows(
        "SELECT status FROM memory_commit_jobs WHERE session_id = :sid AND kind = 'commit'",
        {"sid": closed_sid},
    )
    # 对照（漏提交安全网）：重开之后才结束的会话仍要能被补提交。
    open_sid = admit_and_finish(client, headers)
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM memory_commit_jobs WHERE session_id = :sid"), {"sid": open_sid})
    control_backfilled = mcs.enqueue_ended_sessions()
    control_jobs = sql_rows(
        "SELECT status FROM memory_commit_jobs WHERE session_id = :sid AND kind = 'commit'",
        {"sid": open_sid},
    )

    def _periods():
        rows = sql_rows(
            "SELECT to_char(off_at, 'MM-DD HH24:MI:SS') AS off_at, "
            "COALESCE(to_char(on_at, 'MM-DD HH24:MI:SS'), '仍关闭') AS on_at "
            "FROM parent_memory_off_periods ORDER BY off_at"
        )
        return "; ".join(f"[{r['off_at']} → {r['on_at']}]" for r in rows) or "无行"

    def _dbjobs(sid: str):
        rows = sql_rows(
            "SELECT status FROM memory_commit_jobs WHERE session_id = :sid AND kind = 'commit'",
            {"sid": sid},
        )
        return [r["status"] for r in rows] or []

    return {
        "input": (
            "PUT memory_enabled=false → admit+finish 会话A（关闭期内结束）→ "
            "PUT memory_enabled=true → 触发补提交 enqueue_ended_sessions()；"
            "对照：重开后 admit+finish 会话B"
        ),
        "result": (
            f"关闭期结束：{len(jobs_after_finish)} 条任务；重开后补提交 {backfilled} 条；"
            f"对照会话补提交 {control_backfilled} 条"
        ),
        "steps": [
            step_of("PUT memory_enabled=false", off),
            {"call": "会话A admit+finish（关闭期内结束）", "status": 200, "code": None},
            step_of("PUT memory_enabled=true", on),
            {"call": "enqueue_ended_sessions()（重开后）", "status": int(backfilled),
             "code": f"会话A 现有任务={_dbjobs(closed_sid) if _dbjobs(closed_sid) else '无'}"},
            {"call": "enqueue_ended_sessions()（对照会话B）", "status": int(control_backfilled),
             "code": f"会话B 任务={_dbjobs(open_sid) if _dbjobs(open_sid) else '无'}"},
        ],
        "db": dict([
            db_try("memory_commit_jobs[会话A]",
                   lambda: str(_dbjobs(closed_sid)) if _dbjobs(closed_sid) else "无行"),
            db_try("memory_commit_jobs[会话B]",
                   lambda: str(_dbjobs(open_sid)) if _dbjobs(open_sid) else "无行"),
            db_try("parent_memory_off_periods", _periods),
        ]),
    }


def scenario_d_f11_4(client: TestClient) -> dict:
    """关开关与结束会话并发：改后由 advisory 锁串行化，不留下待处理任务。"""
    from minna.domains.memory_commit import service as mcs

    phone = "+8613900138003"
    uid, _ = make_account(client, phone)
    read_done, go = threading.Event(), threading.Event()
    real_read = mcs.memory_enabled_for_user

    def paused_read(user_id):
        allowed = real_read(user_id)
        read_done.set()                     # 结束流程已读完开关……
        go.wait(timeout=10)                 # ……并在插入前被暂停
        return allowed

    mcs.memory_enabled_for_user = paused_read
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            finish = pool.submit(
                mcs.enqueue_commit, "ses_ev_df114",
                reason_code=mcs.REASON_EXPLICIT_FINISH, user_id=uid, school_id="sz_pilot",
            )
            assert read_done.wait(timeout=10)
            switch_off = pool.submit(mcs.set_memory_enabled, uid, "sz_pilot", False)
            # 等关开关要么跑完（缺陷：无锁），要么卡在我们的 advisory 锁上（修复）。
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not switch_off.done():
                waiting = sql_scalar(
                    "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"
                )
                if waiting:
                    break
                time.sleep(0.05)
            go.set()
            finish.result(timeout=10)
            switch_off.result(timeout=10)
    finally:
        mcs.memory_enabled_for_user = real_read

    active = sql_scalar(
        "SELECT count(*) FROM memory_commit_jobs WHERE user_id = :uid "
        "AND kind = 'commit' AND status IN ('pending', 'accepted')",
        {"uid": uid},
    )
    switch_now = sql_scalar(
        "SELECT memory_enabled FROM parent_memory_settings WHERE user_id = :uid", {"uid": uid}
    )
    return {
        "input": "结束会话（读完开关即暂停）←并发→ PUT memory_enabled=false，两个操作卡在出事时间点",
        "result": (
            f"结束后 active commit 任务 {int(active)} 条；家长开关现为 {switch_now}"
            + ("（关了仍留下待处理任务）" if int(active) else "（关了就没有待处理任务）")
        ),
        "steps": [
            {"call": "enqueue_commit（explicit_finish，读完开关即暂停）", "status": 200, "code": None},
            {"call": "set_memory_enabled(uid, False)（并发）", "status": 200, "code": None},
        ],
        "db": {
            "memory_commit_jobs active(pending/accepted)": str(int(active)),
            "parent_memory_settings.memory_enabled": str(switch_now),
        },
    }


def scenario_d_f14_1(client: TestClient) -> dict:
    """同类型删除申请并发双提交：改前两行都进库；改后部分唯一索引兜底成 409。"""
    from minna.domains.parent_requests import service as parent_requests_service

    phone = "+8617700138004"
    _, headers = make_account(client, phone)
    real_utcnow = parent_requests_service._utcnow
    barrier = threading.Barrier(2)

    def checked_together():
        try:
            barrier.wait(timeout=10)   # 两边都查完“没有开放申请”后才放行插入
        except threading.BrokenBarrierError:
            pass
        return real_utcnow()

    parent_requests_service._utcnow = checked_together
    try:
        def submit():
            return client.post("/api/v1/requests", json={"request_type": "delete"}, headers=headers)

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = sorted(f.result(timeout=20).status_code for f in
                              [pool.submit(submit) for _ in range(2)])
    finally:
        parent_requests_service._utcnow = real_utcnow

    rows = sql_rows(
        "SELECT status FROM deletion_requests WHERE trigger = 'parent_request' "
        "ORDER BY requested_at, id"
    )
    return {
        "input": "两个并发 POST /api/v1/requests body={\"request_type\": \"delete\"}（同一家长，都查完还没插）",
        "result": f"状态码 {statuses}；库里 {len(rows)} 行",
        "steps": [
            {"call": "POST /requests ×2（并发）", "status": statuses[0], "code": f"两个请求分别返回 {statuses}"},
        ],
        "db": {
            "deletion_requests 行数（trigger=parent_request）": str(len(rows)),
            "各行 status": str([r["status"] for r in rows]),
        },
    }


def scenario_d_f14_2(client: TestClient) -> dict:
    """删除申请受理后到执行前，家长是否还能登录并发消息。"""
    phone = "+8613800138005"
    ops_phone = "+8613900138006"
    uid, headers = make_account(client, phone)
    _, ops_headers = make_account(client, ops_phone, role="ops")
    rid = client.post("/api/v1/requests", json={"request_type": "delete"}, headers=headers).json()["id"]
    mine_before = client.get("/api/v1/requests/me", headers=headers)
    accept = client.post(f"/api/v1/admin/requests/{rid}/accept", headers=ops_headers)
    mine_after = client.get("/api/v1/requests/me", headers=headers)
    plan = client.post(
        "/api/v1/plans",
        json={"session_id": "ses_ev_df142", "title": "睡前抚触", "detail": "三分钟背部抚触",
              "opt_in_confirmed": True},
        headers=headers,
    )
    otp = client.post("/api/v1/auth/sms/verify", json={"phone_e164": phone, "otp_code": "123456"})

    # 对照组：只提交未受理 / 只受理了导出的家长不受影响。
    _, submitted_headers = make_account(client, "+8617700138007")
    client.post("/api/v1/requests", json={"request_type": "delete"}, headers=submitted_headers)
    ctrl_submitted = client.get("/api/v1/plans", headers=submitted_headers)
    _, export_headers = make_account(client, "+8617700138008")
    exp_id = client.post("/api/v1/requests", json={"request_type": "export"}, headers=export_headers).json()["id"]
    client.post(f"/api/v1/admin/requests/{exp_id}/accept", headers=ops_headers)
    ctrl_export = client.get("/api/v1/plans", headers=export_headers)

    user_status = sql_scalar("SELECT status FROM users WHERE id = :uid", {"uid": uid})
    plans = int(sql_scalar("SELECT count(*) FROM action_plans WHERE user_id = :uid", {"uid": uid}))
    otp_code = detail_code(otp)
    return {
        "input": "家长提交删除申请 → 运营受理（accept）→ 家长用旧 token 访问 / 发消息 / 重新验证码登录",
        "result": (
            f"受理前 GET /requests/me={mine_before.status_code}；受理后="
            f"{mine_after.status_code}"
            + (f"（{detail_code(mine_after)}）" if detail_code(mine_after) else "")
            + f"，POST /plans={plan.status_code}"
            + (f"（{detail_code(plan)}）" if detail_code(plan) else "")
            + f"，OTP 登录={otp.status_code}"
            + (f"（{otp_code}）" if otp_code else "（拿到新 token）")
            + f"；对照：只提交未受理 GET /plans={ctrl_submitted.status_code}，只受理导出 GET /plans={ctrl_export.status_code}"
        ),
        "steps": [
            step_of("GET /requests/me（提交后、受理前）", mine_before),
            step_of(f"POST /admin/requests/{rid[:8]}…/accept（ops）", accept),
            step_of("GET /requests/me（受理后）", mine_after),
            step_of("POST /plans（受理后，家长发计划）", plan),
            step_of("POST /auth/sms/verify otp=123456（重新登录）", otp),
            {"call": "对照：只提交未受理 GET /plans", "status": ctrl_submitted.status_code, "code": None},
            {"call": "对照：只受理导出 GET /plans", "status": ctrl_export.status_code, "code": None},
        ],
        "db": {
            "users.status": str(user_status),
            "deletion_requests(该申请).status": str(sql_scalar(
                "SELECT status FROM deletion_requests WHERE id = :rid", {"rid": rid})),
            "action_plans 行数（该家长）": str(plans),
        },
    }


def scenario_c_3(client: TestClient) -> dict:
    """运营执行硬删：二次确认 + 墓碑 + 审计 vs 改前受理即自动清理、无人确认。"""
    from minna.worker import data_purge

    phone = "+8613800138009"
    ops_phone = "+8613900138010"
    uid, headers = make_account(client, phone)
    _, ops_headers = make_account(client, ops_phone, role="ops")
    client.post("/api/v1/plans",
                json={"session_id": "ses_ev_c3", "title": "睡前抚触", "detail": "三分钟背部抚触",
                      "opt_in_confirmed": True},
                headers=headers)
    rid = client.post("/api/v1/requests", json={"request_type": "delete"}, headers=headers).json()["id"]

    def execute(confirm=True):
        return client.post(f"/api/v1/admin/requests/{rid}/execute", json={"confirm": confirm},
                           headers=ops_headers)

    exec_before_accept = execute()
    accept = client.post(f"/api/v1/admin/requests/{rid}/accept", headers=ops_headers)
    beat = data_purge.process_pending_once()
    req_after_beat = sql_scalar("SELECT status FROM deletion_requests WHERE id = :rid", {"rid": rid})
    plans_after_beat = int(sql_scalar(
        "SELECT count(*) FROM action_plans WHERE user_id = :uid", {"uid": uid}))
    refused = execute(confirm=False)
    str_confirm = client.post(f"/api/v1/admin/requests/{rid}/execute", json={"confirm": "true"},
                              headers=ops_headers)
    done = execute()
    old_token = client.get("/api/v1/plans", headers=headers)
    otp = client.post("/api/v1/auth/sms/verify", json={"phone_e164": phone, "otp_code": "123456"})

    user_status = sql_scalar("SELECT status FROM users WHERE id = :uid", {"uid": uid})
    plans_final = int(sql_scalar("SELECT count(*) FROM action_plans WHERE user_id = :uid", {"uid": uid}))
    audits = sql_rows(
        "SELECT action, actor_id, detail FROM audit_logs WHERE action = 'data_purge_completed' "
        "AND target_id = :uid ORDER BY created_at DESC LIMIT 1", {"uid": uid},
    )
    audit_note = "无"
    if audits:
        d = audits[0].get("detail") or {}
        who = audits[0].get("actor_id")
        audit_note = f"action=data_purge_completed actor={str(who)[:12]}… confirmed={d.get('confirmed')}"

    def fmt(res) -> str:
        code = detail_code(res)
        return f"{res.status_code}" + (f"（{code}）" if code else "")

    return {
        "input": "运营 POST /admin/requests/{id}/execute（未受理→受理→confirm=false→confirm=\"true\"→confirm=true）；受理后跑一轮清理任务",
        "result": (
            f"未受理时 execute={fmt(exec_before_accept)}；受理后跑清理任务：申请状态={req_after_beat}、"
            f"计划 {plans_after_beat} 条；confirm=false execute={fmt(refused)}（计划仍 {plans_after_beat} 条）；"
            f"confirm=\"true\" execute={fmt(str_confirm)}；正式 execute={fmt(done)}；"
            f"旧 token GET /plans={fmt(old_token)}；OTP 登录={fmt(otp)}；users.status={user_status}"
        ),
        "steps": [
            step_of("execute（受理前）", exec_before_accept),
            step_of("accept（ops）", accept),
            {"call": "清理任务 process_pending_once()（受理后）", "status": 200,
             "code": f"处理后申请状态={req_after_beat}，计划剩 {plans_after_beat} 条"},
            step_of("execute body={\"confirm\": false}", refused),
            step_of("execute body={\"confirm\": \"true\"}", str_confirm),
            step_of("execute body={\"confirm\": true}", done),
            step_of("旧 token GET /plans", old_token),
            step_of("POST /auth/sms/verify otp=123456", otp),
        ],
        "db": {
            "users.status": str(user_status),
            "action_plans 行数（该家长）": str(plans_final),
            "deletion_requests(该申请).status": str(sql_scalar(
                "SELECT status FROM deletion_requests WHERE id = :rid", {"rid": rid})),
            "audit_logs（硬删审计）": audit_note,
        },
    }


def scenario_d_f22_1(client: TestClient) -> dict:
    """带分隔符的手机号是否被脱敏后才入库。"""
    phone = "+8617700138011"
    _, headers = make_account(client, phone)
    sid = client.post("/api/v1/sessions/admit", json={"mode": "audio_only"}, headers=headers).json()["session_id"]
    utterances = ["回拨 138-1234-5678", "回拨 138 1234 5678", "回拨 +86 138 1234 5678",
                  "回拨+8613812345678", "电话 13812345678。"]
    statuses = [
        client.post(f"/api/v1/sessions/{sid}/messages",
                    json={"role": "parent", "content": u}, headers=headers).status_code
        for u in utterances
    ]
    stored = [r["content"] for r in sql_rows(
        "SELECT content FROM chat_messages WHERE session_id = :sid ORDER BY created_at, id",
        {"sid": sid})]
    leak = sum(1 for s in stored if "138" in s or "139" in s)
    return {
        "input": "POST /sessions/{id}/messages 依次发 5 条：138-1234-5678 / 138␣1234␣5678 / +86␣138␣1234␣5678 / +8613812345678 / 13812345678（假号段）",
        "result": f"HTTP {sorted(set(statuses))}；库里 5 行，其中 {leak} 行仍能看到原号码；逐行见「库里的结果」",
        "steps": [
            {"call": f"POST messages \"{u}\"", "status": st, "code": None}
            for u, st in zip(utterances, statuses)
        ],
        "db": {
            f"chat_messages[{i + 1}]": repr(s) for i, s in enumerate(stored)
        },
    }


def scenario_d_f22_2(client: TestClient) -> dict:
    """长数字学号/订单号是否被误伤；银行卡/澳门号码/带区号号码是否照旧脱敏。"""
    from minna.shared.privacy import redact_pii

    phone = "+8617700138012"
    _, headers = make_account(client, phone)
    sid = client.post("/api/v1/sessions/admit", json={"mode": "audio_only"}, headers=headers).json()["session_id"]
    http_cases = ["孩子学号 20250101，在三年级。", "订单号 123456789012 已付款。", "书单编号 860123456789012，下周到。"]
    statuses = [
        client.post(f"/api/v1/sessions/{sid}/messages",
                    json={"role": "parent", "content": u}, headers=headers).status_code
        for u in http_cases
    ]
    stored = [r["content"] for r in sql_rows(
        "SELECT content FROM chat_messages WHERE session_id = :sid ORDER BY created_at, id",
        {"sid": sid})]
    false_positives = sum(1 for raw, s in zip(http_cases, stored) if s != raw)

    pii_cases = ["卡号 6222020200112233445", "卡号 6222020200112233", "澳门手机 66123456",
                 "澳门固话 28123456", "+853 6123 4567", "85361234567", "香港 +852 9123 4567"]
    pii_out = [redact_pii(u) for u in pii_cases]
    pii_leaks = [u for u, o in zip(pii_cases, pii_out) if "[已脱敏]" not in o]

    db_view = {f"chat_messages[{i + 1}]": repr(s) for i, s in enumerate(stored)}
    db_view["redact_pii 直测（7 例）"] = "；".join(f"「{u}」→「{o}」" for u, o in zip(pii_cases, pii_out))
    return {
        "input": "HTTP：学号 20250101 / 订单号 123456789012 / 书单编号 860123456789012；直测 redact_pii：卡号19位、卡号16位、澳门手机 66123456、澳门固话 28123456、+853 6123 4567、85361234567、香港 +852 9123 4567",
        "result": (
            f"HTTP {sorted(set(statuses))}；学号/订单号被误伤 {false_positives}/3 条（≠原文）；"
            f"redact_pii 漏脱敏 {len(pii_leaks)}/{len(pii_cases)} 条：{pii_leaks or '无'}"
        ),
        "steps": [
            {"call": f"POST messages \"{u}\"", "status": st, "code": None}
            for u, st in zip(http_cases, statuses)
        ] + [
            {"call": f"redact_pii(\"{u}\")", "status": 200, "code": f"→ \"{o}\""}
            for u, o in zip(pii_cases, pii_out)
        ],
        "db": db_view,
    }


def scenario_d_f22_3(client: TestClient) -> dict:
    """put_memory 的 facts/summary 是否先脱敏再落 session_memory。"""
    from minna.domains.session_center import service as center

    phone = "+8617700138013"
    _, headers = make_account(client, phone)
    sid = client.post("/api/v1/sessions/admit", json={"mode": "audio_only"}, headers=headers).json()["session_id"]
    facts = {
        "core_issue": "回拨 13812345678",
        "key_facts": ["电话 138-1234-5678", "孩子5岁"],
        "slots": {"child_age": "5岁", "relation_context": "妈妈 13912345678"},
        "turn_count": 3,
    }
    center.put_memory(session_id=sid, stage="stage_4_advice", facts=facts, summary="家长留下手机号 13812345678")
    row = sql_rows(
        "SELECT facts, summary FROM session_memory WHERE session_id = :sid", {"sid": sid}
    )
    stored_facts = row[0]["facts"] if row else None
    stored_summary = row[0]["summary"] if row else None
    raw_leak = "13812345678" in json.dumps(stored_facts, ensure_ascii=False) or \
        "13812345678" in (stored_summary or "")
    turn = (stored_facts or {}).get("turn_count") if isinstance(stored_facts, dict) else None
    non_pii = (stored_facts or {}).get("key_facts") if isinstance(stored_facts, dict) else None
    return {
        "input": "center.put_memory(facts={core_issue:\"回拨 13812345678\", key_facts:[\"电话 138-1234-5678\",\"孩子5岁\"], slots:{…\"妈妈 13912345678\"}, turn_count:3}, summary=\"家长留下手机号 13812345678\")（假号段）",
        "result": (
            f"session_memory 落库{'含原号码（未脱敏）' if raw_leak else '已脱敏（无原号码）'}；"
            f"非隐私值 key_facts={json.dumps(non_pii, ensure_ascii=False)}；"
            f"数字值 turn_count={turn}；summary=\"{stored_summary}\""
        ),
        "steps": [
            {"call": "POST /sessions/admit", "status": 200, "code": None},
            {"call": "put_memory(嵌套 facts + summary)", "status": 200, "code": "直接服务调用（brain 同款入口）"},
        ],
        "db": {
            "session_memory.facts": json.dumps(stored_facts, ensure_ascii=False, sort_keys=True),
            "session_memory.summary": str(stored_summary),
        },
    }


SCENARIOS = {
    "D-F11-5": scenario_d_f11_5,
    "D-F11-1": scenario_d_f11_1,
    "D-F11-4": scenario_d_f11_4,
    "D-F14-1": scenario_d_f14_1,
    "D-F14-2": scenario_d_f14_2,
    "C-3": scenario_c_3,
    "D-F22-1": scenario_d_f22_1,
    "D-F22-2": scenario_d_f22_2,
    "D-F22-3": scenario_d_f22_3,
}


def reset_inproc_state() -> None:
    """对齐 conftest 的 reset_state：进程内状态在每个场景之间归零。"""
    try:
        from minna.shared.store import default_store

        default_store.reset()
    except Exception:  # noqa: BLE001
        pass
    try:
        from minna.shared import login_throttle

        login_throttle.reset_attempts()
    except Exception:  # noqa: BLE001
        pass
    try:
        from minna.brain import context_assembler
        from minna.brain import state_machine as sm

        context_assembler.reset_all()
        sm.reset_all()
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    ap.add_argument("--keys", default="", help="逗号分隔的场景键（如 C-3,D-F22-1）；缺省跑全部 9 个")
    args = ap.parse_args()
    wanted = [k for k in SCENARIOS if not args.keys or k in args.keys.split(",")]

    print(f"# capture side={SIDE} start={datetime.now(timezone.utc).isoformat()}", file=sys.stderr)
    out: dict[str, Any] = {
        "side": SIDE,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "code_sha": code_tree_sha(),
        "database": EVIDENCE_DB,
        "keys": {},
    }
    for key in wanted:
        fn = SCENARIOS[key]
        wipe()
        reset_inproc_state()
        print(f"# scenario {key} ...", file=sys.stderr)
        try:
            with TestClient(create_app()) as client:
                out["keys"][key] = fn(client)
        except Exception as exc:  # noqa: BLE001 — 单场景失败不拖垮整批
            import traceback

            out["keys"][key] = {
                "input": key,
                "result": f"场景执行失败：{type(exc).__name__}: {exc}",
                "steps": [],
                "db": {},
                "traceback": traceback.format_exc(limit=6),
            }
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2, default=str)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
