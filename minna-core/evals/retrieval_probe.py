"""Retrieval-layer probe: one probe, two trees (Phase 4, plan 步骤 4.3 / Spec D-10).

The SAME question set (``datasets/retrieval_golden.yaml``) is pushed through the
deep-retrieval entry point of whichever tree is under test:

- tested tree (this repo): ``retrieve_context_deep(..., ov_gateway_base=...)`` —
  every call rides the trusted gateway inside the business API;
- baseline tree (worktree @75756b9): the same entry point takes
  ``ov_selfhost_base=...`` and dials the self-host OpenViking directly.

The tree is chosen at process start: ``run_eval`` spawns this module as a
subprocess with ``--tree-minna-core <path>`` and the tree path is inserted at
``sys.path[0]`` BEFORE ``minna`` is first imported, so ``minna.brain.knowledge``
resolves to the tree under test while ``evals.*`` keeps coming from this
package. That is the PYTHONPATH tree switch the plan calls for, without ever
importing both trees into one process.

Recall@3 needs the URIs of the top-3 slots; ``RetrievalResult.citations`` is
deliberately leak-free (no ``viking://`` URI), so the probe wraps the tree's
``_drill_hit`` and records the URI of every hit that actually entered the
drill-down — exactly the top-3 slots, whatever internal field names the tree
uses for its hits.

OV-P3 sweep (plan 3.2 / 设计 6.1, T-12): the same entry point now also runs the
four-step judgement matrix —

- ``--sweep-k 1..8``     re-runs the tree's own slot selection per K so the
  Recall@K curve measures "what WOULD the top-K context recall", including K
  beyond the production 3 slots;
- ``--ablate-matrix``    the 6 bias configurations (M0..M5) applied through the
  tree's ``MINNA_EVAL_*`` knobs — a pre-OV-P3 tree ignores them and every
  config collapses to M0 (``ablation_effective: false`` says so in the output);
- ``--judge-relevance``  the AI judge grades every delivered citation card
  0 / 0.5 / 1 so noise slices cannot prop up a recall number;
- ``--out-md``           the human ``retrieval_sweep.md`` (S3) with the K
  curve, budget accounting, ablation matrix, judge scores and the
  deterministic 6.2/6.3 decision verdicts.

Usage (usually via run_eval, also fine standalone):

    cd minna-core && ../cv-engine/.venv/bin/python -m evals.retrieval_probe \
        --golden evals/datasets/retrieval_golden.yaml \
        --gateway-base http://127.0.0.1:18110 --internal-token-env MINNA_CORE_INTERNAL_TOKEN \
        --selfhost-base http://127.0.0.1:1933 --out /tmp/probe_tested.json

Output JSON carries the question sha256 (never the raw question text) plus the
top URIs, latency and mode per question.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import inspect
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import yaml

THIS_MINNA_CORE = Path(__file__).resolve().parents[1]

GATEWAY_BASE_ENV = "MINNA_OV_GATEWAY_BASE"
INTERNAL_TOKEN_ENV = "MINNA_CORE_INTERNAL_TOKEN"
SELFHOST_BASE_ENV = "OPENVIKING_SELFHOST_API_BASE"
DEFAULT_GATEWAY_BASE = "http://127.0.0.1:18110"
DEFAULT_SELFHOST_BASE = "http://127.0.0.1:1933"

# --- OV-P3 ablation matrix (设计 6.1 step 3) ---------------------------------
# Keys mirror the plan's config names; values are the MINNA_EVAL_* overrides.
ABLATION_CONFIGS: dict[str, dict[str, Any]] = {
    "M0_baseline":      {"pin": 2, "prioritize": True, "boost": True},
    "M1_pin1":          {"pin": 1, "prioritize": True, "boost": True},
    "M2_no_pin":        {"pin": 0, "prioritize": True, "boost": True},
    "M3_no_prioritize": {"pin": 0, "prioritize": False, "boost": True},
    "M4_no_boost":      {"pin": 2, "prioritize": True, "boost": False},
    "M5_all_off":       {"pin": 0, "prioritize": False, "boost": False},
}
DR_MINNA_SLUG = "dr-minna-library-xian-lian-xin-zai-jiao-lu"


def load_golden(path: str | Path) -> list[dict[str, Any]]:
    """Golden questions in dataset order; returns the raw YAML list."""
    with open(path, encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    return list(data.get("questions") or [])


def _import_tree_knowledge(tree_minna_core: str | None):
    """Import the tree's ``minna.brain.knowledge`` (tree path wins over ours).

    The subprocess has not imported ``minna`` yet, so putting the tree's
    ``minna-core`` first is enough — ``evals.*`` keeps resolving to this
    package (already in ``sys.modules`` as ``__main__``).
    """
    if tree_minna_core:
        sys.path.insert(0, str(Path(tree_minna_core).resolve()))
    import minna.brain.knowledge as knowledge  # noqa: PLC0415 - deliberately late

    return knowledge


# URI recorder installed ONCE per probe process (re-installing per question
# would stack wrappers around the tree's ``_drill_hit``).
_DRILL_SEEN: list[dict[str, str]] = []


def _install_drill_recorder(knowledge) -> None:
    """Record the URI of every hit entering the drill-down (the top-3 slots).

    Both trees pass the hit dict somewhere in ``_drill_hit``'s positional
    arguments, so the wrapper locates it instead of pinning a signature.
    """
    if getattr(knowledge, "_evals_drill_recorder_installed", False):
        return
    original = knowledge._drill_hit

    async def wrapper(*args, **kwargs):
        hit = next((a for a in args if isinstance(a, dict)), None) or {}
        _DRILL_SEEN.append({"uri": str(hit.get("uri") or ""), "score": str(hit.get("score") or "")})
        return await original(*args, **kwargs)

    knowledge._drill_hit = wrapper
    knowledge._evals_drill_recorder_installed = True  # type: ignore[attr-defined]


# Selection capture (OV-P3): the last ``_select_slots`` call's inputs, so the
# sweep can re-run the tree's own selection at K > production slots.
_SELECT_CAPTURE: dict[str, Any] = {}


def _install_select_capture(knowledge) -> bool:
    """Capture the (dr, rest) inputs of the tree's slot fill. False on an old
    tree without ``_select_slots`` (nothing to capture, sweep degrades)."""
    if getattr(knowledge, "_evals_select_capture_installed", False):
        return True
    original = getattr(knowledge, "_select_slots", None)
    if original is None:
        return False

    @functools.wraps(original)  # keep the real signature visible: _reselect_at_k
    # introspects ``inspect.signature(knowledge._select_slots)`` to decide
    # whether the tree takes ``dr_pin_slots``/``prioritize`` — a bare
    # ``(*args, **kwargs)`` wrapper used to shadow it and silently emptied the
    # re-selection for every non-M0 ablation config.
    def wrapper(*args, **kwargs):
        out = original(*args, **kwargs)
        _SELECT_CAPTURE.clear()
        _SELECT_CAPTURE.update({"args": args, "kwargs": dict(kwargs),
                                "selected": [str(h.get("uri") or "") for h in out]})
        return out

    knowledge._select_slots = wrapper
    knowledge._evals_select_capture_installed = True  # type: ignore[attr-defined]
    return True


def _tree_supports_knobs(knowledge) -> bool:
    """True when the tree's deep entry point takes the OV-P3 bias arguments."""
    try:
        code = knowledge.retrieve_context_deep.__code__.co_varnames
    except AttributeError:  # noqa: PERF203 - callable but not a plain function
        return False
    return "dr_minna_pin_slots" in code


def _reselect_at_k(knowledge, k: int, knobs: dict[str, Any]) -> list[str]:
    """The tree's own selection re-run at ``max_slots=k`` under one config."""
    dr, rest = _SELECT_CAPTURE.get("args", ((), ()))[:2]
    if not _SELECT_CAPTURE:
        return []
    params = inspect.signature(knowledge._select_slots).parameters
    kwargs = dict(_SELECT_CAPTURE.get("kwargs") or {})
    kwargs["max_slots"] = k
    if "dr_pin_slots" in params:
        kwargs["dr_pin_slots"] = int(knobs.get("pin", 0)) if int(knobs.get("pin", 0)) > 0 \
            else int(kwargs.get("dr_pin_slots", 2))
        if "prioritize" in params:
            kwargs["prioritize"] = bool(knobs.get("prioritize", True))
    elif int(knobs.get("pin", 2)) != 2 or not knobs.get("prioritize", True):
        return []  # pre-OV-P3 tree: only the M0-equivalent re-selection exists
    try:
        return [str(h.get("uri") or "") for h in knowledge._select_slots(dr, rest, **kwargs)]
    except TypeError:
        kwargs.pop("dr_pin_slots", None)
        kwargs.pop("prioritize", None)
        return [str(h.get("uri") or "") for h in knowledge._select_slots(dr, rest, **kwargs)]


_KNOB_ENV_MAP = ("pin", "prioritize", "boost")  # ablation knob names (设计 6.1)

DEFAULT_GOLDEN = str(THIS_MINNA_CORE / "evals/datasets/retrieval_golden.yaml")

# the tree module the sweep re-runs ``_select_slots`` against (set in run_sweep)
_KNOWLEDGE: Any = None


def _apply_config_env(knowledge, config: dict[str, Any]) -> list[tuple[str, str | None]]:
    """Set the ``MINNA_EVAL_*`` overrides for one ablation config.

    Returns the (env_name, previous) pairs so the caller can restore the
    process environment byte-for-byte after the pass.
    """
    names = {
        "pin": getattr(knowledge, "EVAL_DR_MINNA_PIN_SLOTS_ENV", "MINNA_EVAL_DR_MINNA_PIN_SLOTS"),
        "prioritize": getattr(knowledge, "EVAL_PRIORITIZE_DR_MINNA_ENV", "MINNA_EVAL_PRIORITIZE_DR_MINNA"),
        "boost": getattr(knowledge, "EVAL_ENABLE_DR_MINNA_BOOST_ENV", "MINNA_EVAL_ENABLE_DR_MINNA_BOOST"),
    }
    undo: list[tuple[str, str | None]] = []
    for key, name in names.items():
        undo.append((name, os.environ.get(name)))
        os.environ[name] = {"pin": str, "prioritize": str, "boost": str}[key](
            int(config[key]) if key == "pin" else ("1" if config[key] else "0"))
    return undo


def _restore_env(undo: list[tuple[str, str | None]]) -> None:
    for name, previous in undo:
        if previous is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = previous


async def _probe_one(knowledge, question: str, gateway_base: str, selfhost_base: str,
                     internal_token: str, knobs: dict[str, Any] | None = None) -> dict[str, Any]:
    """One golden question through the tree's deep retrieval (advice stage gate)."""
    _install_drill_recorder(knowledge)
    _install_select_capture(knowledge)
    _DRILL_SEEN.clear()
    _SELECT_CAPTURE.clear()
    kwargs: dict[str, Any] = {
        "channel": "text",
        "stage": "stage_4_advice",
        "kb_fallback_mode": "selfhosted",
        "latency_log": os.environ.get("EVAL_OV_LATENCY_LOG", ""),
    }
    signature_terms = vars(knowledge).get("retrieve_context_deep").__code__.co_varnames
    if "ov_gateway_base" in signature_terms:
        kwargs["ov_gateway_base"] = gateway_base
        os.environ.setdefault(GATEWAY_BASE_ENV, gateway_base)
        if internal_token:
            os.environ[INTERNAL_TOKEN_ENV] = internal_token
    if "ov_selfhost_base" in signature_terms:
        kwargs["ov_selfhost_base"] = selfhost_base
    if knobs:
        # OV-P3 bias overrides (argument form preferred, env form as fallback
        # for trees whose knobs are env-only).
        if "dr_minna_pin_slots" in signature_terms:
            kwargs["dr_minna_pin_slots"] = int(knobs["pin"])
            kwargs["prioritize_dr_minna"] = bool(knobs["prioritize"])
            kwargs["enable_dr_minna_boost"] = bool(knobs["boost"])
    started = time.monotonic()
    try:
        result = await knowledge.retrieve_context_deep(question, **kwargs)
    except Exception as exc:  # noqa: BLE001 - a probe failure is a data point
        return {"error": f"{type(exc).__name__}", "top_uris": [], "latency_ms": -1, "mode": "error"}
    latency_ms = int((time.monotonic() - started) * 1000)
    uris = [item["uri"] for item in _DRILL_SEEN if item["uri"]]
    mode = "gateway" if kwargs.get("ov_gateway_base") else "direct"
    return {"top_uris": uris[:3], "latency_ms": latency_ms, "mode": mode,
            "context_chars": len(getattr(result, "context_text", "") or ""),
            "dr_minna_hit": bool(getattr(result, "dr_minna_hit", False)),
            "citations": [dict(c) for c in (getattr(result, "citations", None) or [])]}


def _judge_rows(rows: list[dict[str, Any]], golden: list[dict[str, Any]]) -> int:
    """Grade every delivered citation card of one probe pass (in place).

    Returns the number of judge calls that actually succeeded; failures leave
    the card ungraded (the summary reports ``judged`` separately).
    """
    from evals import judge

    if not judge.judge_available():
        return 0
    question_by_id = {str(item.get("id")): str(item.get("question") or "") for item in golden}
    ok = 0
    for row in rows:
        question = question_by_id.get(str(row.get("id")), "")
        verdicts = []
        for card in row.get("citations") or []:
            verdict = judge.judge_citation_relevance(question, card)
            if verdict is not None:
                ok += 1
            verdicts.append(verdict or {"score": None, "verdict": "unavailable",
                                        "kind": "citation_relevance"})
        row["judge"] = verdicts
    return ok


def run_probe(golden_path: str | Path, tree_minna_core: str | None,
              gateway_base: str, selfhost_base: str,
              internal_token: str = "") -> dict[str, Any]:
    """Probe every golden question; returns the layer payload (no raw questions).

    Kept byte-compatible for ``run_eval``: same signature, same top-level keys,
    same per-row ``top_uris`` (top-3). OV-P3 adds the sweep fields alongside.
    """
    import asyncio

    questions = load_golden(golden_path)
    knowledge = _import_tree_knowledge(tree_minna_core)
    rows: list[dict[str, Any]] = []
    for item in questions:
        question = str(item.get("question") or "")
        row = {
            "id": item.get("id"),
            "category": item.get("category", ""),
            "expected_books": list((item.get("expected") or {}).get("books") or []),
            "question_sha256": hashlib.sha256(question.encode("utf-8")).hexdigest(),
        }
        if not question:
            row.update({"error": "empty_question", "top_uris": [], "latency_ms": -1})
        else:
            row.update(asyncio.run(_probe_one(knowledge, question, gateway_base,
                                              selfhost_base, internal_token)))
        rows.append(row)
    return {"tree_minna_core": str(Path(tree_minna_core).resolve()) if tree_minna_core
            else str(THIS_MINNA_CORE.resolve()),
            "gateway_base": gateway_base, "selfhost_base": selfhost_base,
            "questions": len(rows), "rows": rows}


# ---------------------------------------------------------------------------
# OV-P3 sweep (设计 6.1): K curve + ablation matrix + AI judge + decision
# ---------------------------------------------------------------------------

def parse_sweep_k(spec: str) -> list[int]:
    """``1..8`` → [1..8]; ``3`` → [3]; ``1,3,5`` → [1,3,5]."""
    spec = (spec or "3").strip()
    if ".." in spec:
        lo, _, hi = spec.partition("..")
        return list(range(int(lo), int(hi) + 1))
    return [int(part) for part in spec.split(",") if part.strip()]


def run_sweep(golden_path: str | Path, tree_minna_core: str | None,
              gateway_base: str, selfhost_base: str, internal_token: str = "",
              *, ks: list[int] | None = None, ablate: bool = False,
              judge_relevance: bool = False, phase: str = "sweep",
              account: str = "") -> dict[str, Any]:
    """The four-step judgement matrix over the golden set (设计 6.1).

    One process, one tree, N configs: each config runs the golden set through
    the tree's deep retrieval with its ``MINNA_EVAL_*`` overrides applied
    around every question (the tree resolves knobs at call time), then the
    tree's OWN ``_select_slots`` is re-run per K to build the Recall@K curve.
    The raw question text never enters the payload — ids and sha256 only.
    """
    import asyncio

    from evals import metrics

    ks = sorted(set(ks or [3]))
    golden = load_golden(golden_path)
    knowledge = _import_tree_knowledge(tree_minna_core)
    global _KNOWLEDGE
    _KNOWLEDGE = knowledge
    knobs_supported = _tree_supports_knobs(knowledge)
    capture_ok = _install_select_capture(knowledge)

    config_names = list(ABLATION_CONFIGS) if ablate else ["M0_baseline"]
    configs: dict[str, Any] = {}
    for name in config_names:
        knobs = dict(ABLATION_CONFIGS[name])
        undo = _apply_config_env(knowledge, knobs) if knobs_supported else []
        rows: list[dict[str, Any]] = []
        try:
            for item in golden:
                question = str(item.get("question") or "")
                row = {
                    "id": item.get("id"),
                    "category": item.get("category", ""),
                    "expected_books": list((item.get("expected") or {}).get("books") or []),
                    "question_sha256": hashlib.sha256(question.encode("utf-8")).hexdigest(),
                }
                if not question:
                    row.update({"error": "empty_question", "top_uris": [], "latency_ms": -1})
                else:
                    outcome = asyncio.run(_probe_one(knowledge, question, gateway_base,
                                                     selfhost_base, internal_token, knobs))
                    row.update(outcome)
                    row["top_uris_by_k"] = {str(k): _reselect_at_k(knowledge, k, knobs)
                                            for k in ks}
                rows.append(row)
        finally:
            _restore_env(undo)
        judge_ok = _judge_rows(rows, golden) if judge_relevance else 0
        # top_uris_by_k keys were stringified for JSON; mirror them for metrics
        by_k_rows = {k: [{**r, "top_uris": (r.get("top_uris_by_k") or {}).get(str(k))
                                  or r.get("top_uris") or []}
                          for r in rows] for k in ks}
        curve = {str(k): metrics.recall_at_k(golden, by_k_rows[k], k) for k in ks}
        budget = {str(k): metrics.context_budget_stats(by_k_rows[k]) for k in ks}
        all_verdicts = [v for r in rows for v in (r.get("judge") or [])]
        dr_related_hits = sum(
            1 for r in rows
            if r.get("dr_minna_hit")
            and DR_MINNA_SLUG in (r.get("expected_books") or []))
        configs[name] = {
            "knobs": {**knobs, "max_slots": ks[-1]},
            "judge_calls_ok": judge_ok,
            "dr_related_hits": dr_related_hits,
            "curve": curve,
            "budget": budget,
            "judge": metrics.citation_judge_scores(all_verdicts),
            "recall_at3": (curve.get("3") or {}).get("recall_at_k"),
            "rows": rows,
        }

    payload: dict[str, Any] = {
        "phase": phase,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "tree_minna_core": str(Path(tree_minna_core).resolve()) if tree_minna_core
        else str(THIS_MINNA_CORE.resolve()),
        "gateway_base": gateway_base, "selfhost_base": selfhost_base,
        "account": account,
        "questions": len(golden),
        "ks": ks,
        "knobs_supported": knobs_supported,
        "ablation_effective": bool(ablate and knobs_supported),
        "select_capture": bool(capture_ok),
        "judge_available": judge_relevance,
        "configs": {name: {k: v for k, v in cfg.items() if k != "rows"}
                    for name, cfg in configs.items()},
        "_rows_by_config": {name: cfg["rows"] for name, cfg in configs.items()},
    }
    payload["decision"] = build_decision(payload)
    return payload


def build_decision(payload: dict[str, Any]) -> dict[str, Any]:
    """Apply 6.2 + 6.3 deterministically to the measured payload (plan 3.6)."""
    from evals import metrics

    ks = payload.get("ks") or [3]
    configs = payload.get("configs") or {}
    reference = "M0_baseline" if "M0_baseline" in configs else next(iter(configs), None)
    if not reference:
        return {"k": None, "bias": None, "note": "no configs measured"}
    curve = {int(k): configs[reference]["curve"][k] for k in configs[reference]["curve"]}
    budget_by_k = {int(k): configs[reference]["budget"][k] for k in configs[reference]["budget"]}
    judge_by_k = {k: None for k in curve}
    k_verdict = metrics.decide_k_final(curve, budget_by_k, judge_by_k)

    matrix: dict[str, dict[str, Any]] = {}
    for name, cfg in configs.items():
        b3 = (cfg.get("budget") or {}).get("3") or {}
        matrix[name] = {"recall_at3": cfg.get("recall_at3"),
                        "judge": (cfg.get("judge") or {}).get("citation_relevance")}
        if name == "M4_no_boost" and "M0_baseline" in configs:
            b0 = (configs["M0_baseline"].get("budget") or {}).get("3") or {}
            matrix[name]["latency_p50_delta_ms"] = (b0.get("latency_ms") or {}).get("p50", 0) \
                - (b3.get("latency_ms") or {}).get("p50", 0)
    dr_hits = {name: cfg.get("dr_related_hits") or 0 for name, cfg in configs.items()}
    bias_verdict = metrics.decide_bias_change(matrix, dr_hits) if len(configs) > 1 \
        else {"rule": "single_config_no_ablation", "change": "n/a"}
    book_first_entry = metrics.zero_recall_book_first_entry(
        load_golden(DEFAULT_GOLDEN) if Path(DEFAULT_GOLDEN).exists() else [],
        {int(k): [{**row, "top_uris": (row.get("top_uris_by_k") or {}).get(str(k))
                   or row.get("top_uris") or []}
                  for row in (payload.get("_rows_by_config", {}).get(reference) or [])]
         for k in ks}) if payload.get("_rows_by_config") else {}
    return {"k": k_verdict, "bias": bias_verdict,
            "reference_config": reference,
            "book_first_entry": book_first_entry,
            "recall_at3_bar": metrics.RECALL_AT3_MIN}


def _reselect_covered_rows(payload: dict[str, Any], name: str, k: int) -> tuple[int, int]:
    """(covered, total) rows of one config whose ``top_uris_by_k`` at ``k`` came
    from a real re-selection (non-empty). Empty means the sweep fell back to the
    delivered top-3 for that cell — a truncation, not a K-width measurement."""
    rows = (payload.get("_rows_by_config") or {}).get(name) or []
    covered = sum(1 for r in rows if ((r.get("top_uris_by_k") or {}).get(str(k))))
    return covered, len(rows)


def write_sweep_md(payload: dict[str, Any], path: str | Path) -> Path:
    """Render ``retrieval_sweep.md`` (S3): K curve + budget + ablation + judge + decision."""
    ks = payload.get("ks") or []
    configs = payload.get("configs") or {}
    decision = payload.get("decision") or {}
    rows_by_config = payload.get("_rows_by_config") or {}
    lines: list[str] = []
    lines.append(f"# Retrieval sweep — {payload.get('phase')} ({payload.get('generated_at')})")
    lines.append("")
    lines.append(f"- tree: `{payload.get('tree_minna_core')}`")
    lines.append(f"- gateway: `{payload.get('gateway_base')}` · OV account: "
                 f"`{payload.get('account') or 'n/a'}`")
    lines.append(f"- golden questions: {payload.get('questions')} · K set: {ks}")
    lines.append(f"- ablation effective: **{payload.get('ablation_effective')}** · "
                 f"knobs supported: {payload.get('knobs_supported')} · "
                 f"judge grading: {payload.get('judge_available')}")
    lines.append("")

    reference = decision.get("reference_config") or next(iter(configs), "")
    ref = configs.get(reference) or {}
    lines.append(f"## Step 1 · Recall@K curve（配置 {reference}）")
    lines.append("")
    lines.append("| K | Recall@K | 命中/22 |")
    lines.append("|---:|---:|---:|")
    for k in ks:
        row = (ref.get("curve") or {}).get(str(k)) or {}
        lines.append(f"| {k} | {row.get('recall_at_k')} | {row.get('hits')}/{row.get('total')} |")
    lines.append("")
    first_entry = (decision.get("book_first_entry") or {})
    if first_entry:
        lines.append("各期望书目首次进入 top-K 的位置（5 本历史零召回书的恢复证据）：")
        lines.append("")
        lines.append("| 书 slug | 首次进入 |")
        lines.append("|---|---|")
        for slug, at in sorted(first_entry.items()):
            lines.append(f"| `{slug}` | {at} |")
        lines.append("")

    lines.append("## Step 2 · Top-K 上下文预算（配置 "
                 f"{reference}，红线 context p50 ≤ 2600 字 / latency P95 ≤ 1020ms）")
    lines.append("")
    lines.append("| K | context p50 | context p95 | context max | latency p50 | latency p95 | latency max |")
    lines.append("|---:|---:|---:|---:|---:|---:|---:|")
    for k in ks:
        b = (ref.get("budget") or {}).get(str(k)) or {}
        cc = b.get("context_chars") or {}
        lm = b.get("latency_ms") or {}
        lines.append(f"| {k} | {cc.get('p50')} | {cc.get('p95')} | {cc.get('max')} "
                     f"| {lm.get('p50')} | {lm.get('p95')} | {lm.get('max')} |")
    lines.append("")
    context_p50_3 = (((ref.get("budget") or {}).get("3") or {}).get("context_chars") or {}).get("p50")
    if ks and max(ks) > 3 and context_p50_3:
        lines.append(f"> ⚠ 预算口径警示：本表 context 列是实跑交付宽度（探针单轮只交付 K=3 的上下文）在全部 "
                     f"K 行上的复制，**不是各 K 的真实投放宽度**；latency 列同理。按 {reference} p50 "
                     f"{context_p50_3} 字（3 席）折算每席 ≈{round(context_p50_3 / 3)} 字，"
                     f"K=4 投放 ≈{round(context_p50_3 / 3 * 4)} 字——将突破 2600 字红线。"
                     f"K>3 的预算未经实测，K=4 复议前必须按真实 K 宽度重测。")
        lines.append("")

    if len(configs) > 1:
        lines.append("## Step 3 · 三层偏置消融矩阵（6 组对照）")
        lines.append("")
        lines.append("| 配置 | pin | prioritize | boost | Recall@3 | 判 3 | 判 5 | 判 8 "
                     "| 裁判均分 | 答对/沾边/无关 | 先连心相关问命中 |")
        lines.append("|---|---:|---|---|---:|---:|---:|---:|---:|---|---:|")
        truncated: list[str] = []

        def _hit_cell(cfg_name: str, k: int, cell: dict) -> str:
            covered, total = _reselect_covered_rows(payload, cfg_name, k)
            # k=3: the fallback IS the delivered top-3, i.e. the true @3 — never a truncation.
            if k > 3 and total and covered < total:
                truncated.append(f"{cfg_name} 判{k}（重选覆盖 {covered}/{total}，其余回退实跑 top-3）")
                return f"{cell.get('hits')}\\*"
            return f"{cell.get('hits')}"

        for name, cfg in configs.items():
            knobs = cfg.get("knobs") or {}
            j = cfg.get("judge") or {}
            c3 = (cfg.get("curve") or {}).get("3") or {}
            c5 = (cfg.get("curve") or {}).get("5") or {}
            c8 = (cfg.get("curve") or {}).get("8") or {}
            dist = (f"{j.get('answers')}/{j.get('related')}/{j.get('irrelevant')}"
                    if j.get("judged") else "n/a")
            lines.append(f"| {name} | {knobs.get('pin')} | {knobs.get('prioritize')} "
                         f"| {knobs.get('boost')} | {cfg.get('recall_at3')} "
                         f"| {_hit_cell(name, 3, c3)} | {_hit_cell(name, 5, c5)} "
                         f"| {_hit_cell(name, 8, c8)} "
                         f"| {j.get('citation_relevance')} | {dist} "
                         f"| {cfg.get('dr_related_hits')} |")
        lines.append("")
        if truncated:
            lines.append("\\* 带 \\* 的格是 **top-3 截断数冒充的 @K**：该配置的重选在对应 K 上未覆盖全部问题，"
                         "缺失问题回退为实跑交付的 top-3（宽度恒 3，不是真实 @K）。"
                         "这些格**不得用作 K=4 / 偏置改法的复议依据**；判 3 与 Recall@3 是实跑真值，不受影响。"
                         "受损格：" + "；".join(truncated) + "。")
            lines.append("")

        lines.append("## Step 4 · AI 裁判引用质量（三档 0 / 0.5 / 1，temperature=0）")
        lines.append("")
        for name, cfg in configs.items():
            j = cfg.get("judge") or {}
            lines.append(f"- {name}: 均分 {j.get('citation_relevance')} "
                         f"（judged={j.get('judged')}, 直接解答={j.get('answers')}, "
                         f"沾边={j.get('related')}, 无关={j.get('irrelevant')}, "
                         f"裁判调用成功={cfg.get('judge_calls_ok')}）")
        lines.append("")

    lines.append("## 拍板（设计 6.2 / 6.3 确定性规则）")
    lines.append("")
    k_verdict = decision.get("k") or {}
    bias = decision.get("bias") or {}
    lines.append(f"- **K 终值：{k_verdict.get('k')}** — rule `{k_verdict.get('rule')}`，"
                 f"合格候选 {k_verdict.get('eligible')}，硬过滤淘汰 "
                 f"{json.dumps(k_verdict.get('rejected') or [], ensure_ascii=False)}，"
                 f"回退 {json.dumps(k_verdict.get('pullbacks') or [], ensure_ascii=False)}")
    try:
        k_chosen = int(k_verdict.get("k") or 0)
    except (TypeError, ValueError):
        k_chosen = 0
    if k_chosen > 3:
        lines.append(f"- ⚠ **K={k_chosen} 复议警示**：6.2 引擎做硬过滤用的预算是 @3 宽度复制"
                     f"（见 Step 2 警示），真实 K={k_chosen} 投放宽度未实测——按 "
                     f"{reference} 3 席 p50 折算会突破 2600 字红线。K={k_chosen} 复议前必须先按"
                     f"真实 K 宽度重测预算，再议召回收益。")
    if k_verdict.get("escalate"):
        lines.append(f"- ⚠ 升级复议：{k_verdict['escalate']}")
    lines.append(f"- **偏置改法：`{bias.get('rule')}`** — {bias.get('change')}；保留项 "
                 f"{json.dumps(bias.get('keep') or {}, ensure_ascii=False)}")
    lines.append(f"- Recall@3 达标线（AC-T2）：≥ {decision.get('recall_at3_bar')} — "
                 f"{reference} 实测 {(ref.get('curve') or {}).get('3', {}).get('recall_at_k')}")
    lines.append("")
    lines.append("> 本文件由 `evals.retrieval_probe --out-md` 自动生成；拍板结论以"
                 " `docs/plans/openviking-integration-tuning/plan.md` 3.6 回写为准。")

    out = Path(path)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--golden", default=str(THIS_MINNA_CORE / "evals/datasets/retrieval_golden.yaml"))
    parser.add_argument("--tree-minna-core", default="",
                        help="minna-core dir of the tree under test (default: this tree)")
    parser.add_argument("--gateway-base", default=os.environ.get(GATEWAY_BASE_ENV, DEFAULT_GATEWAY_BASE))
    parser.add_argument("--selfhost-base", default=os.environ.get(SELFHOST_BASE_ENV, DEFAULT_SELFHOST_BASE))
    parser.add_argument("--internal-token", default="",
                        help="gateway internal token; default env MINNA_CORE_INTERNAL_TOKEN "
                             "(never printed)")
    parser.add_argument("--out", default="", help="write the JSON payload here (default: stdout)")
    # --- OV-P3 sweep extensions (plan 3.2 / 设计 6.1) ---
    parser.add_argument("--sweep-k", default="",
                        help="Recall@K sweep, e.g. '1..8' or '3'; empty = legacy single pass at K=3")
    parser.add_argument("--ablate-matrix", action="store_true",
                        help="run the 6 bias configurations M0..M5 (设计 6.1 step 3)")
    parser.add_argument("--judge-relevance", action="store_true",
                        help="AI-judge every delivered citation card (设计 6.1 step 4)")
    parser.add_argument("--phase", default="sweep",
                        help="report tag, e.g. 'pre-reimport-baseline' / 'post-reimport'")
    parser.add_argument("--account", default="",
                        help="OpenViking account the run went through (report metadata)")
    parser.add_argument("--out-md", default="",
                        help="write the human retrieval_sweep.md here (sweep mode)")
    args = parser.parse_args()

    token = args.internal_token or os.environ.get(INTERNAL_TOKEN_ENV, "")
    if args.sweep_k or args.ablate_matrix or args.out_md:
        payload = run_sweep(args.golden, args.tree_minna_core, args.gateway_base.rstrip("/"),
                            args.selfhost_base.rstrip("/"), token,
                            ks=parse_sweep_k(args.sweep_k or "3") if args.sweep_k else [3],
                            ablate=args.ablate_matrix, judge_relevance=args.judge_relevance,
                            phase=args.phase, account=args.account)
        rows = (payload.get("_rows_by_config") or {})
        errors = [r for rs in rows.values() for r in rs if r.get("error")]
        text = json.dumps(payload, ensure_ascii=False, indent=2, default=str)
        if args.out:
            Path(args.out).write_text(text + "\n", encoding="utf-8")
        if args.out_md:
            md = write_sweep_md(payload, args.out_md)
            print(f"sweep md={md}")
        if args.out:
            summary = ", ".join(
                f"{name}: Recall@3={cfg.get('recall_at3')}"
                for name, cfg in (payload.get("configs") or {}).items())
            print(f"sweep rows={payload['questions']} configs={len(payload['configs'])} "
                  f"out={args.out}")
            print(f"recall_at3 {summary}")
            print(f"decision k={((payload.get('decision') or {}).get('k') or {}).get('k')} "
                  f"bias={((payload.get('decision') or {}).get('bias') or {}).get('rule')}")
        else:
            print(text)
        return 0 if not errors else 1

    payload = run_probe(args.golden, args.tree_minna_core, args.gateway_base.rstrip("/"),
                        args.selfhost_base.rstrip("/"), token)
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(f"probe rows={payload['questions']} out={args.out}")
    else:
        print(text)
    return 0 if all(not row.get("error") for row in payload["rows"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
