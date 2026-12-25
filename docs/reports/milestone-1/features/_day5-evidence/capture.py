#!/usr/bin/env python
"""改前 / 改后证据采集（周五批 F25/F26/前后测/F24，7 个键）。

对「PYTHONPATH 指向的那套代码 + MINNA_DATABASE_URL 指向的那个库」跑固定场景，
结果以 JSON 打到 stdout（诊断走 stderr）。同一个脚本两边各跑一次：

    # 改后（本分支工作区 + minna_evidence，迁移 0016_survey_updated_at）
    cd docs/reports/milestone-1/features/_day5-evidence
    PYTHONPATH=<repo>/minna-core \
    MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_evidence' \
    MINNA_EVIDENCE_SIDE=after \
    <repo>/cv-engine/.venv/bin/python capture.py > after.json

    # 改前（基线 6440dfb worktree /tmp/day5-base + minna_base5_evidence，
    # 该库 alembic head 停在基线自己的 0015_users_nickname）
    PYTHONPATH=/tmp/day5-base/minna-core \
    MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_base5_evidence' \
    MINNA_EVIDENCE_SIDE=before \
    <repo>/cv-engine/.venv/bin/python capture.py > before.json

场景键固定（7）：D-F25-1 reviewer empty-export D-PRE-1 D-PRE-3 D-F26-4 D-F24-1。
每个场景输出「输入 / 状态码或返回 / 库里的结果」，头部带 code_sha + database 元数据。
所有手机号均为假号段（+86138/139/177xxxx 测试号），不含任何真实个人信息；
卡面只有状态码、原因码与行摘要，日志不落对话正文。

时区/频控场景（D-PRE-1/D-PRE-3）与对应测试一样 monkeypatch 模块级
``service._utcnow`` 到固定时刻（两边代码都有这个缝），不读真实墙钟。
D-F24-1 是 subprocess 级：对「本脚本 import 的那套代码树」里的演练脚本
跑 ``--restore-from <损坏文件>``，与 tests/scripts/test_backup_drill.py 同款
（PG14 环境经 env 传入；损坏文件是脚本自造的垃圾字节，用完即删）。

本脚本会对目标库 TRUNCATE 业务表：默认拒绝（default-deny）——
MINNA_DATABASE_URL 未设置、或指向两个证据库（minna_evidence /
minna_base5_evidence）以外的任何库时，在任何引擎建立之前直接退出
（wipe 的缺省回退是 minna_dev，绝不允许碰到）。
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from typing import Any

# ---- 环境先于任何 minna 导入固定下来（对齐 tests/conftest.py 的夹具）----
os.environ["MINNA_ENV"] = "development"
os.environ.setdefault("MINNA_MEMORY_UPDATE", "0")
os.environ["MINNA_LONGTERM_MEMORY_ENABLED"] = "1"
# 对齐 day-4：TestClient 的 lifespan 会补种两个 sz_pilot 演示家长，会把
# 人数/汇总口径搅浑；conftest 的 client 夹具不跑 lifespan，这里同样关掉。
os.environ["MINNA_DEFAULT_ACCOUNTS_ENABLED"] = "false"

# ---- 默认拒（default-deny）：wipe() 会 TRUNCATE 业务表，只允许两个证据库 ----
ALLOWED_EVIDENCE_DBS = ("minna_evidence", "minna_base5_evidence")


def _guard_evidence_db() -> str:
    """在任何引擎/连接建立之前校验 MINNA_DATABASE_URL 指向的库名。"""
    raw = os.environ.get("MINNA_DATABASE_URL", "").strip()
    if not raw:
        sys.exit(
            "拒绝执行：MINNA_DATABASE_URL 未设置。wipe() 会 TRUNCATE 业务表，"
            "未显式指定证据库时默认拒绝（get_engine() 的缺省回退是 minna_dev）。"
            "请显式指向 minna_evidence 或 minna_base5_evidence。"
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

# 与 tests/conftest.py 的 BUSINESS_TABLES 对齐（schools 只补种/归零试点列，
# alembic_version 不动）。仍按 information_schema 裁剪以防万一。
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


# ---- 账号播种（复制 day-4 capture.py seed_account 的最小形态）-------------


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
# 场景
# ---------------------------------------------------------------------------


def scenario_d_f25_1(client: TestClient) -> dict:
    """D-F25-1：校名带表格公式（=HYPERLINK…）与负号开头——改前原样落盘
    （Excel 打开即执行）；改后每格过 escape_csv_cell，落盘带 `'` 中和前缀。

    与 test_csv_escapes_formula_leading_chars 同款（同一对校名、同一断言）。"""
    from minna.domains.survey_eval import service

    with get_engine().begin() as conn:
        conn.execute(
            text("UPDATE schools SET name = :n WHERE id = :sid"),
            {"n": '=HYPERLINK("http://evil.example")', "sid": "sz_pilot"},
        )
        conn.execute(
            text("UPDATE schools SET name = :n WHERE id = :sid"),
            {"n": "-负数开头也要转义", "sid": "mo_pilot"},
        )
    _, ops_h = make_account(client, "+8617700138051", role="ops")

    res = client.get("/api/v1/admin/eval-data/export", headers=ops_h)
    rows: dict[str, list[str]] = {}
    parse_ok = True
    if res.status_code == 200:
        try:
            rows = {r[0]: r for r in csv.reader(io.StringIO(res.text))}
        except Exception:  # noqa: BLE001
            parse_ok = False
    sz_cell = rows.get("sz_pilot", ["<缺行>"])[1] if rows.get("sz_pilot") else "<缺行>"
    mo_cell = rows.get("mo_pilot", ["<缺行>"])[1] if rows.get("mo_pilot") else "<缺行>"
    escaped = sz_cell.startswith("'") and mo_cell.startswith("'")
    return {
        "input": (
            'ops GET /api/v1/admin/eval-data/export；库里 sz_pilot 校名='
            '=HYPERLINK("http://evil.example")、mo_pilot 校名=-负数开头也要转义'
            "（表格会把这两种开头当公式执行）"
        ),
        "result": (
            f"导出 {res.status_code}；sz_pilot 校名单元格={sz_cell}；"
            f"mo_pilot 校名单元格={mo_cell}"
            + ("——两格都带 ' 中和前缀（公式不可执行）" if escaped
               else "——原样落盘（表格打开即按公式执行）")
            + ("" if parse_ok else "；响应不是合法 CSV")
        ),
        "steps": [
            {"call": "UPDATE schools SET name='=HYPERLINK(...)' / '-负数开头也要转义'",
             "status": 200, "code": None},
            step_of("GET /admin/eval-data/export（ops）", res),
        ],
        "db": {
            "audit_logs（eval_data_export）": str(sql_rows(
                "SELECT detail FROM audit_logs WHERE action = 'eval_data_export'")),
        },
    }


def scenario_reviewer(client: TestClient) -> dict:
    """reviewer：三角色矩阵（RF1）——改前 eval 面仅运营（reviewer 403）；
    改后 OPS+REVIEWER 双角色（reviewer 200），家长保持 403、ops 保持 200。

    与 test_reviewer_can_read_eval_summary_and_export 同款三角色探针。"""
    _, ops_h = make_account(client, "+8617700138052", role="ops")
    _, reviewer_h = make_account(client, "+8617700138053", role="reviewer")
    _, parent_h = make_account(client, "+8613800138054")

    probes = []
    for who, h in (("ops", ops_h), ("reviewer", reviewer_h), ("parent", parent_h)):
        r_sum = client.get("/api/v1/admin/eval-data", headers=h)
        r_exp = client.get("/api/v1/admin/eval-data/export", headers=h)
        probes.append({
            "role": who,
            "summary": r_sum.status_code,
            "export": r_exp.status_code,
            "summary_code": detail_code(r_sum),
            "export_code": detail_code(r_exp),
        })
    by_role = {p["role"]: p for p in probes}
    return {
        "input": (
            "三个账号各带令牌 GET /api/v1/admin/eval-data 与 /export 各一次"
            "（ops=运营、reviewer=审核员、parent=家长；导出前无任何业务数据）"
        ),
        "result": (
            f"ops：summary={by_role['ops']['summary']} export={by_role['ops']['export']}；"
            f"reviewer：summary={by_role['reviewer']['summary']}"
            f"（{by_role['reviewer']['summary_code']}）"
            f" export={by_role['reviewer']['export']}"
            f"（{by_role['reviewer']['export_code']}）；"
            f"parent：summary={by_role['parent']['summary']}"
            f"（{by_role['parent']['summary_code']}）"
            f" export={by_role['parent']['export']}"
            f"（{by_role['parent']['export_code']}）"
            + ("——审核员放行、家长照拦（RF1 双角色）"
               if by_role["reviewer"]["summary"] == 200 and by_role["parent"]["summary"] == 403
               else "——评估面仅运营（审核员被拦）")
        ),
        "steps": [
            {"call": "GET /admin/eval-data（ops）", "status": by_role["ops"]["summary"], "code": None},
            {"call": "GET /admin/eval-data（reviewer）", "status": by_role["reviewer"]["summary"],
             "code": by_role["reviewer"]["summary_code"]},
            {"call": "GET /admin/eval-data/export（reviewer）", "status": by_role["reviewer"]["export"],
             "code": by_role["reviewer"]["export_code"]},
            {"call": "GET /admin/eval-data（parent）", "status": by_role["parent"]["summary"],
             "code": by_role["parent"]["summary_code"]},
        ],
        "db": {},
    }


def scenario_empty_export(client: TestClient) -> dict:
    """empty-export：「学校都在但零活动」与「schools 表被清空」两种空可区分
    ——前者每校一行全 0；后者仅表头 + 审计 school_count=0。

    与 test_export_empty_school_list 同款（含 in-body DELETE FROM schools 的
    superuser replica 会话——本机 Apple 就是超级用户）。行为两边一致：
    这是 Task 1A 新补的行为钉（改前行为本已正确，测试此前不存在）。"""
    from minna.domains.survey_eval import service  # noqa: F401 — 两侧都有该模块

    _, ops_h = make_account(client, "+8617700138055", role="ops")

    res1 = client.get("/api/v1/admin/eval-data/export", headers=ops_h)
    rows1 = list(csv.reader(io.StringIO(res1.text))) if res1.status_code == 200 else []
    zero_rows = [
        r for r in rows1[1:] if r[2:] == ["0", "0", "0", "0", "0"]
    ] if rows1 else []

    # in-body DELETE FROM schools（users 仍引用学校；replica 会话绕开 FK，
    # 会话级设置、提交前复位——与测试同款，仅测试/证据库可这么做）。
    with get_engine().connect() as conn:
        conn.execute(text("SET session_replication_role = replica"))
        conn.execute(text("DELETE FROM schools"))
        conn.execute(text("SET session_replication_role = DEFAULT"))
        conn.commit()

    res2 = client.get("/api/v1/admin/eval-data/export", headers=ops_h)
    lines2 = res2.text.strip().splitlines() if res2.status_code == 200 else []
    audits = sql_rows(
        "SELECT detail FROM audit_logs WHERE action = 'eval_data_export' ORDER BY created_at")
    last_audit = audits[-1]["detail"] if audits else {}
    header_only = len(lines2) == 1 and last_audit.get("school_count") == 0
    return {
        "input": (
            "ops GET /admin/eval-data/export 两次：第一次两所试点学校都在、零业务活动；"
            "第二次之前会话内 DELETE FROM schools（replica 绕 FK，测试同款）"
        ),
        "result": (
            f"第一次 {res1.status_code}：{len(rows1)} 行（表头+{len(rows1) - 1 if rows1 else 0} 校），"
            f"全 0 行 {len(zero_rows)} 行；"
            f"第二次 {res2.status_code}：{len(lines2)} 行（仅表头）"
            f"，审计 school_count={last_audit.get('school_count')}"
            + ("——两种空可区分（行为钉，两边一致）" if header_only else "")
        ),
        "steps": [
            step_of("GET /admin/eval-data/export（学校在、零活动）", res1),
            {"call": "DELETE FROM schools（replica 会话）", "status": 200, "code": None},
            step_of("GET /admin/eval-data/export（schools 已空）", res2),
        ],
        "db": {
            "schools 行数": str(sql_scalar("SELECT count(*) FROM schools")),
            "audit_logs（eval_data_export）逐条 school_count": str(
                [a["detail"].get("school_count") for a in audits]),
        },
    }


def scenario_d_pre_1(client: TestClient) -> dict:
    """D-PRE-1：问卷窗四日边界 + 生产「今天」锚点（RF2/KI-23）。

    服务层四边界经 ``today=`` 注入缝（两边签名一致）锚点无关地钉死：
    起/止当日 in_window、前/后一日拦——两边结果相同（语义未变）。
    HTTP 签发半边把模块级 ``service._utcnow`` 冻在 2026-06-16 17:00 UTC
    （+8 校历已是 06-17、裸 UTC 还是 06-16）：窗口「今天开始」时
    改前按 UTC 日期误判 403（窗开了却关着），改后按 +8 判 200。
    与 test_survey_window_day_boundaries 同款。"""
    from minna.domains.survey_eval import service

    with get_engine().begin() as conn:
        conn.execute(
            text("UPDATE schools SET pilot_started_at = :s, pilot_ends_at = :e WHERE id = 'sz_pilot'"),
            {"s": "2026-06-16", "e": "2026-06-30"},
        )
    b_start = service.survey_window("sz_pilot", today=date(2026, 6, 16))["in_window"]
    b_end = service.survey_window("sz_pilot", today=date(2026, 6, 30))["in_window"]
    b_before = service.survey_window("sz_pilot", today=date(2026, 6, 15))["in_window"]
    b_after = service.survey_window("sz_pilot", today=date(2026, 7, 1))["in_window"]

    _, parent_h = make_account(client, "+8613800138056")

    # 窗口在 +8 的未来（裸 UTC 也未必）——两边都应 403。
    future = service._utcnow().date() + timedelta(days=8)
    with get_engine().begin() as conn:
        conn.execute(
            text("UPDATE schools SET pilot_started_at = :s, pilot_ends_at = :e WHERE id = 'sz_pilot'"),
            {"s": str(future), "e": str(future + timedelta(days=1))},
        )
    res_future = client.post("/api/v1/survey/code", json={"kind": "pre"}, headers=parent_h)

    # KI-23：冻结 17:00 UTC，窗口「+8 的今天」开始——改前误关、改后正开。
    frozen = datetime(2026, 6, 16, 17, 0, 0, tzinfo=timezone.utc)
    saved_utcnow = service._utcnow
    service._utcnow = lambda: frozen
    try:
        school_today = (frozen + timedelta(hours=8)).date()  # 2026-06-17
        with get_engine().begin() as conn:
            conn.execute(
                text("UPDATE schools SET pilot_started_at = :s, pilot_ends_at = :e WHERE id = 'sz_pilot'"),
                {"s": str(school_today), "e": str(school_today + timedelta(days=7))},
            )
        res_frozen = client.post("/api/v1/survey/code", json={"kind": "pre"}, headers=parent_h)
    finally:
        service._utcnow = saved_utcnow

    anchor = None
    try:
        anchor = str(service._survey_today())
    except Exception:  # noqa: BLE001 — 改前没有该锚点函数
        anchor = "n/a（改前无 _survey_today，锚点=_utcnow().date() 裸 UTC）"
    return {
        "input": (
            "①服务层 survey_window(today=…) 四探针：窗 [06-16, 06-30]，today=06-16/06-30/"
            "06-15/07-01；②冻结 service._utcnow=2026-06-16 17:00 UTC（+8 校历=06-17），"
            "窗口 [06-17, 06-24]（+8 的今天开始）后家长 POST /survey/code"
        ),
        "result": (
            f"四边界（today= 缝，锚点无关）：起日={b_start} 止日={b_end} "
            f"前一日={b_before} 后一日={b_after}；"
            f"未来窗签发={res_future.status_code}（{detail_code(res_future)}）；"
            f"冻结 17:00 UTC「今天开始」窗签发={res_frozen.status_code}"
            + (f"（{detail_code(res_frozen)}）" if detail_code(res_frozen) else "（拿到参与码）")
            + f"；判定日锚点={anchor}"
            + ("——改前裸 UTC 误关、改后 +8 正开" if res_frozen.status_code == 200
               else "——裸 UTC 日期落后校历一天，窗开了却 403")
        ),
        "steps": [
            {"call": "survey_window(today=06-16/06-30/06-15/07-01)", "status": 200,
             "code": f"in_window={[b_start, b_end, b_before, b_after]}"},
            step_of("POST /survey/code（未来窗，对照）", res_future),
            {"call": "POST /survey/code（冻结 17:00 UTC，窗=+8 今天开始）",
             "status": res_frozen.status_code, "code": detail_code(res_frozen)},
        ],
        "db": {
            "survey_participations 行数": str(sql_scalar("SELECT count(*) FROM survey_participations")),
        },
    }


def scenario_d_pre_3(client: TestClient) -> dict:
    """D-PRE-3：重生成频控 + 真实审计（RF5）。

    与 test_regenerate_rate_limited_and_audited_truthfully 同款冻结钟：
    t0 首发（两边都 200；审计 regenerated 改前恒 False=指纹、改后如实 False）；
    t0+5s 同 kind 重发——改后 429 REGEN_RATE_LIMITED 且不写审计；
    改前无冷却，200 出新码，审计仍记 regenerated=False（第二次明明是重生成——谎报）；
    t0+31s 冷却过后重发——改后 200 且审计 regenerated=True。跨 kind 不互相冷却。"""
    from minna.domains.survey_eval import service

    t0 = datetime(2026, 6, 16, 9, 0, 0, tzinfo=timezone.utc)
    saved_utcnow = service._utcnow
    service._utcnow = lambda: t0
    school_today = (t0 + timedelta(hours=8)).date()
    with get_engine().begin() as conn:
        conn.execute(
            text("UPDATE schools SET pilot_started_at = :s, pilot_ends_at = :e WHERE id = 'sz_pilot'"),
            {"s": str(school_today - timedelta(days=1)), "e": str(school_today + timedelta(days=1))},
        )
    _, parent_h = make_account(client, "+8613800138057")

    def _audits() -> list[dict]:
        return sql_rows(
            "SELECT detail FROM audit_logs WHERE action = 'survey_code_issued' ORDER BY created_at")

    first = client.post("/api/v1/survey/code", json={"kind": "pre"}, headers=parent_h)
    audits_1 = _audits()

    service._utcnow = lambda: t0 + timedelta(seconds=5)
    again = client.post("/api/v1/survey/code", json={"kind": "pre"}, headers=parent_h)
    audits_2 = _audits()

    other = client.post("/api/v1/survey/code", json={"kind": "post"}, headers=parent_h)

    service._utcnow = lambda: t0 + timedelta(seconds=31)
    later = client.post("/api/v1/survey/code", json={"kind": "pre"}, headers=parent_h)
    audits_final = _audits()
    service._utcnow = saved_utcnow

    first_code = first.json().get("code") if first.status_code == 200 else None
    later_code = later.json().get("code") if later.status_code == 200 else None
    regen_flags = [a["detail"].get("regenerated") for a in audits_final]
    truthful = (
        audits_final[-1]["detail"].get("regenerated") is True
        and audits_final[0]["detail"].get("regenerated") is False
    ) if audits_final else False
    return {
        "input": (
            "冻结 service._utcnow：t0 首发 pre → t0+5s 再发 pre（冷却窗内）→ 发 post"
            "（跨 kind 对照）→ t0+31s 再发 pre（冷却过后）；每步后读 survey_code_issued 审计"
        ),
        "result": (
            f"首发={first.status_code}（审计 regenerated={audits_1[-1]['detail'].get('regenerated') if audits_1 else '?'}）；"
            f"t0+5s 再发={again.status_code}"
            + (f"（{detail_code(again)}）" if detail_code(again) else f"（新码 {bool(again.json().get('code'))}）")
            + f"，审计行 {len(audits_2)} 条；"
            f"post（跨 kind）={other.status_code}；"
            f"t0+31s 再发={later.status_code}，新码≠首发码={str(first_code != later_code)}"
            + f"，审计行共 {len(audits_final)} 条、regenerated 序列={regen_flags}"
            + ("——冷却挡住连点、审计如实记「重生成」"
               if again.status_code == 429 and truthful else
               "——无冷却照常出新码、审计把重生成谎报成首发" if again.status_code == 200 else "")
        ),
        "steps": [
            {"call": "POST /survey/code kind=pre（t0 首发）", "status": first.status_code,
             "code": f"regenerated={audits_1[-1]['detail'].get('regenerated') if audits_1 else '?'}"},
            {"call": "POST /survey/code kind=pre（t0+5s，冷却窗内）", "status": again.status_code,
             "code": detail_code(again)},
            {"call": "POST /survey/code kind=post（跨 kind）", "status": other.status_code,
             "code": None},
            {"call": "POST /survey/code kind=pre（t0+31s，冷却过后）", "status": later.status_code,
             "code": f"regenerated={audits_final[-1]['detail'].get('regenerated') if audits_final else '?'}"},
        ],
        "db": {
            "survey_participations 行数（该家长，UPSERT）": str(sql_scalar(
                "SELECT count(*) FROM survey_participations")),
            "audit_logs（survey_code_issued）regenerated 序列": str(regen_flags),
        },
    }


def scenario_d_f26_4(client: TestClient) -> dict:
    """D-F26-4：运营整数旋钮上限（RF4）——阈值/人数上限 10^9 改前照单全收
    （能写进库， summary 页跟着出怪数）；改后 422 INVALID_THRESHOLD /
    INVALID_MEMBER_CAP；恰 100000 两边都接受（边界含）。

    与 test_threshold_upper_bound / test_member_cap_upper_bound 同款。"""
    _, ops_h = make_account(client, "+8617700138058", role="ops")

    thr_huge = client.patch(
        "/api/v1/admin/schools/sz_pilot/alert-threshold",
        json={"alert_threshold": 10**9}, headers=ops_h)
    cap_huge = client.put(
        "/api/v1/admin/schools/sz_pilot/pilot",
        json={"member_cap": 10**9}, headers=ops_h)
    thr_ok = client.patch(
        "/api/v1/admin/schools/sz_pilot/alert-threshold",
        json={"alert_threshold": 100000}, headers=ops_h)
    cap_ok = client.put(
        "/api/v1/admin/schools/sz_pilot/pilot",
        json={"member_cap": 100000}, headers=ops_h)
    stored_thr = sql_scalar("SELECT alert_threshold FROM schools WHERE id = 'sz_pilot'")
    stored_cap = sql_scalar("SELECT member_cap FROM schools WHERE id = 'sz_pilot'")
    return {
        "input": (
            "ops PATCH alert-threshold=1000000000 → PUT pilot member_cap=1000000000 → "
            "PATCH alert-threshold=100000 → PUT pilot member_cap=100000（恰上限）"
        ),
        "result": (
            f"阈值 10^9 → {thr_huge.status_code}（{detail_code(thr_huge)}）；"
            f"人数上限 10^9 → {cap_huge.status_code}（{detail_code(cap_huge)}）；"
            f"恰 100000：阈值={thr_ok.status_code} 上限={cap_ok.status_code}；"
            f"库里 alert_threshold={stored_thr} member_cap={stored_cap}"
            + ("——超限 422 拦下、库里只留合法值"
               if thr_huge.status_code == 422 and cap_huge.status_code == 422
               else "——10^9 照单入库（无上限守卫）")
        ),
        "steps": [
            step_of("PATCH alert-threshold=10^9", thr_huge),
            step_of("PUT pilot member_cap=10^9", cap_huge),
            step_of("PATCH alert-threshold=100000（恰上限）", thr_ok),
            step_of("PUT pilot member_cap=100000（恰上限）", cap_ok),
        ],
        "db": {
            "schools.alert_threshold": str(stored_thr),
            "schools.member_cap": str(stored_cap),
        },
    }


def scenario_d_f24_1(client: TestClient) -> dict:
    """D-F24-1：损坏备份拒绝（F24/RF3）——subprocess 对「本脚本 import 的那套
    代码树」里的演练脚本跑 --restore-from <垃圾文件>。

    改前：脚本没有 --restore-from 旗标 → argparse 式 Unknown argument 退出
    （损坏与否根本不检查）；改后：pg_restore -l 完整性预检在建临时库之前
    以专属文案拒绝，trap 清理后无残留库。与
    test_restore_aborts_on_corrupt_backup / test_corrupt_and_usage_failures_
    are_distinguishable 同款（PG14 环境经 env 传入）。"""
    import minna

    core_root = os.path.dirname(os.path.dirname(os.path.abspath(minna.__file__)))
    drill = os.path.join(core_root, "scripts", "pg_backup_restore_drill.sh")
    pg_bin = "/opt/homebrew/opt/postgresql@14/bin"
    test_db = "minna_drill_corrupt_test"

    corrupt = tempfile.NamedTemporaryFile(
        prefix="day5_corrupt_", suffix=".dump", delete=False)
    corrupt.write(b"this is definitely not a pg_dump custom-format archive.\n" * 12)
    corrupt.close()
    env = dict(os.environ)
    env.update({
        "PG_BIN": pg_bin, "PG_HOST": "127.0.0.1", "PG_PORT": "5432",
        "PG_USER": "Apple", "SRC_DB": "minna_e2e", "TEST_DB": test_db,
    })
    try:
        corrupt_run = subprocess.run(
            ["bash", drill, "--restore-from", corrupt.name],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, timeout=120, check=False)
        usage_run = subprocess.run(
            ["bash", drill, "--bogus-flag"],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, timeout=120, check=False)
    finally:
        os.unlink(corrupt.name)

    def _db_exists(db: str) -> bool:
        out = subprocess.run(
            [f"{pg_bin}/psql", "-h", "127.0.0.1", "-p", "5432", "-U", "Apple",
             "-d", "postgres", "-At", "-c",
             f"SELECT count(*) FROM pg_database WHERE datname='{db}'"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            timeout=30, check=False)
        return out.stdout.strip() == "1"

    residue = _db_exists(test_db)
    integrity_wording = "dump integrity check failed (pg_restore -l)"
    usage_wording = "Unknown argument"
    stderr_c = corrupt_run.stderr[-400:]
    rejected = (
        corrupt_run.returncode != 0
        and "[FAIL]" in corrupt_run.stderr
        and integrity_wording in corrupt_run.stderr
        and not residue
    )
    return {
        "input": (
            f"bash scripts/pg_backup_restore_drill.sh --restore-from <{os.path.basename(corrupt.name)}："
            "672 字节垃圾文本（非 pg_dump custom 归档）>；TEST_DB=minna_drill_corrupt_test；"
            "另跑一次 --bogus-flag（用法错误对照）"
        ),
        "result": (
            f"损坏备份：exit={corrupt_run.returncode}，[FAIL]={'有' if '[FAIL]' in corrupt_run.stderr else '无'}，"
            f"完整性文案={'有' if integrity_wording in corrupt_run.stderr else '无'}，"
            f"残留库={residue}；"
            f"用法错误：exit={usage_run.returncode}，"
            f"Unknown argument={'有' if usage_wording in usage_run.stderr else '无'}，"
            f"完整性文案={'混入' if integrity_wording in usage_run.stderr else '未混入'}"
            + ("——损坏备份在建临时库前被拒、两类失败可区分"
               if rejected and usage_wording in usage_run.stderr
               else "——脚本不认识该旗标（无完整性预检可言）"
               if usage_wording in corrupt_run.stderr else "")
        ),
        "steps": [
            {"call": "drill --restore-from <损坏文件>", "status": corrupt_run.returncode,
             "code": (corrupt_run.stderr.strip().splitlines() or [""])[-1][:120]},
            {"call": "drill --bogus-flag（用法错误对照）", "status": usage_run.returncode,
             "code": (usage_run.stderr.strip().splitlines() or [""])[-1][:120]},
        ],
        "db": {
            f"{test_db} 是否存在（应 False）": str(residue),
            "stderr 末 400 字（损坏备份）": stderr_c.replace("\n", " ⏎ ")[:380],
        },
    }


SCENARIOS = {
    "D-F25-1": scenario_d_f25_1,
    "reviewer": scenario_reviewer,
    "empty-export": scenario_empty_export,
    "D-PRE-1": scenario_d_pre_1,
    "D-PRE-3": scenario_d_pre_3,
    "D-F26-4": scenario_d_f26_4,
    "D-F24-1": scenario_d_f24_1,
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


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    ap.add_argument("--keys", default="", help="逗号分隔的场景键；缺省跑全部 7 个")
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
    # raise_server_exceptions=False：改前的 500（如阈值 10^9 的行为差异）要的
    # 是「响应本身」这个事实，不让 TestClient 把服务端异常直接抛出进程。
    for key in wanted:
        fn = SCENARIOS[key]
        wipe()
        reset_inproc_state()
        print(f"# scenario {key} ...", file=sys.stderr)
        try:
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
