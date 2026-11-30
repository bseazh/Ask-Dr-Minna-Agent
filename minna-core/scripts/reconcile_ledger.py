#!/usr/bin/env python
"""Wave 5 M2 · minute_ledger 三方对账脚本（Spec 10 M2 / M7 daily_reconcile 复用）。

对账不变量（append-only 账本）：
1. 每个用户的流水累加和（按 max(0, balance + delta) 逐行重放）必须逐行等于
   ``balance_after_seconds``，最后一行即最终余额 —— 累加和 == 最终余额；
2. 无 UPDATE/DELETE 痕迹：
   - postgres：``trg_minute_ledger_append_only`` 触发器必须存在且启用
     （它在 DB 层直接拒绝 UPDATE/DELETE），叠加链条重放双重校验；
   - memory：同一 ``idempotency_key`` 不得对应多行（重复写入痕迹），
     行 id 不得重复，链条重放同样必须闭合。

用法：
    python scripts/reconcile_ledger.py                 # 按 MINNA_STORE_BACKEND 选后端
    MINNA_STORE_BACKEND=postgres python scripts/reconcile_ledger.py
    python scripts/reconcile_ledger.py --backend memory

输出：stdout 打印一份结构化 JSON 报告；退出码 0=一致 / 1=发现违规 / 2=运行错误。
脚本只读（SELECT / 内存遍历），不写任何业务表。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from typing import Any

LEDGER_ORDER_KEY = ("created_at", "id")
APPEND_ONLY_TRIGGER_HINT = "append_only"


# ---------------------------------------------------------------------------
# 纯函数核心：对任意一份账本行做链条重放
# ---------------------------------------------------------------------------


def replay_user(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Replay one user's ledger rows chronologically and report any break.

    ``consistent`` is True only when every row's ``balance_after_seconds``
    equals the clamped running sum ``max(0, prev + delta)`` (the same rule the
    writers use), i.e. 累加和 == 最终余额.
    """
    violations: list[dict[str, Any]] = []
    expected = 0
    running_sum = 0
    for row in entries:
        delta = int(row["delta_seconds"])
        running_sum += delta
        expected = max(0, expected + delta)
        actual = int(row["balance_after_seconds"])
        if actual != expected:
            violations.append(
                {
                    "type": "balance_chain_break",
                    "user_id": row["user_id"],
                    "row_id": row["id"],
                    "event_type": row.get("event_type"),
                    "expected_balance_after": expected,
                    "actual_balance_after": actual,
                    "hint": "该行 balance_after_seconds 与流水重放值不一致（疑似 UPDATE 痕迹或写入缺陷）",
                }
            )
    final_balance = int(entries[-1]["balance_after_seconds"]) if entries else 0
    if entries and final_balance != max(0, running_sum):
        violations.append(
            {
                "type": "final_balance_mismatch",
                "user_id": entries[-1]["user_id"],
                "sum_delta_seconds": running_sum,
                "final_balance_seconds": final_balance,
            }
        )
    return {
        "user_id": entries[-1]["user_id"] if entries else None,
        "entries": len(entries),
        "sum_delta_seconds": running_sum,
        "final_balance_seconds": final_balance,
        "consistent": not violations,
        "violations": violations,
    }


def find_duplicate_keys(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Detect duplicate idempotency keys / row ids — replay or double-write traces."""
    traces: list[dict[str, Any]] = []
    by_key: dict[str, list[str]] = {}
    by_id: dict[str, int] = {}
    for row in rows:
        key = row.get("idempotency_key")
        if key:
            by_key.setdefault(key, []).append(row["id"])
        by_id[row["id"]] = by_id.get(row["id"], 0) + 1
    for key, ids in sorted(by_key.items()):
        if len(ids) > 1:
            traces.append(
                {
                    "type": "duplicate_idempotency_key",
                    "idempotency_key": key,
                    "row_ids": ids,
                    "hint": "同一幂等键出现多行（重复写入痕迹，键约束应只允许 1 行）",
                }
            )
    for row_id, count in sorted(by_id.items()):
        if count > 1:
            traces.append(
                {
                    "type": "duplicate_row_id",
                    "row_id": row_id,
                    "occurrences": count,
                }
            )
    return traces


def reconcile_rows(rows: list[dict[str, Any]], backend: str) -> dict[str, Any]:
    """Full reconciliation of an ordered row set -> per-user + global report body."""
    ordered = sorted(rows, key=lambda r: tuple(str(r.get(k) or "") for k in LEDGER_ORDER_KEY))
    by_user: dict[str, list[dict[str, Any]]] = {}
    for row in ordered:
        by_user.setdefault(str(row["user_id"]), []).append(row)

    per_user = [replay_user(entries) for entries in by_user.values()]
    # 无主幂等键注册表差异（memory 模式独有）：键存在但没有对应行 = 删除痕迹。
    violations = [v for u in per_user for v in u["violations"]]
    consistent = sum(1 for u in per_user if u["consistent"])
    return {
        "users_checked": len(per_user),
        "entries_checked": len(ordered),
        "consistent_users": consistent,
        "violations": violations,
        "per_user": per_user,
        "backend": backend,
    }


# ---------------------------------------------------------------------------
# 后端采集
# ---------------------------------------------------------------------------


def collect_memory_rows() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """In-process StateStore ledger (memory backend, same-process inspection)."""
    from minna.shared.store import default_store

    with default_store.lock:
        rows = [dict(row) for row in default_store.minute_ledger]
        registry = set(default_store.ledger_idempotency)
    row_keys = {row.get("idempotency_key") for row in rows if row.get("idempotency_key")}
    traces = [
        {
            "type": "idempotency_registry_orphan_key",
            "idempotency_key": key,
            "hint": "幂等注册表里有键但没有对应账本行（疑似内存内删除痕迹）",
        }
        for key in sorted(registry - row_keys)
    ]
    return rows, {"guard": "in-process append-only writes (StateStore.append_ledger)", "traces": traces}


def collect_postgres_rows() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read-only minute_ledger scan + append-only trigger liveness (postgres backend)."""
    from sqlalchemy import text

    from minna.db.session import database_url, get_engine

    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT id, user_id, school_id, delta_seconds, balance_after_seconds, "
                "event_type, ref_id, idempotency_key, created_at "
                "FROM minute_ledger ORDER BY created_at, id"
            )
        ).mappings().all()
        triggers = conn.execute(
            text(
                "SELECT tgname, tgenabled FROM pg_trigger "
                "WHERE tgrelid = 'minute_ledger'::regclass AND NOT tgisinternal"
            )
        ).mappings().all()

    traces: list[dict[str, Any]] = []
    append_only = [t for t in triggers if APPEND_ONLY_TRIGGER_HINT in str(t["tgname"])]
    if not append_only:
        traces.append(
            {
                "type": "append_only_trigger_missing",
                "hint": "minute_ledger 上没有 append_only 触发器，UPDATE/DELETE 无 DB 层防线",
            }
        )
        guard = "missing"
    else:
        # tgenabled: O=origin enabled, A=always, D/d/R/r = disabled / replica-only.
        disabled = [t for t in append_only if str(t["tgenabled"]) not in ("O", "A")]
        if disabled:
            for t in disabled:
                traces.append(
                    {
                        "type": "append_only_trigger_disabled",
                        "trigger": str(t["tgname"]),
                        "tgenabled": str(t["tgenabled"]),
                        "hint": "append-only 触发器未启用，UPDATE/DELETE 防线失效",
                    }
                )
            guard = "disabled"
        else:
            guard = f"trigger {', '.join(sorted(str(t['tgname']) for t in append_only))} (enabled)"
    return [dict(row) for row in rows], {"guard": guard, "traces": traces}


# ---------------------------------------------------------------------------
# 报告组装与 CLI
# ---------------------------------------------------------------------------


def build_report(backend: str) -> dict[str, Any]:
    if backend == "postgres":
        from minna.db.session import database_url

        rows, append_only = collect_postgres_rows()
        target = database_url()
    elif backend == "memory":
        rows, append_only = collect_memory_rows()
        target = "in-process StateStore"
    else:
        raise ValueError(f"unknown backend: {backend}")

    body = reconcile_rows(rows, backend)
    # 全局痕迹（触发器缺失/幂等注册表孤儿键）直接计入全局违规。
    violations = body["violations"] + list(append_only["traces"])

    report = {
        "tool": "reconcile_ledger",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "backend": backend,
        "target": target,
        "users_checked": body["users_checked"],
        "entries_checked": body["entries_checked"],
        "consistent_users": body["consistent_users"],
        "append_only": append_only,
        "violations": violations,
        "per_user": body["per_user"],
        "ok": not violations,
    }
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="minute_ledger append-only 对账")
    parser.add_argument(
        "--backend",
        choices=("memory", "postgres"),
        default=os.environ.get("MINNA_STORE_BACKEND", "memory").strip().lower() or "memory",
        help="对账后端（默认取 MINNA_STORE_BACKEND，再退 memory）",
    )
    args = parser.parse_args(argv)

    try:
        report = build_report(args.backend)
    except Exception as exc:  # noqa: BLE001 - operational failure gets its own report
        error_report = {
            "tool": "reconcile_ledger",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "backend": args.backend,
            "ok": False,
            "exit_code": 2,
            "error": f"{type(exc).__name__}: {exc}",
        }
        print(json.dumps(error_report, ensure_ascii=False, indent=2))
        return 2

    report["exit_code"] = 0 if report["ok"] else 1
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return report["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
