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

Usage (usually via run_eval, also fine standalone):

    cd minna-core && ../cv-engine/.venv/bin/python -m evals.retrieval_probe \
        --golden evals/datasets/retrieval_golden.yaml \
        --tree-minna-core /path/to/other/tree/minna-core \
        --gateway-base http://127.0.0.1:18110 --internal-token-env MINNA_CORE_INTERNAL_TOKEN \
        --selfhost-base http://127.0.0.1:1933 --out /tmp/probe_tested.json

Output JSON carries the question sha256 (never the raw question text) plus the
top URIs, latency and mode per question.
"""
from __future__ import annotations

import argparse
import hashlib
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


async def _probe_one(knowledge, question: str, gateway_base: str, selfhost_base: str,
                     internal_token: str) -> dict[str, Any]:
    """One golden question through the tree's deep retrieval (advice stage gate)."""
    _install_drill_recorder(knowledge)
    _DRILL_SEEN.clear()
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
            "dr_minna_hit": bool(getattr(result, "dr_minna_hit", False))}


def run_probe(golden_path: str | Path, tree_minna_core: str | None,
              gateway_base: str, selfhost_base: str,
              internal_token: str = "") -> dict[str, Any]:
    """Probe every golden question; returns the layer payload (no raw questions)."""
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
    args = parser.parse_args()

    token = args.internal_token or os.environ.get(INTERNAL_TOKEN_ENV, "")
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
