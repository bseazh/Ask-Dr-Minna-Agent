#!/usr/bin/env python
"""Judge-call latency probe for the merged dialogue judgment (Phase 3, F5).

Why: the 0.8s default ``MINNA_ROUTER_TIMEOUT_S`` was set from the brain
first-response baseline, and the review found the light-model judgment
latency numbers (qwen-turbo ~0.8s, qwen-flash ~0.9s medians) were a single
unreproducible measurement. This probe times the REAL judgment call
(``guideline_router._ask_router_llm`` with the real ``build_judge_prompt``)
n times against the configured DashScope endpoint and prints the median plus
the spread, so the budget decision is reproducible before
``MINNA_ROUTER_ENABLED`` is switched on in a deployment.

Credentials come from the environment only (``DASHSCOPE_BASE_URL`` /
``DASHSCOPE_API_KEY``, judge model from ``MEMORY_LLM_MODEL`` || ``LLM_MODEL``
|| qwen-turbo — the same resolution the brain uses at runtime). The prompt
uses a synthetic placeholder turn, so no real dialogue text is sent and
nothing is logged; the report carries timings and counts only.

Usage (from the repository root, with the cv-engine venv):

    cd minna-core && PYTHONPATH=. \
        DASHSCOPE_BASE_URL=… DASHSCOPE_API_KEY=… \
        ../cv-engine/.venv/bin/python scripts/router_judge_latency_probe.py \
        --n 9 --model qwen-flash

Exit code 0 when every call was measured; 2 on a configuration error; 1 when
any call failed (the failing call count is reported).
"""
from __future__ import annotations

import argparse
import asyncio
import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from minna.brain import guideline_router as gr  # noqa: E402
from minna.brain import state_machine as sm  # noqa: E402

# Synthetic probe turn — placeholder words, never a real parent line.
PROBE_UTTERANCE = "孩子今年六岁了，最近总是发脾气"
PROBE_CONTEXT_LINES = ["家长:孩子今年六岁了", "周博士:我们先聊聊他最近的表现"]


async def _probe_once(state) -> tuple[bool, float, str]:
    """One timed judgment call. Returns (ok, elapsed_seconds, failure_kind)."""
    messages = gr.build_judge_prompt(state, PROBE_UTTERANCE, PROBE_CONTEXT_LINES)
    started = time.monotonic()
    try:
        payload = await gr._ask_router_llm(messages)
    except Exception as exc:  # noqa: BLE001 - the probe reports, never raises
        return False, time.monotonic() - started, type(exc).__name__
    elapsed = time.monotonic() - started
    if not isinstance(payload, dict):
        return False, elapsed, "unparseable_body"
    return True, elapsed, ""


async def _run(n: int, pause_s: float) -> int:
    base = os.environ.get("DASHSCOPE_BASE_URL", "").strip()
    key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if not base or not key:
        print("config error: DASHSCOPE_BASE_URL / DASHSCOPE_API_KEY must be set (env only, never printed)")
        return 2
    model = gr.router_model_name()
    budget = gr.router_timeout_s()
    state = sm.get_or_create("probe-judge-latency")
    state.stage = sm.STAGE_1

    # One untimed warm-up call so the first measured sample does not pay the
    # connection/TLS setup (the same warm path a live brain has).
    ok, _, failure = await _probe_once(state)
    if not ok:
        print(f"config error: the warm-up call failed ({failure}); check the endpoint/model env")
        return 2

    timings: list[float] = []
    failures: list[str] = []
    for index in range(n):
        ok, elapsed, failure = await _probe_once(state)
        if ok:
            timings.append(elapsed)
            print(f"sample {index + 1}/{n}: {elapsed * 1000:.0f}ms")
        else:
            failures.append(failure)
            print(f"sample {index + 1}/{n}: FAILED ({failure}) after {elapsed * 1000:.0f}ms")
        if pause_s and index + 1 < n:
            await asyncio.sleep(pause_s)

    if not timings:
        print(f"result: all {n} calls failed; nothing to summarize")
        return 1
    timings_ms = sorted(t * 1000 for t in timings)
    median = statistics.median(timings)
    verdict = "fits" if median < budget else "EXCEEDS"
    print(
        f"result: model={model} n={n} ok={len(timings)} failed={len(failures)} "
        f"median={median * 1000:.0f}ms p10={timings_ms[max(0, int(len(timings_ms) * 0.1) - 1)]:.0f}ms "
        f"max={timings_ms[-1]:.0f}ms budget_s={budget:.2f} -> {verdict} the default budget"
    )
    if verdict == "EXCEEDS":
        print(
            "advice: raise MINNA_ROUTER_TIMEOUT_S to ~1.5 or pick a faster judge model "
            "(MEMORY_LLM_MODEL); a judgment that loses to its own timeout voids the switch"
        )
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--n", type=int, default=7, help="measured calls (default 7)")
    parser.add_argument("--pause", type=float, default=0.2,
                        help="seconds between calls (default 0.2, keeps the probe off rate limits)")
    args = parser.parse_args(argv)
    if args.n < 1:
        parser.error("--n must be >= 1")
    return asyncio.run(_run(args.n, max(0.0, args.pause)))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
