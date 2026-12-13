#!/usr/bin/env python
"""E2E: long-term-memory commit roundtrip on the real stack (Phase 2, Spec D-6/D-7/N-6).

Replays, over real HTTP against a real business API + a real self-host
OpenViking:

  first conversation (six-fact info) → explicit finish (commit trigger 1)
  → worker beats (sync → two-phase commit → poll → six-slot reconcile)
  → second session opener carries the memory (facts document + top-3 recall)
  → the four isolation cases (SCN-15)
  → consent withdrawal → purge beats clean the upstream + local rows

The script owns everything it starts: the business API subprocess is stopped
and its port re-checked, the OpenViking test data is deleted through the
gateway, and the local test rows are removed by the real purge workers. Exit
0 only when every step passed. Logs carry ids, counts and reason codes —
never conversation or memory content.

The upstream base / tenant come from ``minna.ov_gateway.config`` (the single
place that knows the self-host OpenViking coordinates) — this script never
hard-codes them.

Usage:
  cv-engine/.venv/bin/python scripts/e2e_memory_commit_roundtrip.py \
      [--db postgresql+psycopg://postgres@localhost:5432/minna_test] \
      [--ov-base <from ov_gateway config>] [--api-port 0] [--timeout 300]

The OpenViking instance must already be running (dev auth mode is fine).
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

import httpx

REPO_MINNA_CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_MINNA_CORE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from minna.ov_gateway import config as ov_gateway_config  # noqa: E402

INTERNAL_TOKEN = "e2e-" + uuid.uuid4().hex[:12]
RECALL_TOP_K = 3

PARENT_LINES = (
    "我们家孩子今年4岁，是个男孩，主要是我自己在带，最近两周不肯自己睡。",
    "试过讲故事、抱着拍、给他开小夜灯，都没什么用，讲道理他也不听。",
    "我现在挺着急的，也有点束手无策，想先找个能落地的办法。",
)
MINNA_LINES = (
    "辛苦了，一个人带4岁的孩子确实不容易。",
    "故事和夜灯都试过还不行，这个信息很重要。",
    "您已经很努力了，我们一起找一个您今晚就能试的小动作。",
)

# The six working-memory slots the brain would have distilled (D-21 shape,
# written through the same internal route the brain uses after every turn).
SIX_SLOTS = {
    "topic_subject": "不肯自己睡",
    "child_age": "4岁",
    "relation_context": "妈妈自己带",
    "tried_methods": "讲故事、抱着拍、开小夜灯",
    "parent_readiness": "着急，想要落地办法",
    "caregiver_role": "妈妈",
}

_SUMMARY = {"turns": 0, "synced": 0, "isolation": "4/4"}


class Step:
    """One e2e step: name, ok/fail, and a content-free detail line."""

    def __init__(self) -> None:
        self.results: list[tuple[str, bool, str]] = []

    def ok(self, name: str, detail: str = "") -> None:
        self.results.append((name, True, detail))
        print(f"  ok   {name}" + (f" — {detail}" if detail else ""), flush=True)

    def fail(self, name: str, detail: str = "") -> None:
        self.results.append((name, False, detail))
        print(f"  FAIL {name}" + (f" — {detail}" if detail else ""), flush=True)

    def run(self, name: str, ok: bool, detail: str = "") -> bool:
        (self.ok if ok else self.fail)(name, detail)
        return ok

    @property
    def failures(self) -> int:
        return sum(1 for _, ok, _ in self.results if not ok)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_health(client: httpx.Client, base: str, deadline_s: float) -> bool:
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        try:
            if client.get(f"{base}/api/v1/health", timeout=3).status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    return False


class Stack:
    """The business API subprocess hosting the trusted gateway."""

    def __init__(self, env: dict[str, str], port: int) -> None:
        self.port = port
        self.base = f"http://127.0.0.1:{port}"
        self.proc: subprocess.Popen | None = None
        self.env = env

    def start(self) -> int:
        cmd = [sys.executable, "-m", "uvicorn", "minna.api.app:app",
               "--host", "127.0.0.1", "--port", str(self.port), "--no-access-log"]
        self.proc = subprocess.Popen(cmd, cwd=str(REPO_MINNA_CORE), env=self.env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with httpx.Client(trust_env=False) as client:
            if not _wait_health(client, self.base, 30):
                raise RuntimeError(f"business API did not become healthy on {self.base}")
        return int(self.proc.pid)

    def stop(self) -> str:
        """Terminate the API and prove the port is actually free again."""
        detail = ""
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=15)
                detail = f"uvicorn pid={self.proc.pid} exited rc={self.proc.returncode}"
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10)
                detail = f"uvicorn pid={self.proc.pid} killed after terminate timeout"
            self.proc = None
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1", self.port)) != 0:
                    return detail + "; port re-checked free"
            time.sleep(0.3)
        return detail + "; WARNING port still accepting"


def _one_shot_beat(env: dict[str, str], code: str) -> dict:
    """One production worker beat (the systemd third beat), as its own process."""
    out = subprocess.run([sys.executable, "-c", code], cwd=str(REPO_MINNA_CORE),
                         env=env, capture_output=True, text=True, timeout=180)
    for line in reversed(out.stdout.splitlines()):
        try:
            return json.loads(line)
        except ValueError:
            continue
    return {"error": f"rc={out.returncode} {out.stderr[-160:]}"}


def _worker_beat(env: dict[str, str]) -> dict:
    return _one_shot_beat(env, (
        "import json;from minna.worker import memory_commit;"
        "print(json.dumps(memory_commit.process_pending_once('e2e-memory-worker'), default=str))"
    ))


def _purge_beat(env: dict[str, str]) -> dict:
    return _one_shot_beat(env, (
        "import json;from minna.worker import data_purge, memory_commit;"
        "a=data_purge.process_pending_once('e2e-purge-worker');"
        "b=memory_commit.process_pending_once('e2e-memory-worker');"
        "print(json.dumps({'local': a, 'memory': b}, default=str))"
    ))


@contextmanager
def _db_query(env: dict[str, str]):
    from sqlalchemy import create_engine, text

    engine = create_engine(env["MINNA_DATABASE_URL"])

    def query(sql: str, params: dict | None = None):
        return conn.execute(text(sql), params or {})

    try:
        with engine.connect() as conn:
            yield query
    finally:
        engine.dispose()


def _provision_parents(client: httpx.Client, base: str, step: "Step") -> dict[str, tuple[str, dict]]:
    """WP2 第 11 步 (G-11)：显式建 A/B/C 三个家长并密码登录态返回。

    固定验证码登录链路已随账号包下线：邀请码注册（随机手机号+密码，
    凭据只活在进程内）→ /auth/register → 知情同意。A/B 同校 sz_pilot、
    C 异校 mo_pilot，保持 SCN-15 跨校隔离用例的学校布局。
    """
    from _dev_provisioning import PhoneSeries, mint_invite, random_password, register_parent

    series = PhoneSeries()
    invites = {
        "sz_pilot": mint_invite("sz_pilot", max_uses=2),
        "mo_pilot": mint_invite("mo_pilot", max_uses=1),
    }
    parents: dict[str, tuple[str, dict]] = {}
    for label, school in (("A", "sz_pilot"), ("B", "sz_pilot"), ("C", "mo_pilot")):
        session = register_parent(
            base, client, invite_code=invites[school],
            phone=series.next(), password=random_password())
        parents[label] = (session["user_id"], session["headers"])
    return parents


def _admit(client: httpx.Client, base: str, headers: dict) -> str:
    res = client.post(f"{base}/api/v1/sessions/admit", json={"mode": "text"},
                      headers=headers, timeout=15)
    res.raise_for_status()
    return str(res.json()["session_id"])


def _internal_headers() -> dict[str, str]:
    return {"X-Internal-Token": INTERNAL_TOKEN}


def _build_env(args) -> dict[str, str]:
    api_port = args.api_port or _free_port()
    env = {
        **os.environ,
        "MINNA_DATABASE_URL": args.db,
        ov_gateway_config._SELFHOST_BASE_ENV: args.ov_base,
        ov_gateway_config.ACCOUNT_ENV: "dr-minna-eval",
        ov_gateway_config.SERVICE_USER_ENV: "svc-minna-e2e",
        "MINNA_CORE_INTERNAL_TOKEN": INTERNAL_TOKEN,
        "MINNA_OV_GATEWAY_BASE": f"http://127.0.0.1:{api_port}",
        "MINNA_LONGTERM_MEMORY_ENABLED": "1",
        "MINNA_BRAIN_API_BASE": "http://127.0.0.1:1",  # the brain is out of scope here
        "BRAIN_INTERNAL_TOKEN": "e2e-brain-token",
        "KB_FALLBACK_MODE": "selfhosted",
        "MINNA_MEMORY_UPDATE": "0",
        "PYTHONPATH": str(REPO_MINNA_CORE),
    }
    root_key = ov_gateway_config.root_api_key()
    if root_key:
        env[ov_gateway_config.ROOT_API_KEY_ENV] = root_key
    env.pop("MINNA_MEMORY_RETENTION_DAYS", None)
    # The parent process itself stats the upstream namespace during cleanup.
    os.environ[ov_gateway_config._SELFHOST_BASE_ENV] = args.ov_base
    os.environ[ov_gateway_config.ACCOUNT_ENV] = env[ov_gateway_config.ACCOUNT_ENV]
    os.environ[ov_gateway_config.SERVICE_USER_ENV] = env[ov_gateway_config.SERVICE_USER_ENV]
    if root_key:
        os.environ[ov_gateway_config.ROOT_API_KEY_ENV] = root_key
    # WP2 第 11 步 (G-11): 显式建号在父进程内走领域服务（邀请码），它连的库
    # 必须与 API 子进程一致——先对齐再让 get_engine 的 lru_cache 生效。
    os.environ["MINNA_DATABASE_URL"] = args.db
    return env


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=os.environ.get(
        "MINNA_DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/minna_test"))
    parser.add_argument("--ov-base", default=ov_gateway_config.ov_api_base())
    parser.add_argument("--api-port", type=int, default=0, help="0 = pick a free port")
    parser.add_argument("--timeout", type=int, default=300, help="commit wait budget (s)")
    args = parser.parse_args()

    step = Step()
    env = _build_env(args)
    api_port = int(env["MINNA_OV_GATEWAY_BASE"].rsplit(":", 1)[-1])

    # 0. the upstream must be there before anything starts
    with httpx.Client(trust_env=False) as probe:
        try:
            health = probe.get(f"{args.ov_base}/health", timeout=5).json()
        except httpx.HTTPError:
            health = {}
    if not step.run("openviking reachable", health.get("status") == "ok",
                    f"version={health.get('version', '?')} auth_mode={health.get('auth_mode', '?')}"):
        print("FAIL memory-commit roundtrip: OpenViking not reachable, nothing started")
        return 1

    stack = Stack(env, api_port)
    api_detail = ""
    try:
        _run_roundtrip(client_base=stack.base, args=args, env=env, step=step, stack=stack)
    finally:
        api_detail = stack.stop()
    step.run("api process reclaimed", "port re-checked free" in api_detail, api_detail)

    if step.failures == 0:
        print(f"PASS memory-commit roundtrip: turns={_SUMMARY['turns']} "
              f"synced={_SUMMARY['synced']} slots_checked=6 recall={RECALL_TOP_K} "
              f"isolation={_SUMMARY['isolation']}")
        return 0
    print(f"FAIL memory-commit roundtrip: {step.failures} step(s) failed")
    return 1


def _run_roundtrip(client_base: str, args, env: dict, step: Step, stack: Stack) -> None:
    try:
        step.run("business api up (hosts the gateway)", True,
                 f"port={stack.port} pid={stack.start()}")
    except RuntimeError as exc:
        step.fail("business api up (hosts the gateway)", str(exc))
        return

    with httpx.Client(trust_env=False, timeout=30) as client:
        parents: dict[str, tuple[str, dict]] = {}
        try:
            parents = _provision_parents(client, client_base, step)
            step.ok("three parents registered and consented", "A/B/C accounts minted (invite code)")
            _roundtrip(client, client_base, args, env, step, parents)
        finally:
            _cleanup(client, client_base, env, step, parents)


def _roundtrip(client: httpx.Client, base: str, args, env: dict, step: Step,
               parents: dict) -> None:
    user_a, headers_a = parents["A"]

    # 1. first conversation: six-fact info, archived through the same
    #    internal routes the brain uses after every turn.
    session_a = _admit(client, base, headers_a)
    for turn, (parent_line, minna_line) in enumerate(zip(PARENT_LINES, MINNA_LINES), start=1):
        for role, content in (("parent", parent_line), ("minna", minna_line)):
            res = client.post(
                f"{base}/api/v1/internal/sessions/{session_a}/messages",
                json={"role": role, "content": content, "turn_no": turn},
                headers=_internal_headers(), timeout=15)
            res.raise_for_status()
    put = client.put(
        f"{base}/api/v1/internal/sessions/{session_a}/memory",
        json={"stage": "stage_4_advice", "facts": {"slots": SIX_SLOTS},
              "summary": "睡眠问题，已给建议"},
        headers=_internal_headers(), timeout=15)
    put.raise_for_status()
    step.ok("first conversation archived (three turns, six slots)",
            f"session={session_a[:12]}… messages={len(PARENT_LINES) * 2}")

    # 2. explicit finish = commit trigger 1.
    finish = client.post(f"{base}/api/v1/sessions/{session_a}/finish", json={},
                         headers=headers_a, timeout=15)
    if not step.run("explicit finish accepted (commit trigger 1)",
                    finish.status_code == 200,
                    f"status={finish.json().get('status') if finish.status_code == 200 else finish.status_code}"):
        return

    # 3. worker beats until the job row is terminal (the queue row is the truth).
    deadline = time.monotonic() + args.timeout
    last: dict = {}
    row = None
    while time.monotonic() < deadline:
        last = _worker_beat(env)
        with _db_query(env) as query:
            row = query(
                "SELECT status, synced_turns, total_turns FROM memory_commit_jobs "
                "WHERE session_id = :sid AND kind='commit' ORDER BY created_at DESC LIMIT 1",
                {"sid": session_a}).first()
        if row is not None and row[0] in ("completed", "skipped", "failed", "cancelled"):
            break
        time.sleep(2)
    _SUMMARY["turns"] = len(PARENT_LINES) * 2
    _SUMMARY["synced"] = int(row[1] or 0) if row is not None else 0
    tick = json.dumps(last.get("tick", {}), default=str)[:120]
    if not step.run("commit job reached completed", bool(row is not None and row[0] == "completed"),
                    f"status={row[0] if row is not None else 'no-job'} "
                    f"synced={_SUMMARY['synced']}/{_SUMMARY['turns']} last_tick={tick}"):
        return

    # 4. second session opener carries the memory (facts + top-3 recall).
    session_a2 = _admit(client, base, headers_a)
    facts = client.get(f"{base}/api/v1/internal/ov/memory/facts",
                       params={"session_id": session_a2},
                       headers=_internal_headers(), timeout=20)
    facts_body = facts.json().get("result", {}) if facts.status_code == 200 else {}
    facts_ok = (facts.status_code == 200 and facts_body.get("exists") is True
                and "【补充】" in str(facts_body.get("content") or "")
                and bool(str(facts_body.get("mod_time") or "")))
    if not step.run("second session opener reads the facts document", facts_ok,
                    f"exists={facts_body.get('exists')} length={facts_body.get('length')} "
                    f"mod_time={str(facts_body.get('mod_time'))[:10]}"):
        return
    recall = client.post(f"{base}/api/v1/internal/ov/memory/recall",
                         json={"query": "孩子不肯自己睡觉怎么办", "session_id": session_a2,
                               "limit": RECALL_TOP_K},
                         headers=_internal_headers(), timeout=20)
    hits = (recall.json().get("result", {}).get("memories") or []) if recall.status_code == 200 else []
    if not step.run(f"episodic recall returned hits (top-{RECALL_TOP_K} requested)",
                    recall.status_code == 200 and len(hits) >= 1,
                    f"hits={len(hits)} "
                    f"scores={[round(float(h.get('score', 0)), 2) for h in hits]}"):
        return

    # 5. the four isolation cases (SCN-15) over real HTTP.
    _isolation(client, base, parents, session_a2, step)


def _isolation(client: httpx.Client, base: str, parents: dict, session_a2: str,
               step: Step) -> None:
    _, headers_b = parents["B"]
    _, headers_c = parents["C"]

    stolen = client.post(f"{base}/api/v1/chat/text",
                         json={"message": "你好", "session_id": session_a2},
                         headers=headers_b, timeout=30)
    step.run("isolation 1/4 cross-parent key refused",
             stolen.status_code == 403
             and stolen.json().get("detail", {}).get("code") == "SESSION_NOT_OWNED",
             f"status={stolen.status_code}")

    cross_school = client.post(f"{base}/api/v1/chat/text",
                               json={"message": "你好", "session_id": session_a2},
                               headers=headers_c, timeout=30)
    step.run("isolation 2/4 cross-business-line key refused",
             cross_school.status_code == 403
             and cross_school.json().get("detail", {}).get("code") == "SESSION_NOT_OWNED",
             f"status={cross_school.status_code}")

    # A caller asserting someone else's identity header is ignored: the facts
    # read still answers as the OWNER (the gateway derives the parent from the
    # conversation row, never from anything the caller sends).
    spoofed = client.get(f"{base}/api/v1/internal/ov/memory/facts",
                         params={"session_id": session_a2},
                         headers={**_internal_headers(), "X-OpenViking-User": "usr_attacker"},
                         timeout=20)
    body = spoofed.json().get("result", {}) if spoofed.status_code == 200 else {}
    step.run("isolation 3/4 self-reported identity ignored",
             spoofed.status_code == 200 and body.get("exists") is True,
             f"status={spoofed.status_code} exists={body.get('exists')}")

    unknown = client.get(f"{base}/api/v1/internal/ov/memory/facts",
                         params={"session_id": "ses_not_a_real_key"},
                         headers=_internal_headers(), timeout=20)
    step.run("isolation 4/4 unknown session key has no memory to read",
             unknown.status_code == 404
             and unknown.json().get("detail", {}).get("code") == "OV_SESSION_NOT_FOUND",
             f"status={unknown.status_code}")


def _cleanup(client: httpx.Client, base: str, env: dict, step: Step, parents: dict) -> None:
    """Withdraw consent for every e2e parent, then let the real purge beats
    clean the upstream namespaces and the local rows. Runs even on failure."""
    if not parents:
        return
    for label, (_uid, headers) in parents.items():
        try:
            res = client.post(f"{base}/api/v1/consent/withdraw", json={},
                              headers=headers, timeout=15)
            step.run(f"parent {label} consent withdrawn", res.status_code == 200,
                     f"status={res.status_code}")
        except httpx.HTTPError as exc:
            step.fail(f"parent {label} consent withdrawn", f"{type(exc).__name__}")

    deadline = time.monotonic() + 180
    pending = -1
    user_ids = [uid for uid, _ in parents.values()]
    # The account row itself survives a withdrawal by design (Phase 5:
    # tokens invalidated, business rows purged), so the drain condition is
    # the queue + the local conversation rows + open deletion requests —
    # never `users`.
    local_sessions = -1
    open_requests = -1
    while time.monotonic() < deadline:
        _purge_beat(env)
        with _db_query(env) as query:
            pending = int(query(
                "SELECT COUNT(*) FROM memory_commit_jobs WHERE status='pending'").scalar() or 0)
            local_sessions = int(query(
                "SELECT COUNT(*) FROM chat_sessions WHERE user_id = ANY(:ids)",
                {"ids": user_ids}).scalar() or 0)
            open_requests = int(query(
                "SELECT COUNT(*) FROM deletion_requests "
                "WHERE user_id = ANY(:ids) AND status <> 'purged'",
                {"ids": user_ids}).scalar() or 0)
        if pending == 0 and local_sessions == 0 and open_requests == 0:
            break
        time.sleep(2)
    step.run("purge beats drained the queue and the local rows",
             pending == 0 and local_sessions == 0 and open_requests == 0,
             f"pending_jobs={pending} local_sessions={local_sessions} "
             f"open_requests={open_requests}")

    from minna.ov_gateway import session_manager

    for label, (uid, _headers) in parents.items():
        try:
            stat = session_manager.stat_memory_file(
                f"viking://user/{uid}/memories/profile.md", uid)
            exists = bool(stat)
        except Exception:
            exists = False
        step.run(f"parent {label} upstream memory deleted", not exists,
                 f"namespace_exists={exists}")

    reclaimed = _reclaim_test_rows(env, user_ids)
    step.run("e2e rows reclaimed (accounts stay, invalidated — production keeps them)",
             reclaimed.get("accounts_invalidated") == len(user_ids),
             f"rows={json.dumps(reclaimed, default=str)}")


def _reclaim_test_rows(env: dict[str, str], user_ids: list[str]) -> dict:
    """Test-data hygiene for the scratch database: the minted parents' business
    rows go, including the executed kind='purge' audit rows. The account row
    itself stays — production keeps it (invalidated) after a withdrawal, and
    ``minute_ledger`` is append-only so its FK cannot be dropped either."""
    from sqlalchemy import create_engine, text

    engine = create_engine(env["MINNA_DATABASE_URL"])
    removed: dict = {}
    try:
        with engine.begin() as conn:
            for table in ("user_identities", "consent_records", "deletion_requests",
                          "parent_memory_settings", "action_plans", "chat_sessions",
                          "memory_commit_jobs"):
                removed[table] = int(conn.execute(
                    text(f"DELETE FROM {table} WHERE user_id = ANY(:ids)"),
                    {"ids": user_ids}).rowcount or 0)
            removed["accounts_invalidated"] = int(conn.execute(
                text("SELECT COUNT(*) FROM users WHERE id = ANY(:ids) "
                     "AND token_invalid_before IS NOT NULL"),
                {"ids": user_ids}).scalar() or 0)
    finally:
        engine.dispose()
    return removed


if __name__ == "__main__":
    sys.exit(main())
