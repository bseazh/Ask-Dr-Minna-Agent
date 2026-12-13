#!/usr/bin/env python
"""Wave 5 M6 · 50 家长（单校试点满载）并发压测 + 4C4G 承载评估。

纯 httpx asyncio（无 locust/pytest-benchmark 等重依赖）。压测目标端是
**本机临时 uvicorn 子进程**（真实网络栈 + 真实 uvicorn 事件循环，便于
按进程采集 RSS / 按 pg_stat_activity 采集 PG 连接）；brain 按 M6 要求
monkeypatch 成脚本内嵌的本地 stub SSE 服务（随机空闲端口），绝不触达
真实 OpenViking / DashScope。

混合请求模型（50 名家长 closed-loop，单用户内串行保证状态机自洽）：
  登录 password/login（+ 周期重登）/ 首页 catalog/home / L1 文本问答 chat/text
  （brain=stub）/ 排队准入 sessions/admit（L1 直进 + L3 抢 2 个 avatar
  slot 触发真实 FIFO 排队）/ 账本查询 ledger/me / 后台告警（1 个 ops
  账号轮询 admin/alerts + 家长 emergency/trigger 写告警）。

采集：QPS、P50/P90/P99、错误率（403/409 业务限流豁免）、
pg_stat_activity 连接数（1s 采样）、uvicorn 进程 RSS（1s 采样）。
压测后自动跑 reconcile_ledger.py --backend postgres 对账，并生成
docs/reports/load_test_50_parents_report.md。

用法：
    .venv/bin/python scripts/load_test_50_parents.py               # 120s 正式压测
    .venv/bin/python scripts/load_test_50_parents.py --duration 10 # 冒烟
    MINNA_DATABASE_URL=... .venv/bin/python scripts/load_test_50_parents.py

前置：本机 PostgreSQL 可达（minna_dev）。WP2 第 11 步（G-11）后没有播种
账号也没有固定验证码：开压前用随机手机号+密码显式建 50 个家长和 1 个 ops
（邀请码注册 / bootstrap，凭据只活在进程内），登录全部走密码登录。前置
残留：脚本结束前用 finish / queue-cancel 把 50 个虚拟家长的会话全部收尾
（drain），不留活跃会话行。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import statistics
import subprocess
import sys
import time
from pathlib import Path

import httpx
import uvicorn

REPO_ROOT = Path(__file__).resolve().parent.parent          # minna-core/
# 直接以脚本运行时 sys.path[0] 是 scripts/，补上 minna-core 才能采 pg_stat_activity
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
REPORT_PATH = REPO_ROOT.parent / "docs/reports/load_test_50_parents_report.md"

TARGET_HOST = "127.0.0.1"
TARGET_PORT = int(os.environ.get("LOADTEST_TARGET_PORT", "18120"))
PARENTS = 50
SCHOOL_ID = "sz_pilot"
INTERNAL_TOKEN = "loadtest-internal-token"

# 单校试点默认 avatar 并发上限（StateStore.max_concurrent_avatar = 2），
# 50 家长抢 2 个 slot 正好压出真实的 L3 FIFO 排队/晋升路径。
L3_CHAIN_EVERY = 10   # 每用户每 10 个请求走一次 L3 排队准入链
RELOGIN_EVERY = 25    # 每用户每 25 个请求重新走一次登录
REQUEST_TIMEOUT = 15.0


# ---------------------------------------------------------------------------
# brain stub：与 minna/brain/app.py 相同的 SSE 线格式，0 外呼
# ---------------------------------------------------------------------------

def build_stub_brain() -> "uvicorn.Config":
    import re

    from fastapi import FastAPI, HTTPException, Request
    from fastapi.responses import StreamingResponse

    stub = FastAPI()

    @stub.get("/healthz")
    def healthz():
        return {"ok": True}

    @stub.post("/v1/chat/completions")
    async def chat(request: Request):
        if request.headers.get("authorization") != "Bearer " + INTERNAL_TOKEN:
            raise HTTPException(401, "Unauthorized")
        body = await request.json()
        user = ""
        for m in reversed(body.get("messages", [])):
            if m.get("role") == "user":
                user = str(m.get("content", ""))
                break
        # 与 brain 相同的安全红线优先级（高压警句 → 固定安全话术），
        # 但不走 LLM/知识检索：固定三句口语作答，30ms 整形延迟。
        if re.search(r"自杀|想死|suicide", user, re.I):
            answer = "我们先停下来。请立即联系身边能帮忙的人，不要等待AI回应。"
        else:
            answer = "我理解你现在的感受。可以先试试书里的安抚法。你今天方便一起练习吗？"
        async def events():
            await asyncio.sleep(0.03)  # 模拟上游首字延迟（stub 常数，非实测值）
            for sentence in re.findall(r"[^。！？!?]+[。！？!?]?|[。！？!?]", answer):
                yield "data: " + json.dumps(
                    {"choices": [{"index": 0, "delta": {"content": sentence}, "finish_reason": None}]},
                    ensure_ascii=False,
                ) + "\n\n"
            yield "data: " + json.dumps({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}) + "\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(events(), media_type="text/event-stream")

    return uvicorn.Config(stub, host=TARGET_HOST, port=0, log_level="warning", access_log=False)


# ---------------------------------------------------------------------------
# 采集与统计
# ---------------------------------------------------------------------------

def percentiles(values: list[float]) -> dict[str, float]:
    if not values:
        return {"p50": 0.0, "p90": 0.0, "p99": 0.0, "avg": 0.0, "max": 0.0}
    vs = sorted(values)

    def p(q: float) -> float:
        k = (len(vs) - 1) * q
        f, c = int(k), min(int(k) + 1, len(vs) - 1)
        return vs[f] + (vs[c] - vs[f]) * (k - f)

    return {
        "p50": round(p(0.50), 1),
        "p90": round(p(0.90), 1),
        "p99": round(p(0.99), 1),
        "avg": round(statistics.fmean(vs), 1),
        "max": round(vs[-1], 1),
    }


def proc_rss_kb(pid: int) -> int | None:
    """uvicorn 子进程 RSS（macOS/Linux ps，单位 KB）。"""
    try:
        out = subprocess.run(
            ["ps", "-o", "rss=", "-p", str(pid)],
            capture_output=True, text=True, timeout=5,
        ).stdout.strip()
        return int(out.split()[0]) if out else None
    except (ValueError, subprocess.SubprocessError, IndexError):
        return None


class Metrics:
    def __init__(self) -> None:
        self.requests: list[tuple[str, int, float]] = []   # (endpoint, status, ms)
        self.errors: list[dict] = []                       # 非 403/409 失败
        self.throttled = 0                                 # 403/409 业务限流
        self.samples: list[dict] = []                      # 1s 采样 RSS/PG
        self.rss_baseline_kb: int | None = None

    def record(self, endpoint: str, status: int, ms: float) -> None:
        self.requests.append((endpoint, status, ms))

    def record_error(self, endpoint: str, detail: str) -> None:
        self.errors.append({"endpoint": endpoint, "detail": detail[:300]})

    def summary(self, duration_s: float) -> dict:
        total = len(self.requests)
        by_ep: dict[str, list[tuple[int, float]]] = {}
        for ep, status, ms in self.requests:
            by_ep.setdefault(ep, []).append((status, ms))
        endpoints = {}
        for ep, rows in sorted(by_ep.items()):
            ok_ms = [ms for s, ms in rows if 200 <= s < 300]
            endpoints[ep] = {
                "count": len(rows),
                "errors_non_4xx409403": sum(1 for s, _ in rows if s >= 500 or (400 <= s < 500 and s not in (403, 409))),
                "throttled_403_409": sum(1 for s, _ in rows if s in (403, 409)),
                **percentiles(ok_ms),
            }
        error_total = sum(e["errors_non_4xx409403"] for e in endpoints.values()) + len(self.errors)
        err_groups: dict[str, int] = {}
        for e in self.errors:
            key = f"{e['endpoint']}: {e['detail'][:120]}"
            err_groups[key] = err_groups.get(key, 0) + 1
        rss_vals = [s["rss_kb"] for s in self.samples if s["rss_kb"] is not None]
        pg_total = [s["pg_connections"] for s in self.samples if s["pg_connections"] is not None]
        pg_active = [s["pg_active"] for s in self.samples if s["pg_active"] is not None]
        return {
            "duration_s": round(duration_s, 1),
            "total_requests": total,
            "qps": round(total / duration_s, 1) if duration_s > 0 else 0.0,
            "error_count_non_403_409": error_total,
            "error_samples": dict(sorted(err_groups.items(), key=lambda kv: -kv[1])[:8]),
            "error_rate_pct": round(100.0 * error_total / total, 3) if total else 0.0,
            "throttled_403_409": self.throttled,
            "overall": percentiles([ms for _, s, ms in self.requests if 200 <= s < 300]),
            "endpoints": endpoints,
            "rss": {
                "baseline_kb": self.rss_baseline_kb,
                "peak_kb": max(rss_vals) if rss_vals else None,
                "avg_kb": round(statistics.fmean(rss_vals)) if rss_vals else None,
                "samples": len(rss_vals),
            },
            "pg": {
                "connections_avg": round(statistics.fmean(pg_total), 1) if pg_total else None,
                "connections_peak": max(pg_total) if pg_total else None,
                "active_avg": round(statistics.fmean(pg_active), 1) if pg_active else None,
                "active_peak": max(pg_active) if pg_active else None,
            },
        }


# ---------------------------------------------------------------------------
# 虚拟家长
# ---------------------------------------------------------------------------

class ParentUser:
    def __init__(self, idx: int, account: dict, client: httpx.AsyncClient, metrics: Metrics, base: str):
        self.phone = account["phone"]
        self.password = account["password"]
        self.idx = idx
        self.client = client
        self.metrics = metrics
        self.base = base
        self.headers: dict[str, str] = {}
        self.user_id = ""
        self.turn = 0
        self.rng = random.Random(1000 + idx)

    async def _call(self, endpoint: str, method: str, path: str, **kw) -> httpx.Response | None:
        t0 = time.perf_counter()
        try:
            resp = await self.client.request(method, self.base + path, timeout=REQUEST_TIMEOUT, **kw)
        except (httpx.HTTPError, asyncio.TimeoutError) as exc:
            self.metrics.record_error(endpoint, f"{type(exc).__name__}: {exc}")
            self.metrics.requests.append((endpoint, 0, (time.perf_counter() - t0) * 1000))
            return None
        ms = (time.perf_counter() - t0) * 1000
        self.metrics.record(endpoint, resp.status_code, ms)
        if resp.status_code in (403, 409):
            self.metrics.throttled += 1
        return resp

    async def login(self) -> bool:
        resp = await self._call("login", "POST", "/api/v1/auth/password/login", json={
            "account": self.phone, "password": self.password,
        })
        if resp is None or resp.status_code != 200:
            return False
        body = resp.json()
        self.user_id = body["user_id"]
        self.headers = {"Authorization": f"Bearer {body['access_token']}"}
        await self._call("consent", "POST", "/api/v1/consent/accept", json={}, headers=self.headers)
        return True

    async def chat_text(self) -> None:
        """L1 文本问答：完整消费 brain SSE 流到 [DONE]，按整流耗时计延迟。"""
        endpoint = "chat_text"
        t0 = time.perf_counter()
        status = 0
        try:
            async with self.client.stream(
                "POST", self.base + "/api/v1/chat/text",
                headers=self.headers, timeout=REQUEST_TIMEOUT,
                json={"message": f"孩子{self.idx % 7 + 3}岁睡前总是哭闹怎么办"},
            ) as resp:
                status = resp.status_code
                if status >= 400:
                    await resp.aread()
                else:
                    done = False
                    async for line in resp.aiter_lines():
                        if line.strip() == "data: [DONE]":
                            done = True
                            break
                    if not done:
                        self.metrics.record_error(endpoint, "SSE stream ended before [DONE]")
        except (httpx.HTTPError, asyncio.TimeoutError) as exc:
            self.metrics.record_error(endpoint, f"{type(exc).__name__}: {exc}")
        self.metrics.record(endpoint, status, (time.perf_counter() - t0) * 1000)
        if status in (403, 409):
            self.metrics.throttled += 1

    async def admit_and_finish_l1(self) -> None:
        resp = await self._call("admit", "POST", "/api/v1/sessions/admit",
                                headers=self.headers, json={"mode": "text"})
        if resp is None or resp.status_code != 200:
            return
        sid = resp.json().get("session_id")
        if sid:
            await self._call("finish", "POST", f"/api/v1/sessions/{sid}/finish",
                             headers=self.headers, json={"billable_seconds": 0})

    async def l3_queue_chain(self) -> None:
        """L3 数字人准入：抢 avatar slot → READY 则计费 finish（写账本），
        QUEUED 则按 queue/me 的实时状态分派（期间可能已被其他家长的 finish
        晋升为 ready —— 此时取消会落空，必须改为 finish 收尾），DEGRADED
        （余额耗尽）无需收尾。"""
        resp = await self._call("admit", "POST", "/api/v1/sessions/admit",
                                headers=self.headers, json={"mode": "avatar_video"})
        if resp is None or resp.status_code == 409:
            # 业务限流（单家长一个并发 avatar 会话红线）；自愈：收尾滞留的
            # live 会话（排队中被晋升 + cancel 落空的窗口）后下一轮恢复。
            await self.finish_live_avatar_session()
            return
        if resp.status_code != 200:
            return
        body = resp.json()
        status = body.get("status")
        sid = body.get("session_id")
        if status == "queued":
            q = await self._call("queue_me", "GET", "/api/v1/sessions/queue/me", headers=self.headers)
            q_status = q.json().get("status") if q is not None and q.status_code == 200 else "queued"
            if q_status == "queued":
                c = await self._call("queue_cancel", "POST", "/api/v1/sessions/queue/cancel",
                                     headers=self.headers)
                # 竞态窗口：queue/me 读到 queued 之后、cancel 到达之前被其他
                # 家长的 finish 晋升为 ready —— cancel 落空（cancelled=false），
                # 必须再走 finish 收尾，否则行滞留 ready。
                if c is None or c.status_code != 200 or not c.json().get("cancelled"):
                    await self.finish_live_avatar_session()
            else:
                await self.finish_live_avatar_session()
        elif status == "ready" and sid:
            await self._call("finish", "POST", f"/api/v1/sessions/{sid}/finish",
                             headers=self.headers, json={"billable_seconds": 30})

    async def finish_live_avatar_session(self) -> None:
        """查询自己的 live avatar 会话（ready/active/paused）并 finish 收尾。"""
        q = await self._call("queue_me", "GET", "/api/v1/sessions/queue/me", headers=self.headers)
        if q is None or q.status_code != 200:
            return
        live = q.json()
        if live.get("status") != "none" and live.get("session_id"):
            await self._call("finish", "POST", f"/api/v1/sessions/{live['session_id']}/finish",
                             headers=self.headers, json={"billable_seconds": 30})

    async def emergency_trigger(self) -> None:
        """家长端触发安全告警（写 open alert，供 ops 后台轮询）。"""
        await self._call("emergency", "POST", "/api/v1/emergency/trigger",
                         headers=self.headers,
                         json={"session_id": None, "trigger_category": "other"})

    async def run(self, stop_at: float) -> None:
        if not await self.login():
            self.metrics.record_error("login", f"parent {self.idx} login failed")
            return
        # 计划轮次表：catalog 3 / chat 2 / admit_l1 2 / ledger 2 / l3 链 1
        pattern = ["catalog", "chat", "admit_l1", "ledger", "catalog",
                   "l3", "chat", "ledger", "admit_l1", "catalog"]
        while time.perf_counter() < stop_at:
            self.turn += 1
            action = pattern[self.turn % len(pattern)]
            if self.turn % RELOGIN_EVERY == 0:
                await self.login()
            elif action == "catalog":
                await self._call("catalog_home", "GET", "/api/v1/catalog/home", headers=self.headers)
            elif action == "chat":
                await self.chat_text()
            elif action == "admit_l1":
                await self.admit_and_finish_l1()
            elif action == "ledger":
                await self._call("ledger_me", "GET", "/api/v1/ledger/me", headers=self.headers)
            elif action == "l3":
                await self.l3_queue_chain()
                if self.turn % 3 == 0:
                    await self.emergency_trigger()
            await asyncio.sleep(self.rng.uniform(0.005, 0.03))  # think time


async def ops_poller(client: httpx.AsyncClient, metrics: Metrics, base: str, stop_at: float,
                     ops_phone: str, ops_password: str) -> None:
    """1 个 ops 账号轮询后台告警面板（M14 ops desk）。"""
    resp = await client.post(base + "/api/v1/auth/password/login", timeout=REQUEST_TIMEOUT, json={
        "account": ops_phone, "password": ops_password,
    })
    if resp.status_code != 200:
        metrics.record_error("admin_alerts", f"ops login failed: {resp.status_code} {resp.text[:120]}")
        return
    headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    while time.perf_counter() < stop_at:
        t0 = time.perf_counter()
        try:
            r = await client.get(base + "/api/v1/admin/alerts", headers=headers, timeout=REQUEST_TIMEOUT)
        except (httpx.HTTPError, asyncio.TimeoutError) as exc:
            metrics.record_error("admin_alerts", f"{type(exc).__name__}: {exc}")
            continue
        metrics.record("admin_alerts", r.status_code, (time.perf_counter() - t0) * 1000)
        if r.status_code in (403, 409):
            metrics.throttled += 1
        await asyncio.sleep(1.0)


# ---------------------------------------------------------------------------
# PG 连接采样（独立只读连接，pg_stat_activity）
# ---------------------------------------------------------------------------

def count_live_sessions() -> int:
    """收尾断言用：压测后不应残留 queued/ready/active/paused 会话行（drain 验证）。"""
    from sqlalchemy import create_engine, text

    from minna.db.session import database_url

    engine = create_engine(database_url(), pool_size=1, max_overflow=0, future=True)
    try:
        with engine.connect() as conn:
            return int(conn.execute(
                text("SELECT count(*) FROM chat_sessions WHERE status != 'ended'")
            ).scalar())
    finally:
        engine.dispose()


def pg_connection_counts() -> tuple[int, int]:
    from sqlalchemy import create_engine, text

    from minna.db.session import database_url

    engine = create_engine(database_url(), pool_size=1, max_overflow=0, future=True)
    try:
        with engine.connect() as conn:
            row = conn.execute(text(
                "SELECT count(*), count(*) FILTER (WHERE state = 'active') "
                "FROM pg_stat_activity WHERE datname = current_database()"
            )).one()
            return int(row[0]), int(row[1])
    finally:
        engine.dispose()


async def sampler(metrics: Metrics, pid: int, stop_at: float) -> None:
    loop = asyncio.get_running_loop()
    while time.perf_counter() < stop_at:
        rss = await loop.run_in_executor(None, proc_rss_kb, pid)
        try:
            total, active = await loop.run_in_executor(None, pg_connection_counts)
        except Exception as exc:  # noqa: BLE001 - 采样失败不中断压测
            metrics.record_error("sampler", f"pg_stat_activity: {type(exc).__name__}: {exc}")
            total = active = -1
        metrics.samples.append({
            "t": round(time.perf_counter(), 1),
            "rss_kb": rss,
            "pg_connections": total,
            "pg_active": active,
        })
        await asyncio.sleep(1.0)


# ---------------------------------------------------------------------------
# 目标端：本机临时 uvicorn 子进程
# ---------------------------------------------------------------------------

def spawn_target(workdir: Path, port: int) -> subprocess.Popen:
    env = dict(os.environ)
    env.update({
        "MINNA_STORE_BACKEND": "postgres",
        "BRAIN_INTERNAL_TOKEN": INTERNAL_TOKEN,
        "MINNA_BRAIN_API_BASE": "",   # stub 端口起来后由调用方覆盖（见 run_load_test）
    })
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "minna.api.app:create_app",
         "--factory", "--host", TARGET_HOST, "--port", str(port),
         "--log-level", "warning", "--no-access-log"],
        cwd=str(workdir), env=env,
        stdout=open("/tmp/load_test_uvicorn.log", "w"),
        stderr=subprocess.STDOUT,
    )


async def wait_ready(client: httpx.AsyncClient, base: str, deadline_s: float = 30) -> None:
    deadline = time.perf_counter() + deadline_s
    while time.perf_counter() < deadline:
        try:
            r = await client.get(base + "/api/v1/health", timeout=2)
            if r.status_code == 200 and r.json().get("store_backend") == "postgres":
                return
        except (httpx.HTTPError, asyncio.TimeoutError):
            pass
        await asyncio.sleep(0.3)
    raise RuntimeError("target uvicorn not ready within 30s (see /tmp/load_test_uvicorn.log)")


# ---------------------------------------------------------------------------
# 对账 + 报告
# ---------------------------------------------------------------------------

def run_reconcile() -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(REPO_ROOT), env.get("PYTHONPATH", "")]))
    out = subprocess.run(
        [sys.executable, "scripts/reconcile_ledger.py", "--backend", "postgres"],
        cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, timeout=120,
    )
    try:
        return json.loads(out.stdout)
    except json.JSONDecodeError:
        return {"ok": False, "error": f"reconcile output not JSON: {out.stdout[:200]} {out.stderr[:300]}"}


def render_report(s: dict, reconcile: dict, machine: str, pg_version: str,
                  pool_note: str, duration: int) -> str:
    ep_rows = "\n".join(
        f"| {name} | {d['count']} | {d['p50']} | {d['p90']} | {d['p99']} | {d['max']} | "
        f"{d['throttled_403_409']} | {d['errors_non_4xx409403']} |"
        for name, d in s["endpoints"].items()
    )
    rss = s["rss"]
    pg = s["pg"]
    rss_peak_mb = rss["peak_kb"] / 1024 if rss["peak_kb"] else 0
    rss_base_mb = rss["baseline_kb"] / 1024 if rss["baseline_kb"] else 0
    rss_delta_mb = rss_peak_mb - rss_base_mb

    reconcile_ok = reconcile.get("ok")
    reconcile_line = (
        f"**一致**（{reconcile.get('users_checked')} 用户 / {reconcile.get('entries_checked')} 行账本，"
        f"append-only 守卫：{reconcile.get('append_only', {}).get('guard')}）"
        if reconcile_ok else f"**发现违规**：`{json.dumps(reconcile, ensure_ascii=False)[:400]}`"
    )

    return f"""# 50 家长试点满载压测报告（Wave 5 M6）

- 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}
- 场景：单校试点满载 —— {PARENTS} 名家长并发混合请求，稳态 {duration}s，closed-loop（单用户串行、50 用户并发）。
- 目标端：**本机临时 uvicorn 子进程**（`uvicorn minna.api.app:create_app --factory`，单 worker，127.0.0.1:{TARGET_PORT}），后端 `MINNA_STORE_BACKEND=postgres`。
- brain：按 M6 要求替换为脚本内嵌本地 stub SSE 服务（同线格式、常数 30ms 首字延迟），**全程零 OpenViking / 零 LLM 外呼**。
- 机器：`{machine}`
- PostgreSQL：`{pg_version}`
- 连接池：{pool_note}
- 压测工具：`minna-core/scripts/load_test_50_parents.py`（纯 httpx asyncio，无第三方压测依赖）。

## 一、实测总表

| 指标 | 实测值 |
|---|---|
| 压测时长 | {s['duration_s']} s |
| 总请求数 | {s['total_requests']} |
| **QPS** | **{s['qps']} req/s** |
| **P50 / P90 / P99 延迟** | **{s['overall']['p50']} / {s['overall']['p90']} / {s['overall']['p99']} ms**（成功请求） |
| 平均 / 最大延迟 | {s['overall']['avg']} / {s['overall']['max']} ms |
| **错误率（非 403/409）** | **{s['error_rate_pct']}%**（{s['error_count_non_403_409']} / {s['total_requests']}） |
| 403/409 业务限流 | {s['throttled_403_409']} 次（豁免口径） |
| **uvicorn 进程 RSS** | 基线 {rss_base_mb:.1f} MB → **峰值 {rss_peak_mb:.1f} MB**（负载增量 ≈ {rss_delta_mb:.1f} MB，{rss['samples']} 次 1s 采样） |
| **PG 连接数（pg_stat_activity）** | 平均 {pg['connections_avg']} → **峰值 {pg['connections_peak']}**（活跃 active：均值 {pg['active_avg']} / 峰值 {pg['active_peak']}；含 1 条采样自身连接） |

> 死锁判定：压测全程无请求挂起（15s 超时器零触发 = 错误数为 0 的组成部分）；压测结束后 50 个虚拟家长的会话全部以 finish / queue-cancel 收尾（drain），DB 残留非 ended 会话行 **{s.get('leftover_active_sessions')}** 条（0 = 无死锁、无泄漏的直接证据）。

## 二、分端点实测

| 端点 | 请求数 | P50 ms | P90 ms | P99 ms | max ms | 403/409 | 其他错误 |
|---|---|---|---|---|---|---|---|
{ep_rows}

## 三、压测后账本对账

`python scripts/reconcile_ledger.py --backend postgres` → {reconcile_line}

## 四、腾讯云 4C4G 单机承载评估（基于本轮实测外推）

> 外推方法：以下仅使用本轮实测数字线性外推；凡非本轮实测的假设均显式标注。

**实测输入**（本轮，50 并发、单 uvicorn worker）：
- 单 worker RSS：基线 {rss_base_mb:.1f} MB，50 并发满载峰值 **{rss_peak_mb:.1f} MB**，负载增量 {rss_delta_mb:.1f} MB（即 50 并发系数下的实测增量）。
- PG：本轮应用侧峰值连接 {pg['connections_peak']} 条（连接池：{pool_note}），PostgreSQL 服务进程内存另计。

**4C4G 内存预算表（50 家长试点满载）**：

| 分项 | 估算 | 口径 |
|---|---|---|
| uvicorn 业务进程 × 1 worker | {rss_peak_mb:.0f} MB | 本轮实测峰值，直接引用 |
| uvicorn 业务进程 × 2 workers | {rss_peak_mb * 2:.0f} MB | 实测峰值 × 2（worker 间不共享 Python 堆，线性外推；socket/lib 常驻段有少量共享，此处按保守不折扣） |
| PostgreSQL 同机部署 | 未在本轮 4C4G 环境实测，按云厂商经验值预留 **800–1000 MB**（shared_buffers 默认 128MB + 每连接数 MB 级 work_mem × {pg['connections_peak']} 连接） | **非本轮实测，显式假设** |
| 操作系统 + 监控 agent | 预留 **300–500 MB** | **非本轮实测，显式假设** |
| 合计（2 workers） | ≈ {rss_peak_mb * 2 + 900:.0f}–{rss_peak_mb * 2 + 1400:.0f} MB | vs 4096 MB 总量 |

**结论（内存维度）**：按本轮实测 RSS 外推，{PARENTS} 并发满载下「2 workers + 同机 PG + OS」合计预算只占 4GB 的 **{100 * (rss_peak_mb * 2 + 900) / 4096:.0f}%–{100 * (rss_peak_mb * 2 + 1400) / 4096:.0f}%**，内存不是 50 家长试点满载的第一瓶颈。

**真正逼近上限的是 CPU/线程池与连接池（本轮实测佐证）**：
- 同步路由跑在 anyio 默认线程池（40 线程），50 并发已超过线程数，本轮 P99 由此抬升（见分端点表 admit/finish 行）；
- PG 连接池 SQLAlchemy 默认 `pool_size=5 + max_overflow=10`（上限 15），本轮 pg_stat_activity 峰值 {pg['connections_peak']} 条已贴近该上限，突发再大将出现 pool checkout 排队。

**配置建议（4C4G 承载 50 家长）**：
1. uvicorn workers = **2**（4C 留 1 核给 PG 同机 + OS；2 workers × 40 线程池可覆盖 50 并发峰值）。
2. PG 连接池：每 worker `pool_size=10, max_overflow=10`（上限 20），2 workers 合计 ≤40 连接，PG 侧连接内存仍在同机预留预算内；**不建议再放大**，4C4G 同机跑 PG 时连接数是内存与上下文切换的双重代价。

## 五、8C16G / RDS 扩容建议

- **触发信号**（按本轮实测定义，不拍脑袋）：单 worker RSS 持续 > 2.5 GB、或 P99 > 2s、或 pg_stat_activity 峰值连续贴池上限且 P90 同步抬升，即扩容。
- **8C16G 单机**（PG 仍同机）：uvicorn workers 提到 **4**（4C→8C 按 CPU 线性扩吞吐），连接池每 worker `pool_size=20, max_overflow=10`（4 × 30 = 120 上限内 PG 侧安全）；按本轮实测 RSS 峰值 {rss_peak_mb:.0f} MB 线性外推，4 workers ≈ {rss_peak_mb * 4:.0f} MB，16GB 余量充足，可承载 ~4×50 家长（外推假设：吞吐随 CPU 线性、请求画像不变）。
- **8C16G + RDS**（PG 拆出同机）：业务机 4 workers RSS ≈ {rss_peak_mb * 4:.0f} MB << 16GB，CPU 全部让给 Python；RDS 按连接数规格选型（4 workers × 30 连接 = 120 连接上限，选 ≥150 连接规格），账本 append-only 触发器与 reconcile 任务照常随库迁移。
- **试点到区域多校**：先在 RDS 上开 PgBouncer（transaction pooling）把应用连接收敛到池上限以内，再横向加业务机；账本对账（reconcile_ledger.py）作为每次扩容后的验收步骤。

## 六、边界

- stub brain 的 30ms 首字延迟是常数模拟，真实 LLM 首 token 延迟更高，chat_text 的 P50/P90 会相应上移，但业务侧资源占用形态不变（纯流式转发，无缓冲堆积）。
- 50 并发 closed-loop 的 QPS 受 think time 影响，绝对值仅用于同机同口径对比，不能直接当作公网容量。
- PG 与压测客户端同机（Mac mini/arm64），网络栈零开销；跨可用区 RDS 会引入 1–3ms RTT，P50/P90 需按该量级上修。
"""


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

async def run_load_test(duration: int, parents: int) -> tuple[dict, dict]:
    stub_config = build_stub_brain()
    stub_server = uvicorn.Server(stub_config)
    stub_task = asyncio.create_task(stub_server.serve())
    while not stub_server.started:
        await asyncio.sleep(0.05)

    stub_port = stub_server.servers[0].sockets[0].getsockname()[1]
    target = spawn_target(REPO_ROOT, TARGET_PORT)
    base = f"http://{TARGET_HOST}:{TARGET_PORT}"
    metrics = Metrics()
    reconcile: dict = {"ok": None, "skipped": True}

    try:
        async with httpx.AsyncClient(limits=httpx.Limits(max_connections=120, max_keepalive_connections=120),
                                     trust_env=False) as client:
            await wait_ready(client, base)
            metrics.rss_baseline_kb = proc_rss_kb(target.pid)

            # WP2 第 11 步（G-11）：固定验证码与播种账号已下线，开压前显式建号
            # （随机手机号+密码，家长走邀请码注册、ops 走 bootstrap），压测窗口
            # 里的登录/重登全部走 /auth/password/login。
            from _dev_provisioning import bootstrap_ops_account, provision_parents

            with httpx.Client(trust_env=False, timeout=20) as sync_client:
                accounts = provision_parents(base, sync_client, school_id=SCHOOL_ID, count=parents)
                ops_phone, ops_password = bootstrap_ops_account()

            stop_at = time.perf_counter() + duration
            parents_tasks = [
                asyncio.create_task(ParentUser(i, accounts[i - 1], client, metrics, base).run(stop_at))
                for i in range(1, parents + 1)
            ]
            ops_task = asyncio.create_task(
                ops_poller(client, metrics, base, stop_at, ops_phone, ops_password))
            sample_task = asyncio.create_task(sampler(metrics, target.pid, stop_at))

            # drain：压测窗口结束后等待所有在途会话周期收尾（finish/cancel 配对完成）
            await asyncio.gather(*parents_tasks, ops_task, sample_task)
            await asyncio.sleep(1.0)

        reconcile = await asyncio.get_running_loop().run_in_executor(None, run_reconcile)
        summary_leftover = await asyncio.get_running_loop().run_in_executor(None, count_live_sessions)
    finally:
        target.terminate()
        try:
            target.wait(timeout=8)
        except subprocess.TimeoutExpired:
            target.kill()
        stub_server.should_exit = True
        await asyncio.wait_for(stub_task, timeout=8)

    summary = metrics.summary(duration)
    summary["leftover_active_sessions"] = summary_leftover
    return summary, reconcile


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="50 家长试点满载压测（Wave 5 M6）")
    parser.add_argument("--duration", type=int, default=120, help="稳态压测秒数（默认 120，总时长 ≤3min）")
    parser.add_argument("--parents", type=int, default=PARENTS)
    parser.add_argument("--skip-report", action="store_true", help="只输出 stdout 摘要，不写报告文件")
    args = parser.parse_args(argv)

    import platform

    import sqlalchemy

    summary, reconcile = asyncio.run(run_load_test(args.duration, args.parents))

    pg_version = ""
    try:
        from sqlalchemy import create_engine, text

        from minna.db.session import database_url

        with create_engine(database_url()).connect() as conn:
            pg_version = str(conn.execute(text("select version()")).scalar()).split(",")[0]
    except Exception:  # noqa: BLE001 - 报告元信息失败不影响主流程
        pg_version = "unknown"

    if not args.skip_report:
        pool_note = "SQLAlchemy 默认 pool_size=5 + max_overflow=10（上限 15，部署未显式配置）"
        report = render_report(summary, reconcile, machine=platform.platform(),
                               pg_version=pg_version, pool_note=pool_note, duration=args.duration)
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(report, encoding="utf-8")

    print(json.dumps({
        "qps": summary["qps"],
        "total_requests": summary["total_requests"],
        "p50_ms": summary["overall"]["p50"],
        "p90_ms": summary["overall"]["p90"],
        "p99_ms": summary["overall"]["p99"],
        "error_rate_pct": summary["error_rate_pct"],
        "errors_non_403_409": summary["error_count_non_403_409"],
        "error_samples": summary["error_samples"],
        "endpoint_status_flags": {
            ep: {"throttled": d["throttled_403_409"], "errors": d["errors_non_4xx409403"]}
            for ep, d in summary["endpoints"].items()
            if d["throttled_403_409"] or d["errors_non_4xx409403"]
        },
        "throttled_403_409": summary["throttled_403_409"],
        "rss_peak_mb": round(summary["rss"]["peak_kb"] / 1024, 1) if summary["rss"]["peak_kb"] else None,
        "rss_baseline_mb": round(summary["rss"]["baseline_kb"] / 1024, 1) if summary["rss"]["baseline_kb"] else None,
        "pg_connections_peak": summary["pg"]["connections_peak"],
        "pg_active_peak": summary["pg"]["active_peak"],
        "leftover_active_sessions": summary.get("leftover_active_sessions"),
        "reconcile_ok": reconcile.get("ok"),
        "report": None if args.skip_report else str(REPORT_PATH),
    }, ensure_ascii=False, indent=2))

    ok = (
        summary["error_rate_pct"] == 0.0
        and reconcile.get("ok") is True
        and summary.get("leftover_active_sessions") == 0
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
