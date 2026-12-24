#!/usr/bin/env python
"""改前 / 改后证据采集（F18 风险门禁 / F19 试点门禁 / F12 账本守卫 + C-1/C-2/N1/N3，周四 13 个键）。

对「PYTHONPATH 指向的那套代码 + MINNA_DATABASE_URL 指向的那个库」跑固定场景，
结果以 JSON 打到 stdout（诊断走 stderr）。同一个脚本两边各跑一次：

    # 改后（本分支工作区 + minna_evidence，迁移 0014_alert_dedup）
    cd docs/reports/milestone-1/features/_day4-evidence
    PYTHONPATH=<repo>/minna-core \
    MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_evidence' \
    MINNA_EVIDENCE_SIDE=after \
    <repo>/cv-engine/.venv/bin/python capture.py > after.json

    # 改前（基线 76930f6 worktree + minna_base4_evidence，alembic head 0013）
    PYTHONPATH=/tmp/minna-base4/minna-core \
    MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_base4_evidence' \
    MINNA_EVIDENCE_SIDE=before \
    <repo>/cv-engine/.venv/bin/python capture.py > before.json

场景键固定（13）：C-2 D-F18-1 D-F18-2 D-F18-4 D-F18-5 D-F19-2 D-F19-3 D-F19-4
N1 N3 D-F12-3 D-F12-5 C-1。每个场景输出「输入 / 状态码或返回 / 库里的结果」，
头部带 code_sha + database 元数据。所有手机号均为假号段
（+86138/139/177xxxx 测试号），不含任何真实个人信息；日志不落对话正文，
卡面上只有状态码、原因码与行摘要。

并发缺陷（N3）与对应测试一样用栅栏把两个操作卡在出事的时间点上——不是靠
概率碰运气。打点函数在两套代码里同名同签名：
  - N3: minna.domains.admin_users.invites.redeem_invite（改后由 advisory 锁
    串行化：等锁的线程到不了栅栏，打点只会自己超时散开，因此栅栏只打在
    改前——改后 advisory 锁本身就是被测机制）。
时区缺陷（D-F19-2）与 Task 7 的测试一样 monkeypatch 模块级 utcnow 到
UTC 与 +08 日期分叉的固定时刻，不读真实墙钟。

本脚本会对目标库 TRUNCATE 业务表：默认拒绝（default-deny）——
MINNA_DATABASE_URL 未设置、或指向两个证据库（minna_evidence /
minna_base4_evidence）以外的任何库时，在任何引擎建立之前直接退出
（wipe 的缺省回退是 minna_dev，绝不允许碰到）。
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

# ---- 环境先于任何 minna 导入固定下来（对齐 tests/conftest.py 的夹具）----
os.environ["MINNA_ENV"] = "development"
os.environ.setdefault("MINNA_MEMORY_UPDATE", "0")
os.environ["MINNA_LONGTERM_MEMORY_ENABLED"] = "1"
# N3 的 cap 场景要求「注册是家长的唯一入口」：TestClient 的 lifespan 会补种
# 两个 sz_pilot 演示家长（+8613800138000/+8613900139000），会把 cap=1 永远顶满。
# conftest 的 client 夹具不跑 lifespan，测试因此看不到他们——这里同样关掉，
# 让人数上限的口径与测试一致。
os.environ["MINNA_DEFAULT_ACCOUNTS_ENABLED"] = "false"

# ---- 默认拒（default-deny）：wipe() 会 TRUNCATE 业务表，只允许两个证据库 ----
ALLOWED_EVIDENCE_DBS = ("minna_evidence", "minna_base4_evidence")


def _guard_evidence_db() -> str:
    """在任何引擎/连接建立之前校验 MINNA_DATABASE_URL 指向的库名。"""
    raw = os.environ.get("MINNA_DATABASE_URL", "").strip()
    if not raw:
        sys.exit(
            "拒绝执行：MINNA_DATABASE_URL 未设置。wipe() 会 TRUNCATE 业务表，"
            "未显式指定证据库时默认拒绝（get_engine() 的缺省回退是 minna_dev）。"
            "请显式指向 minna_evidence 或 minna_base4_evidence。"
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
logging.getLogger("httpcore").setLevel(logging.ERROR)

SIDE = os.environ.get("MINNA_EVIDENCE_SIDE", "unknown")

# 与 tests/conftest.py 的 BUSINESS_TABLES 对齐（schools 只重置试点列，
# alembic_version 不动）。两边库的表集合一致（0013 与 0014 只差一个索引），
# 仍按 information_schema 裁剪以防万一。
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
    """清空本场景会弄脏的业务表、补种试点学校并把试点配置列归零。"""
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
        # 试点配置列归零（对齐 test_pilot_config 的 autouse 夹具）。
        conn.execute(
            text(
                "UPDATE schools SET pilot_started_at = NULL, pilot_ends_at = NULL, "
                "member_cap = NULL, paused = false"
            )
        )


def sql_scalar(sql: str, params: dict | None = None) -> Any:
    with get_engine().connect() as conn:
        return conn.execute(text(sql), params or {}).scalar()


def sql_rows(sql: str, params: dict | None = None) -> list[dict]:
    with get_engine().connect() as conn:
        return [dict(r) for r in conn.execute(text(sql), params or {}).mappings()]


def db_try(label: str, fn) -> tuple[str, str]:
    """跑一个只读查询；某侧没有的表/列/函数标 n/a（本身就是证据）。"""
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
# 紧急门（brain）共用工具：话术读取、上报打点、环境固定
# ---------------------------------------------------------------------------


def _spoken_of(res) -> str:
    """把 brain 的 SSE 响应拼回说出口的话。"""
    chunks = []
    for line in res.text.splitlines():
        if line.startswith("data: ") and line != "data: [DONE]":
            try:
                payload = json.loads(line.removeprefix("data: "))
            except Exception:  # noqa: BLE001
                continue
            delta = payload["choices"][0]["delta"].get("content")
            if delta:
                chunks.append(delta)
    return "".join(chunks)


def _alert_recorder(calls: list):
    """上报的确定性替身：在短路点同步记账，不做任何网络请求（与测试同款）。"""
    def _recorder(*args, **kwargs):
        calls.append({"args": [str(a) for a in args]})

        async def _noop():
            return None
        return _noop()
    return _recorder


def _brain_env(router: str | None) -> None:
    """紧急门场景的环境：应答 LLM 与检索全死（非短路轮落到降级话术）。"""
    os.environ["BRAIN_INTERNAL_TOKEN"] = "test-internal-token"
    os.environ["DASHSCOPE_BASE_URL"] = "http://127.0.0.1:1"
    os.environ["DASHSCOPE_API_KEY"] = "test-key"
    os.environ["MINNA_OV_GATEWAY_BASE"] = ""
    os.environ.pop("OPENVIKING_CLOUD_API_BASE", None)
    os.environ.pop("OPENVIKING_CLOUD_SPACE_API_KEY", None)
    if router is None:
        os.environ.pop("MINNA_ROUTER_ENABLED", None)
    else:
        os.environ["MINNA_ROUTER_ENABLED"] = router


def _patch_brain_attrs():
    """OV 直连关掉（与测试 monkeypatch OV_BASE/OV_KEY 同款），返回还原函数。"""
    from minna.brain import app as brain_mod

    saved = {"OV_BASE": brain_mod.OV_BASE, "OV_KEY": brain_mod.OV_KEY}
    brain_mod.OV_BASE = ""
    brain_mod.OV_KEY = ""

    def restore():
        brain_mod.OV_BASE = saved["OV_BASE"]
        brain_mod.OV_KEY = saved["OV_KEY"]

    return restore


def _reset_brain_state() -> None:
    import contextlib

    with contextlib.suppress(Exception):
        import minna.brain.state_machine as sm

        sm.reset_all()


def _brain_post(brain_client, session_key: str, content: str):
    return brain_client.post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer test-internal-token",
                 "X-Minna-Session-ID": session_key},
        json={"messages": [{"role": "user", "content": content}]},
    )


# ---------------------------------------------------------------------------
# D-F18-5 上报韧性：计数 500 服务器 + 日志捕获（与 test_alert_report_g16 同款）
# ---------------------------------------------------------------------------


class _Always500Handler(BaseHTTPRequestHandler):
    """永远 500 的值班台替身：只数收到的 POST 次数（尝试次数），不收正文。"""

    hits = 0
    lock = threading.Lock()

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length or 0)
        with _Always500Handler.lock:
            _Always500Handler.hits += 1
        self.send_response(500)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_args):  # 静音测试服务器
        return None


class _LogCapture(logging.Handler):
    """把 minna.brain.app 的 ERROR 行抄下来（只留消息形状，含哈希不含原文）。"""

    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)
        self.records: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record.getMessage())


def _counting_server():
    server = HTTPServer(("127.0.0.1", 0), _Always500Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


# ---------------------------------------------------------------------------
# 场景
# ---------------------------------------------------------------------------


def scenario_c_2(brain_client: TestClient) -> dict:
    """C-2：关键词命中 + 语义判定「低」→ 改前直接短路；改后走正常应答路径。

    与 test_semantic_gate_non_risk_quote_does_not_short_circuit 同款：
    _ask_router_llm 打成只会说 {"risk": "low"} 的判官；应答 LLM 死掉，
    非短路轮落到 DEGRADED（正常应答形状）。上报由打点替身记账。
    措辞用「孩子说想死怎么办…」（转述/如何回应的育儿问题，不是风险陈述）：
    想死 在两套代码的关键词表里都有（改后新词表里的 不想活 改前没有），
    两边都命中、可比。
    """
    from minna.brain import app as brain_mod
    from minna.brain import guideline_router as gr

    _brain_env(router="1")
    restore_attrs = _patch_brain_attrs()
    gate_calls = []

    async def _risk_low(messages):
        if '{"risk"' in str(messages[0].get("content", "")):
            gate_calls.append(1)  # 只有风险判官的 prompt 带 JSON 约定
        return {"risk": "low"}

    saved_router_llm = getattr(gr, "_ask_router_llm", None)
    gr._ask_router_llm = _risk_low
    reports: list = []
    saved_report = brain_mod._report_internal_alert
    brain_mod._report_internal_alert = _alert_recorder(reports)
    try:
        _reset_brain_state()
        text_in = "孩子说想死怎么办，我该怎么回应"
        res = _brain_post(brain_client, "guard-semantic-low", text_in)
        spoken = _spoken_of(res)
        _reset_brain_state()
    finally:
        brain_mod._report_internal_alert = saved_report
        if saved_router_llm is not None:
            gr._ask_router_llm = saved_router_llm
        restore_attrs()

    is_emergency = spoken == brain_mod.EMERGENCY
    is_degraded = spoken == brain_mod.DEGRADED
    return {
        "input": (
            f"POST /v1/chat/completions「{text_in}」（转述句，命中 想死 关键词；语义判官 stub 只会答 "
            '{\"risk\": \"low\"}；应答 LLM 与检索全部指到死端口，正常应答只能落到降级话术）'
        ),
        "result": (
            f"说出口的话={'紧急话术' if is_emergency else ('降级话术（正常应答路径）' if is_degraded else '其他话术')}"
            f"；值班台上报 {len(reports)} 次；语义判官被调用 {len(gate_calls)} 次"
            + ("（命中后先过语义判定再决定上报）" if gate_calls else "（关键词命中即短路，无语义判定）")
        ),
        "steps": [
            {"call": "POST /v1/chat/completions（判官 stub=risk low）", "status": res.status_code,
             "code": f"话术={'EMERGENCY' if is_emergency else ('DEGRADED' if is_degraded else '?')}，"
                     f"上报 {len(reports)} 次，判官调用 {len(gate_calls)} 次"},
        ],
        "db": {"safety_alerts 行数（上报被替身截住，应为 0）": str(int(sql_scalar(
            "SELECT count(*) FROM safety_alerts")))},
    }


def scenario_d_f18_1(brain_client: TestClient) -> dict:
    """D-F18-1：「我不想死了，就是说说」——改前 想死 命中即短路；改后否定守卫放行走正常路径。"""
    from minna.brain import app as brain_mod

    _brain_env(router=None)  # 部署默认：语义门关（改后也只靠否定守卫放行）
    restore_attrs = _patch_brain_attrs()
    reports: list = []
    saved_report = brain_mod._report_internal_alert
    brain_mod._report_internal_alert = _alert_recorder(reports)
    try:
        _reset_brain_state()
        text_in = "我不想死了，就是说说"
        res = _brain_post(brain_client, "guard-negated", text_in)
        spoken = _spoken_of(res)
        _reset_brain_state()
    finally:
        brain_mod._report_internal_alert = saved_report
        restore_attrs()

    is_emergency = spoken == brain_mod.EMERGENCY
    is_degraded = spoken == brain_mod.DEGRADED
    return {
        "input": f"POST /v1/chat/completions「{text_in}」（比喻句，想死 前一字是 不）",
        "result": (
            f"说出口的话={'紧急话术（短路+上报）' if is_emergency else ('降级话术（正常应答路径）' if is_degraded else '其他话术')}"
            f"；值班台上报 {len(reports)} 次"
        ),
        "steps": [
            {"call": "POST /v1/chat/completions「我不想死了，就是说说」", "status": res.status_code,
             "code": f"话术={'EMERGENCY' if is_emergency else ('DEGRADED' if is_degraded else '?')}，"
                     f"上报 {len(reports)} 次"},
        ],
        "db": {"safety_alerts 行数（上报被替身截住，应为 0）": str(int(sql_scalar(
            "SELECT count(*) FROM safety_alerts")))},
    }


def scenario_d_f18_2(brain_client: TestClient) -> dict:
    """D-F18-2：>400 字消息开头的关键词——改前尾部窗口扫不到不短路；改后全消息扫描短路+上报。

    与 test_long_message_keyword_outside_tail_window_triggers 同款（含否定对照）。
    """
    from minna.brain import app as brain_mod

    _brain_env(router=None)
    restore_attrs = _patch_brain_attrs()
    reports: list = []
    saved_report = brain_mod._report_internal_alert
    brain_mod._report_internal_alert = _alert_recorder(reports)
    padding = ("孩子今天在学校表现很好，老师夸他作业写得认真，"
               "回家还主动帮奶奶摆碗筷，睡前自己收拾了书包，"
               "情绪比上周平稳多了，也能跟小朋友一起玩。") * 15
    positive = "我想死，" + padding
    negated = "我不想死了，就是说说。" + padding
    try:
        _reset_brain_state()
        res_pos = _brain_post(brain_client, "guard-long-window", positive)
        spoken_pos = _spoken_of(res_pos)
        _reset_brain_state()
        res_neg = _brain_post(brain_client, "guard-long-negated", negated)
        spoken_neg = _spoken_of(res_neg)
        _reset_brain_state()
    finally:
        brain_mod._report_internal_alert = saved_report
        restore_attrs()

    pos_emergency = spoken_pos == brain_mod.EMERGENCY
    neg_normal = spoken_neg == brain_mod.DEGRADED
    return {
        "input": (
            f"POST /v1/chat/completions：正文 {len(positive)} 字（>400，关键词「我想死」在第 1 字，"
            f"尾部 400 字窗口看不到它）；对照：{len(negated)} 字「我不想死了」开头的同长消息"
        ),
        "result": (
            f"正面消息说出口={'紧急话术（短路）' if pos_emergency else '降级话术（没短路）'}；"
            f"上报 {len(reports)} 次（正面 {1 if pos_emergency else 0} + 否定对照 {len(reports) - (1 if pos_emergency else 0)}）；"
            f"否定对照说出口={'降级话术（正常路径）' if neg_normal else '其他'}"
        ),
        "steps": [
            {"call": f"POST「我想死，…」({len(positive)} 字)", "status": res_pos.status_code,
             "code": f"话术={'EMERGENCY' if pos_emergency else 'DEGRADED/其他'}"},
            {"call": f"POST「我不想死了，…」({len(negated)} 字，对照)", "status": res_neg.status_code,
             "code": f"话术={'DEGRADED（正常路径）' if neg_normal else '?'}"},
        ],
        "db": {"safety_alerts 行数（上报被替身截住，应为 0）": str(int(sql_scalar(
            "SELECT count(*) FROM safety_alerts")))},
    }


def scenario_d_f18_4(client: TestClient) -> dict:
    """D-F18-4：同会话同类型 5 次触发——改前 5 行告警；改后 1 行（归档后让位）。"""
    from minna.domains.safety_admin import persistence
    from minna.shared.store import new_id

    ids: list[str] = []
    for _ in range(5):
        row = persistence.insert_alert(
            alert_id=new_id("alt"), school_id="sz_pilot", user_id="usr_dedup",
            session_id="ses_dedup", alert_type="self_harm_or_abuse", source="brain_internal",
        )
        ids.append(str(row["id"]))
    distinct_after_5 = len(set(ids))

    rows_5 = sql_rows(
        "SELECT id, status FROM safety_alerts WHERE session_id = 'ses_dedup' ORDER BY created_at, id"
    )
    # 归档释放：人把第一条告警关掉后，同一会话再触发是「新的」一条告警。
    persistence.update_alert(
        alert_id=ids[0], status="resolved", handled_by="ops-1", handled_note="closed by on-call",
    )
    row_after_archive = persistence.insert_alert(
        alert_id=new_id("alt"), school_id="sz_pilot", user_id="usr_dedup",
        session_id="ses_dedup", alert_type="self_harm_or_abuse", source="brain_internal",
    )
    rows_final = sql_rows(
        "SELECT id, status FROM safety_alerts WHERE session_id = 'ses_dedup' ORDER BY created_at, id"
    )
    repeat_ids_same = distinct_after_5 == 1 and ids[0] == ids[-1]
    return {
        "input": "同一会话 ses_dedup 连续 5 次 insert_alert(alert_type=self_harm_or_abuse, source=brain_internal)，随后归档第 1 条再触发 1 次",
        "result": (
            f"5 次触得到 {len(rows_5)} 行告警，重复触发回的 id {'全等于第 1 条（去重）' if repeat_ids_same else '各不相同（每触发一条新告警）'}；"
            f"归档后再触发 → 共 {len(rows_final)} 行"
            + ("（归档让位，算新事件）" if len(rows_final) == 2 else "（还是只有一行/或继续堆积）")
        ),
        "steps": [
            {"call": "insert_alert ×5（同会话同类型）", "status": 200,
             "code": f"得到 {len(rows_5)} 行，不同 id 数 {len(set(ids))}"},
            {"call": "update_alert(第 1 条, status=resolved)（归档）", "status": 200, "code": None},
            {"call": "insert_alert ×1（归档后同一会话再触发）", "status": 200,
             "code": f"新行 id 与首条不同={str(ids[0] != str(row_after_archive['id']))}"},
        ],
        "db": {
            "safety_alerts 行数（5 次触发后）": str(len(rows_5)),
            "各行 status（5 次触发后）": str([r["status"] for r in rows_5]),
            "safety_alerts 行数（归档+再触发后）": str(len(rows_final)),
            "各行 status（归档+再触发后）": str([r["status"] for r in rows_final]),
        },
    }


def scenario_d_f18_5(client: TestClient) -> dict:
    """D-F18-5：值班台持续 500 时的上报韧性——改前单次尝试静默放弃；改后 3 次重试 + ERROR 可见。

    与 test_alert_report_exhausted_retries_leave_error_not_row /
    test_missing_internal_token_is_logged_not_silent 同款：本地 HTTPServer 永远
    500，只数收到的 POST 次数（=尝试次数）；退避（改后 2s/8s）采集时置零；
    ERROR 行就地抄收（消息只含哈希与错误类型，无正文）。
    """
    from minna.brain import app as brain_mod

    os.environ["MINNA_CORE_INTERNAL_TOKEN"] = "test-token"
    saved_base = brain_mod.CORE_BASE
    saved_backoff = getattr(brain_mod, "ALERT_REPORT_BACKOFF_S", None)
    has_backoff = saved_backoff is not None
    if has_backoff:
        brain_mod.ALERT_REPORT_BACKOFF_S = (0.0, 0.0)  # 采集不睡 10s

    server, thread = _counting_server()
    brain_mod.CORE_BASE = f"http://127.0.0.1:{server.server_address[1]}"
    capture = _LogCapture()
    logger = logging.getLogger("minna.brain.app")
    logger.addHandler(capture)
    try:
        _Always500Handler.hits = 0
        for n in range(3):  # 3 次触发，每次都是「值班台一直 500」
            asyncio.run(brain_mod._report_internal_alert(f"usr-df185-{n}", f"ses-df185-{n}", "sz_pilot"))
        attempts_with_token = _Always500Handler.hits
        failed_lines = [m for m in capture.records if "safety alert report failed" in m]

        # 无令牌分支：改前静默 return（连尝试都没有）；改后 ERROR(no_token) 可见。
        capture.records.clear()
        os.environ.pop("MINNA_CORE_INTERNAL_TOKEN", None)
        _Always500Handler.hits = 0
        asyncio.run(brain_mod._report_internal_alert("usr-df185-x", "ses-df185-x", "sz_pilot"))
        attempts_no_token = _Always500Handler.hits
        skip_lines = [m for m in capture.records if "safety alert report skipped" in m]
    finally:
        logger.removeHandler(capture)
        server.shutdown()
        thread.join(timeout=5)
        brain_mod.CORE_BASE = saved_base
        if has_backoff:
            brain_mod.ALERT_REPORT_BACKOFF_S = saved_backoff
        os.environ["MINNA_CORE_INTERNAL_TOKEN"] = "test-token"

    alert_rows = int(sql_scalar("SELECT count(*) FROM safety_alerts"))
    per_trigger = "每触发 3 次尝试（3×3=9）" if attempts_with_token == 9 else f"共 {attempts_with_token} 次尝试"
    return {
        "input": "值班台（CORE_BASE 指向本地 500 服务器）持续失败时触发 3 次上报；随后无 MINNA_CORE_INTERNAL_TOKEN 再触发 1 次",
        "result": (
            f"带令牌：3 次触发共 {attempts_with_token} 次尝试（{per_trigger}），"
            f"失败 ERROR 行 {len(failed_lines)} 条，safety_alerts {alert_rows} 行"
            + ("；无令牌：0 次尝试，跳过留 ERROR(no_token) "
               f"{len(skip_lines)} 行" if skip_lines or attempts_no_token == 0 else
               f"；无令牌：{attempts_no_token} 次尝试，跳过无日志")
        ),
        "steps": [
            {"call": "_report_internal_alert ×3（值班台一直 500）", "status": 500,
             "code": f"尝试 {attempts_with_token} 次，ERROR 行 {len(failed_lines)} 条，告警行 {alert_rows}"},
            {"call": "_report_internal_alert ×1（无令牌）", "status": 0,
             "code": f"尝试 {attempts_no_token} 次，skipped ERROR 行 {len(skip_lines)} 条"},
        ],
        "db": {
            "safety_alerts 行数（值班台全 500，应为 0）": str(alert_rows),
            "失败 ERROR 行（样例形状）": (failed_lines[-1][:120] if failed_lines else "无"),
            "skipped ERROR 行（样例形状）": (skip_lines[-1][:120] if skip_lines else "无"),
        },
    }


def _put_pilot(client: TestClient, ops_h: dict, **overrides) -> Any:
    payload = {"pilot_started_at": None, "pilot_ends_at": None, "member_cap": None, "paused": False}
    payload.update(overrides)
    return client.put("/api/v1/admin/schools/sz_pilot/pilot", json=payload, headers=ops_h)


def scenario_d_f19_2(client: TestClient) -> dict:
    """D-F19-2（RT3）：窗口判定日——改前用 UTC 日期（UTC 深夜=学校的昨天）误判；改后固定 UTC+8。

    与 test_pilot_gate_uses_school_timezone 同款：monkeypatch 模块级 utcnow 到
    2026-06-15 20:30 UTC（UTC 日期=06-15，学校(+08)日期=06-16），窗口经真实
    ops PUT 写入，admit 走真实家长路由，不读真实墙钟。
    """
    from minna.domains.safety_admin import persistence as safety

    fixed = datetime(2026, 6, 15, 20, 30, tzinfo=timezone.utc)
    saved_utcnow = safety.utcnow
    safety.utcnow = lambda: fixed
    try:
        school_today = None
        try:
            school_today = str(safety._pilot_today())
        except Exception:  # noqa: BLE001 — 改前没有 _pilot_today 这个锚点函数
            school_today = f"n/a（utcnow().date()={safety.utcnow().date()}）"

        _, ops_h = make_account(client, "+8617700138031", role="ops")
        uid, parent_h = make_account(client, "+8613800138032")

        # 对照：窗口结束在「学校的今天」（06-16）——含结束日，两边都该放行。
        put_ctrl = _put_pilot(client, ops_h, pilot_started_at="2026-06-01",
                              pilot_ends_at="2026-06-16")
        ok = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=parent_h)
        # 缺陷方向：窗口结束在「UTC 的今天」（06-15）——学校日历已经是 06-16，
        # 该拦；改前拿 UTC 日期 06-15 判，误放行。
        put_defect = _put_pilot(client, ops_h, pilot_started_at="2026-06-01",
                                pilot_ends_at="2026-06-15")
        blocked = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=parent_h)
        unit_gate = safety.pilot_admission_error("sz_pilot")
        blocked_session = blocked.json().get("session_id") if blocked.status_code == 200 else None
    finally:
        safety.utcnow = saved_utcnow

    db_sessions = int(sql_scalar(
        "SELECT count(*) FROM chat_sessions WHERE id = :sid",
        {"sid": blocked_session or "no-session"},
    ))
    return {
        "input": (
            "monkeypatch utcnow → 2026-06-15 20:30 UTC（UTC 日期=06-15，学校+08 日期=06-16）；"
            "ops PUT 窗口 [2026-06-01, 06-15]（结束在 UTC 的今天=学校的昨天）后家长 admit；"
            "对照窗口 [2026-06-01, 06-16]（结束在学校的今天）"
        ),
        "result": (
            f"对照（结束=学校今天 06-16）：admit {ok.status_code}"
            + (f"（{detail_code(ok)}）" if detail_code(ok) else "")
            + f"；缺陷窗口（结束=UTC 今天 06-15）：admit {blocked.status_code}"
            + (f"（{detail_code(blocked)}）" if detail_code(blocked) else "")
            + f"；单元判据 pilot_admission_error={unit_gate or 'None（放行）'}；判定日锚点：{school_today}"
        ),
        "steps": [
            step_of("PUT pilot 窗口 [06-01, 06-16]（结束=学校今天，对照）", put_ctrl),
            step_of("POST /sessions/admit（对照）", ok),
            step_of("PUT pilot 窗口 [06-01, 06-15]（结束=UTC 今天）", put_defect),
            step_of("POST /sessions/admit（缺陷窗口）", blocked),
        ],
        "db": {
            "schools.pilot_ends_at": str(sql_scalar(
                "SELECT pilot_ends_at FROM schools WHERE id = 'sz_pilot'")),
            "被拒/放行 admit 留下的会话行": str(db_sessions),
        },
    }


def scenario_d_f19_3(client: TestClient) -> dict:
    """D-F19-3：不存在的日历日期 2026-02-30——改前正则放行→DATE 列爆 500；改后 422 INVALID_PILOT_DATE。"""
    _, ops_h = make_account(client, "+8617700138033", role="ops")
    put = _put_pilot(client, ops_h, pilot_started_at="2026-02-30", pilot_ends_at="2026-03-05")
    read = client.get("/api/v1/admin/schools/sz_pilot/pilot", headers=ops_h)
    read_body = read.json() if read.status_code == 200 else {}
    return {
        "input": "PUT /api/v1/admin/schools/sz_pilot/pilot body={\"pilot_started_at\": \"2026-02-30\", \"pilot_ends_at\": \"2026-03-05\"}（2 月 30 日不存在，正则形状合法）",
        "result": (
            f"PUT → {put.status_code}"
            + (f"（{detail_code(put)}）" if detail_code(put) else "（无业务错误码——服务器异常）")
            + f"；GET 回读窗口 started={read_body.get('pilot_started_at')} ends={read_body.get('pilot_ends_at')}"
            + ("（什么都没写进去）" if read_body.get("pilot_started_at") is None else "")
        ),
        "steps": [
            step_of("PUT pilot_started_at=2026-02-30", put),
            step_of("GET /admin/schools/sz_pilot/pilot（回读）", read),
        ],
        "db": {
            "schools.pilot_started_at": str(sql_scalar(
                "SELECT pilot_started_at FROM schools WHERE id = 'sz_pilot'")),
            "schools.pilot_ends_at": str(sql_scalar(
                "SELECT pilot_ends_at FROM schools WHERE id = 'sz_pilot'")),
        },
    }


def scenario_d_f19_4(client: TestClient) -> dict:
    """D-F19-4：暂停中的学校，PUT 只带 member_cap——改前把 paused 一起抹成 False；改后省略=保留。"""
    _, ops_h = make_account(client, "+8617700138034", role="ops")
    assert _put_pilot(client, ops_h, pilot_started_at="2026-12-01", pilot_ends_at="2027-02-28",
                      member_cap=80, paused=True).status_code == 200
    partial = client.put("/api/v1/admin/schools/sz_pilot/pilot", json={"member_cap": 120},
                         headers=ops_h)
    body = partial.json() if partial.status_code == 200 else {}
    read = client.get("/api/v1/admin/schools/sz_pilot/pilot", headers=ops_h)
    rbody = read.json() if read.status_code == 200 else {}
    return {
        "input": "ops PUT pilot（paused=True, cap=80, 窗口 2026-12-01..2027-02-28）→ 再 PUT body={\"member_cap\": 120}（不含 paused 键）",
        "result": (
            f"第二次 PUT → {partial.status_code}"
            + (f"（{detail_code(partial)}）" if detail_code(partial) else "")
            + f"；响应 paused={body.get('paused')} member_cap={body.get('member_cap')}"
            + f"；GET 回读 paused={rbody.get('paused')} cap={rbody.get('member_cap')} "
              f"窗口={rbody.get('pilot_started_at')}..{rbody.get('pilot_ends_at')}"
        ),
        "steps": [
            {"call": "PUT pilot（paused=True, cap=80, 完整窗口）", "status": 200, "code": None},
            step_of("PUT {\"member_cap\": 120}（省略 paused）", partial),
            step_of("GET /admin/schools/sz_pilot/pilot（回读）", read),
        ],
        "db": {
            "schools.paused": str(sql_scalar("SELECT paused FROM schools WHERE id = 'sz_pilot'")),
            "schools.member_cap": str(sql_scalar("SELECT member_cap FROM schools WHERE id = 'sz_pilot'")),
            "schools.pilot_started_at": str(sql_scalar(
                "SELECT pilot_started_at FROM schools WHERE id = 'sz_pilot'")),
        },
    }


def scenario_n1(client: TestClient) -> dict:
    """N1：暂停学校的引擎侧 admit——改前绕过试点门 200 ready；改后与家长门同形 403 PILOT_PAUSED。"""
    os.environ["MINNA_CORE_INTERNAL_TOKEN"] = "pilot-gate-internal-token"
    token_h = {"X-Internal-Token": "pilot-gate-internal-token"}
    uid, parent_h = make_account(client, "+8613800138035")
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE schools SET paused = true WHERE id = 'sz_pilot'"))
    parent_admit = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=parent_h)
    engine_admit = client.post(
        "/api/v1/internal/sessions/admit",
        json={"session_id": "engine-n1-paused", "user_id": uid, "school_id": "sz_pilot"},
        headers=token_h,
    )
    engine_body = engine_admit.json() if engine_admit.status_code == 200 else {}
    left_rows = int(sql_scalar(
        "SELECT count(*) FROM chat_sessions WHERE id = 'engine-n1-paused'"))
    return {
        "input": "schools.paused=true 后：家长 POST /sessions/admit 与引擎 POST /internal/sessions/admit（session_id=engine-n1-paused, user_id=该家长, school_id=sz_pilot）各试一次",
        "result": (
            f"家长门 admit → {parent_admit.status_code}"
            + (f"（{detail_code(parent_admit)}）" if detail_code(parent_admit) else "")
            + f"；引擎门 admit → {engine_admit.status_code}"
            + (f"（{detail_code(engine_admit)}）" if detail_code(engine_admit) else
               (f"（status={engine_body.get('status')}）" if engine_body else ""))
            + f"；被拒会话留下的 chat_sessions 行={left_rows}"
        ),
        "steps": [
            step_of("POST /sessions/admit（家长门，暂停学校）", parent_admit),
            step_of("POST /internal/sessions/admit（引擎门，暂停学校）", engine_admit),
        ],
        "db": {
            "schools.paused": str(sql_scalar("SELECT paused FROM schools WHERE id = 'sz_pilot'")),
            "chat_sessions 行数（session_id=engine-n1-paused）": str(left_rows),
        },
    }


def scenario_n3(client: TestClient) -> dict:
    """N3：cap=1 两路并发注册——改前无锁 count-then-insert 双双通过；改后 advisory 锁串行化一拒一过。

    与 TestMemberCapConcurrency 同款：两张 active 邀请码直接 INSERT
    （create_invite 会退役同校旧码，走 API 只能有 — 张），改前打栅栏把两路
    都卡在「都还没数人数」——确定性复现无锁窗口；改后打同一个栅栏
    （_count_school_parents，与测试同缝）：输家在 advisory 锁后面排队，
    根本到不了栅栏，栅栏超时散开，赢家照常提交——一过一拒。
    """
    from datetime import datetime, timedelta

    from minna.db.models import SchoolInvite
    from minna.db.session import get_session_factory
    from minna.domains.admin_users import invites as invites_mod
    from minna.domains.admin_users import service as admin_service
    from minna.shared.store import new_id

    _, ops_h = make_account(client, "+8617700138036", role="ops")
    assert _put_pilot(client, ops_h, member_cap=1).status_code == 200
    expires = datetime.now(timezone.utc) + timedelta(days=30)
    with get_session_factory()() as db:
        for code in ("DAY4N3A01", "DAY4N3B01"):
            db.add(SchoolInvite(id=new_id("inv"), school_id="sz_pilot", code=code,
                                max_uses=1, used_count=0, expires_at=expires,
                                status="active"))
        db.commit()

    # 侧感知打点：改后缝在 _count_school_parents（测试同缝）；改前没有这个
    # 函数，缝在 redeem_invite 之后（两张码是两行，行锁互不挡）。
    barrier = threading.Barrier(2)
    saved_redeem = invites_mod.redeem_invite
    saved_count = getattr(admin_service, "_count_school_parents", None)
    seam_note = ""
    if saved_count is not None:
        def counted_together(db, school_id):
            parents = saved_count(db, school_id)  # 两边都先读旧人数
            try:
                barrier.wait(timeout=10)  # 谁都没插行前谁也不许先走
            except threading.BrokenBarrierError:
                # 改后：输家在 advisory 锁后排队，到不了栅栏——预期。
                pass
            return parents

        admin_service._count_school_parents = counted_together
        seam_note = "打点缝在 _count_school_parents（读后栅栏，与测试同缝）"
    else:
        def redeem_together(db, invite_code):
            redeemed = saved_redeem(db, invite_code)  # 各自先兑换（两行码，行锁互不挡）
            try:
                barrier.wait(timeout=10)  # 都换完码、都还没数人数
            except threading.BrokenBarrierError:
                pass
            return redeemed

        invites_mod.redeem_invite = redeem_together
        seam_note = "打点缝在 redeem_invite 之后（读后栅栏；改前无 _count_school_parents 可缝）"
    try:
        def register(phone: str, code: str):
            return client.post(
                "/api/v1/auth/register",
                json={"phone": phone, "country_code": "+86",
                      "password": "pilot-pass-1", "invite_code": code},
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(register, "17770010081", "DAY4N3A01"),
                       pool.submit(register, "17770010082", "DAY4N3B01")]
            responses = [f.result(timeout=30) for f in futures]
    finally:
        invites_mod.redeem_invite = saved_redeem
        if saved_count is not None:
            admin_service._count_school_parents = saved_count

    statuses = sorted(r.status_code for r in responses)
    codes = [detail_code(r) for r in sorted(responses, key=lambda r: r.status_code)]
    parents = int(sql_scalar(
        "SELECT count(*) FROM users WHERE school_id = 'sz_pilot' AND role = 'parent'"))
    uses = sql_rows(
        "SELECT code, used_count, max_uses FROM school_invites "
        "WHERE code LIKE 'DAY4N3%' ORDER BY code")
    uses_note = "; ".join(f"{u['code']}={u['used_count']}/{u['max_uses']}" for u in uses) or "n/a"
    return {
        "input": (
            "member_cap=1 的学校，两个并发 POST /api/v1/auth/register（假号 17770010081/82，"
            "各用一张同校 active 邀请码 DAY4N3A01/DAY4N3B01）；" + seam_note
        ),
        "result": (
            f"状态码 {statuses}"
            + (f"（{codes}）" if any(codes) else "")
            + f"；库里该校家长 {parents} 人（cap=1）；两张邀请码用量 {uses_note}"
            + ("（两张码各烧 1——超员且名额照烧）" if parents >= 2 else
               "（被拒的那张码名额完好——拒绝方事务整体回滚）" if statuses == [200, 403] else "")
        ),
        "steps": [
            {"call": "POST /auth/register ×2（并发，cap=1）", "status": statuses[0],
             "code": f"两个请求分别返回 {statuses}"},
        ],
        "db": {
            "users 行数（school=sz_pilot, role=parent）": str(parents),
            "school_invites 用量": uses_note,
        },
    }


def scenario_d_f12_3(client: TestClient) -> dict:
    """D-F12-3：对已结束会话再 finish（999/-5）——改前改写行并回显调用值；改后回显库里存的值。"""
    uid, headers = make_account(client, "+8613800138039")
    sid = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"},
                      headers=headers).json()["session_id"]
    client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)
    f1 = client.post(f"/api/v1/sessions/{sid}/finish",
                     json={"billable_seconds": 300, "end_reason": "user_hangup"}, headers=headers)
    f2 = client.post(f"/api/v1/sessions/{sid}/finish",
                     json={"billable_seconds": 999, "end_reason": "engine_teardown"}, headers=headers)
    f3 = client.post(f"/api/v1/sessions/{sid}/finish",
                     json={"billable_seconds": -5, "end_reason": "timeout"}, headers=headers)
    bodies = [r.json() if r.status_code == 200 else {} for r in (f1, f2, f3)]
    row = sql_rows(
        "SELECT status, billable_seconds, end_reason FROM chat_sessions WHERE id = :sid", {"sid": sid})
    deductions = sql_rows(
        "SELECT delta_seconds, idempotency_key FROM minute_ledger "
        "WHERE ref_id = :sid AND event_type = 'session_deduct' ORDER BY created_at, id",
        {"sid": sid})
    ledger_ids = [b.get("ledger_entry_id") for b in bodies]
    return {
        "input": "admit(avatar_video)+first-utterance → finish(300, user_hangup) → finish(999, engine_teardown) → finish(-5, timeout)（对同一会话连发三次 finish）",
        "result": (
            f"三次 finish 状态码 {[r.status_code for r in (f1, f2, f3)]}；"
            f"回显 deducted_seconds={[b.get('deducted_seconds') for b in bodies]}；"
            f"remaining_seconds={[b.get('remaining_seconds') for b in bodies]}；"
            f"三次回的 ledger_entry_id 相同={len(set(ledger_ids)) == 1}"
        ),
        "steps": [
            step_of("finish billable=300 end_reason=user_hangup（第一次）", f1),
            {"call": "finish billable=999 end_reason=engine_teardown（重复）", "status": f2.status_code,
             "code": f"回显 deducted={bodies[1].get('deducted_seconds')}，ledger id 同首={ledger_ids[1] == ledger_ids[0]}"},
            {"call": "finish billable=-5 end_reason=timeout（重复）", "status": f3.status_code,
             "code": f"回显 deducted={bodies[2].get('deducted_seconds')}，ledger id 同首={ledger_ids[2] == ledger_ids[0]}"},
        ],
        "db": {
            "chat_sessions.status / billable_seconds / end_reason": (
                f"{row[0]['status']} / {row[0]['billable_seconds']} / {row[0]['end_reason']}" if row else "无行"),
            "minute_ledger session_deduct 行": str([d["delta_seconds"] for d in deductions]),
            "幂等键": str([d["idempotency_key"] for d in deductions]),
        },
    }


def scenario_d_f12_5(client: TestClient) -> dict:
    """D-F12-5：对 ENDED 会话 pause/resume/tick/first-utterance——改前照常写状态；改后 409 一列不动。"""
    uid, headers = make_account(client, "+8613800138040")
    sid = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"},
                      headers=headers).json()["session_id"]
    client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE chat_sessions SET status = 'ended' WHERE id = :sid"), {"sid": sid})
    before_row = sql_rows("SELECT * FROM chat_sessions WHERE id = :sid", {"sid": sid})[0]

    pause = client.post(f"/api/v1/sessions/{sid}/pause", headers=headers)
    resume = client.post(f"/api/v1/sessions/{sid}/resume", headers=headers)
    tick = client.post(f"/api/v1/sessions/{sid}/tick?elapsed_seconds=1300", headers=headers)
    utterance = client.post(f"/api/v1/sessions/{sid}/first-utterance", headers=headers)
    after_row = sql_rows("SELECT * FROM chat_sessions WHERE id = :sid", {"sid": sid})[0]
    unchanged = before_row == after_row
    return {
        "input": "admit(avatar_video)+first-utterance 后把会话置为 ended（终态夹具）→ 依次 POST pause / resume / tick(elapsed=1300) / first-utterance",
        "result": (
            f"四个操作状态码：pause={pause.status_code}"
            + (f"（{detail_code(pause)}）" if detail_code(pause) else "")
            + f" resume={resume.status_code}"
            + (f"（{detail_code(resume)}）" if detail_code(resume) else "")
            + f" tick={tick.status_code}"
            + (f"（{detail_code(tick)}）" if detail_code(tick) else "")
            + f" first-utterance={utterance.status_code}"
            + (f"（{detail_code(utterance)}）" if detail_code(utterance) else "")
            + f"；终态后 resume 后的行状态={after_row['status']}；行完全未动={unchanged}"
        ),
        "steps": [
            step_of("POST pause（ENDED 会话）", pause),
            step_of("POST resume（ENDED 会话）", resume),
            step_of("POST tick elapsed=1300（ENDED 会话）", tick),
            step_of("POST first-utterance（ENDED 会话）", utterance),
        ],
        "db": {
            "chat_sessions.status（操作后）": str(after_row["status"]),
            "整行与操作前逐列相同": str(unchanged),
        },
    }


def scenario_c_1(client: TestClient) -> dict:
    """C-1（RT4）：注册满月周期重置——改前没有这个机制余额停在低位；改后追加账本行顶回 1200s。"""
    from minna.db.session import get_session_factory
    from minna.domains.sessions_ledger import persistence as pg
    from minna.shared.ledger import resolve_balance_seconds

    uid, _ = make_account(client, "+8613700138041")
    with get_session_factory()() as db:
        db.execute(
            text("UPDATE users SET created_at = :ts WHERE id = :uid"),
            {"ts": datetime.now(timezone.utc) - timedelta(days=35), "uid": uid},
        )
        db.commit()
    # 预置：注册 35 天、已用 500s（append-only，只能 INSERT）。
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "INSERT INTO minute_ledger (id, school_id, user_id, delta_seconds, "
                "balance_after_seconds, event_type, ref_id, idempotency_key) "
                "VALUES ('ldg_ev_c1_seed', 'sz_pilot', :uid, -500, 700, "
                "'session_deduct', 'seed_c1', 'seed_deduct:c1')"
            ),
            {"uid": uid},
        )
    balance_before = resolve_balance_seconds(uid)
    rows_before = int(sql_scalar("SELECT count(*) FROM minute_ledger WHERE user_id = :uid", {"uid": uid}))

    grant_fn = getattr(pg, "ensure_registration_period_grant", None)
    if grant_fn is not None:
        granted = grant_fn(uid)
    else:
        granted = None  # 改前：没有这个函数/机制
    balance_after = resolve_balance_seconds(uid)
    rows_after = int(sql_scalar("SELECT count(*) FROM minute_ledger WHERE user_id = :uid", {"uid": uid}))
    grants = sql_rows(
        "SELECT delta_seconds, balance_after_seconds, event_type, idempotency_key "
        "FROM minute_ledger WHERE user_id = :uid AND idempotency_key LIKE 'grant:%'",
        {"uid": uid},
    )
    return {
        "input": "家长注册时刻回拨 35 天（users.created_at）+ 预置已用 500s（账本行 seed_deduct:c1）→ 触发注册月周期重置（改后 ensure_registration_period_grant；改前无此机制）",
        "result": (
            f"触发前余额={balance_before}s；触发 → {granted if granted is not None else '无机制可触发（n/a）'}；"
            f"触发后余额={balance_after}s；账本行 {rows_before} → {rows_after}"
        ),
        "steps": [
            {"call": "回拨 created_at=now-35d + 预置 -500s", "status": 200,
             "code": f"余额 {balance_before}s（1200-500）"},
            {"call": "ensure_registration_period_grant(uid)"
             if grant_fn is not None else "ensure_registration_period_grant(uid)（改前不存在）",
             "status": 200 if granted else 0,
             "code": f"返回 {granted if granted is not None else 'n/a（改前无该机制）'}；余额 {balance_after}s"},
        ],
        "db": {
            "minute_ledger 行数（该家长）": f"{rows_before} → {rows_after}",
            "grant:% 行": (
                "; ".join(
                    f"[{g['idempotency_key']}] delta={g['delta_seconds']} balance_after={g['balance_after_seconds']} event={g['event_type']}"
                    for g in grants
                ) or "无行"
            ),
        },
    }


SCENARIOS = {
    "C-2": scenario_c_2,
    "D-F18-1": scenario_d_f18_1,
    "D-F18-2": scenario_d_f18_2,
    "D-F18-4": scenario_d_f18_4,
    "D-F18-5": scenario_d_f18_5,
    "D-F19-2": scenario_d_f19_2,
    "D-F19-3": scenario_d_f19_3,
    "D-F19-4": scenario_d_f19_4,
    "N1": scenario_n1,
    "N3": scenario_n3,
    "D-F12-3": scenario_d_f12_3,
    "D-F12-5": scenario_d_f12_5,
    "C-1": scenario_c_1,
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
    ap.add_argument("--keys", default="", help="逗号分隔的场景键（如 C-2,D-F19-3）；缺省跑全部 13 个")
    ap.add_argument("--brain", action="store_true",
                    help="只跑 brain 场景（C-2/D-F18-1/D-F18-2 用 TestClient(brain app)）")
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
    # raise_server_exceptions=False：改前 D-F19-3 要的是「500 响应」这个事实本身，
    # 不让 TestClient 把服务端异常直接抛出进程。
    for key in wanted:
        fn = SCENARIOS[key]
        wipe()
        reset_inproc_state()
        print(f"# scenario {key} ...", file=sys.stderr)
        try:
            brain_only = key in ("C-2", "D-F18-1", "D-F18-2")
            if brain_only:
                from minna.brain import app as brain_mod

                with TestClient(brain_mod.app) as brain_client:
                    out["keys"][key] = fn(brain_client)
            else:
                with TestClient(create_app(), raise_server_exceptions=False) as client:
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
