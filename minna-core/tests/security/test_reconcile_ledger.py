"""Wave 5 M2 · reconcile_ledger.py 自身测试（纯内存，不依赖外部服务）。

覆盖：链条重放一致 / 越扣截断（max(0, ...) 写入规则）/ 篡改余额检出 /
重复幂等键与重复行 id 检出 / CLI 子进程端到端（stdout JSON + 退出码）。
"""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import subprocess
import sys

import pytest

from minna.shared.store import default_store

_SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "reconcile_ledger.py"
_spec = importlib.util.spec_from_file_location("reconcile_ledger", _SCRIPT)
reconcile = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(reconcile)


def _append(user_id: str, delta: int, event: str, ref: str, key: str, balance: int | None = None):
    row = default_store.append_ledger(
        user_id=user_id,
        school_id="sz_pilot",
        delta_seconds=delta,
        event_type=event,
        ref_id=ref,
        idempotency_key=key,
    )
    if balance is not None:  # 模拟越权 UPDATE：直接改写余额快照
        row["balance_after_seconds"] = balance
    return row


def test_replay_consistent_chain_matches_final_balance():
    rows = [
        {"id": "r1", "user_id": "u1", "delta_seconds": 1200, "balance_after_seconds": 1200,
         "event_type": "monthly_grant", "idempotency_key": "k1", "created_at": "t1"},
        {"id": "r2", "user_id": "u1", "delta_seconds": -300, "balance_after_seconds": 900,
         "event_type": "session_deduct", "idempotency_key": "k2", "created_at": "t2"},
    ]
    result = reconcile.replay_user(rows)
    assert result["consistent"] is True
    assert result["sum_delta_seconds"] == 900
    assert result["final_balance_seconds"] == 900


def test_replay_clamped_overdraft_is_still_consistent():
    """写入规则是 max(0, balance + delta)：越扣到 0 不算违规。"""
    rows = [
        {"id": "r1", "user_id": "u2", "delta_seconds": 1200, "balance_after_seconds": 1200,
         "event_type": "monthly_grant", "idempotency_key": "k1", "created_at": "t1"},
        {"id": "r2", "user_id": "u2", "delta_seconds": -5000, "balance_after_seconds": 0,
         "event_type": "session_deduct", "idempotency_key": "k2", "created_at": "t2"},
    ]
    result = reconcile.replay_user(rows)
    assert result["consistent"] is True
    assert result["final_balance_seconds"] == 0


def test_tampered_balance_snapshot_is_flagged():
    rows = [
        {"id": "r1", "user_id": "u3", "delta_seconds": 1200, "balance_after_seconds": 1200,
         "event_type": "monthly_grant", "idempotency_key": "k1", "created_at": "t1"},
        {"id": "r2", "user_id": "u3", "delta_seconds": -300, "balance_after_seconds": 999999,
         "event_type": "session_deduct", "idempotency_key": "k2", "created_at": "t2"},
    ]
    result = reconcile.replay_user(rows)
    assert result["consistent"] is False
    assert result["violations"][0]["type"] == "balance_chain_break"
    assert result["violations"][0]["actual_balance_after"] == 999999


def test_duplicate_idempotency_key_and_row_id_traces():
    rows = [
        {"id": "r1", "user_id": "u4", "delta_seconds": 1200, "balance_after_seconds": 1200,
         "event_type": "manual_topup", "idempotency_key": "manual_topup:p1", "created_at": "t1"},
        {"id": "r1", "user_id": "u4", "delta_seconds": 1200, "balance_after_seconds": 2400,
         "event_type": "manual_topup", "idempotency_key": "manual_topup:p1", "created_at": "t2"},
    ]
    traces = reconcile.find_duplicate_keys(rows)
    types = {t["type"] for t in traces}
    assert "duplicate_idempotency_key" in types
    assert "duplicate_row_id" in types


def test_memory_backend_end_to_end_ok_and_tamper_detected(capsys):
    default_store.append_ledger(
        user_id="u_rec", school_id="sz_pilot", delta_seconds=1200,
        event_type="monthly_grant", ref_id="initial_grant", idempotency_key="grant:u_rec:initial",
    )
    default_store.append_ledger(
        user_id="u_rec", school_id="sz_pilot", delta_seconds=-300,
        event_type="session_deduct", ref_id="ses_rec", idempotency_key="session_deduct:ses_rec",
    )

    report = reconcile.build_report("memory")
    assert report["ok"] is True
    assert report["users_checked"] == 1
    assert report["entries_checked"] == 2
    assert report["violations"] == []
    assert report["per_user"][0]["final_balance_seconds"] == 900

    # 模拟越权 UPDATE 后必须报警且退出码 1。
    _append("u_rec", -100, "session_deduct", "ses_rec2", "session_deduct:ses_rec2", balance=123456)
    tampered = reconcile.build_report("memory")
    assert tampered["ok"] is False
    assert any(v["type"] == "balance_chain_break" for v in tampered["violations"])
    assert reconcile.main(["--backend", "memory"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["exit_code"] == 1


def test_cli_subprocess_empty_memory_store_exit_zero():
    """子进程端到端：全新内存账本 -> stdout JSON 报告 + 退出码 0。"""
    env = dict(os.environ)
    env.pop("MINNA_STORE_BACKEND", None)
    env["PYTHONPATH"] = str(_SCRIPT.parents[1])
    proc = subprocess.run(
        [sys.executable, str(_SCRIPT), "--backend", "memory"],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["tool"] == "reconcile_ledger"
    assert report["backend"] == "memory"
    assert report["ok"] is True
    assert report["exit_code"] == 0


def test_reconcile_rows_reports_violation_counts():
    bad_rows = [
        {"id": "r1", "user_id": "u5", "delta_seconds": 600, "balance_after_seconds": 600,
         "event_type": "monthly_grant", "idempotency_key": "g1", "created_at": "t1"},
        {"id": "r2", "user_id": "u5", "delta_seconds": -100, "balance_after_seconds": 400,
         "event_type": "session_deduct", "idempotency_key": "d1", "created_at": "t2"},
    ]
    body = reconcile.reconcile_rows(bad_rows, "memory")
    assert body["users_checked"] == 1
    assert body["consistent_users"] == 0
    assert body["violations"]
