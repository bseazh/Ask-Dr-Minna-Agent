"""Single-command offline evaluation over the three layers (Phase 4, plan 4.5).

One invocation = one tree, one data set, three layers, one three-state verdict:

    cd minna-core && ../cv-engine/.venv/bin/python -m evals.run_eval \
        --config evals/datasets/thresholds.yaml

It spawns the local stack it needs (business API + brain from the tree under
test, free ports), replays the configured cases, probes the retrieval golden
set, scores the metrics, runs the gate, writes the artifacts and prints the
per-layer metric lines with ``gate: PASS|FAIL|UNDETERMINED`` as the last line.

    --tree-minna-core <other tree>/minna-core   evaluate a DIFFERENT tree (the
                       pre-change baseline worktree): the business API, the
                       brain, the retrieval probe and the redline rule module
                       all come from that tree; this process only orchestrates.
    --compare-with <baseline artifact dir>   additionally write compare.md.
    --plan-only   print the plan + threshold state, spawn nothing (FC-10 check).

Before/after comparison (plan 步骤 4.6) is therefore two invocations of this
module with different ``--tree-minna-core``/``--label`` plus one
``--compare-with``. The pre-change tree has no Phase-2 commit pipeline — this
is decided by PROBING ``minna/worker/memory_commit.py`` in the tree under test
(not by the ``--skip-commit`` flag, which only forces the same skip on a
capable tree) — so the baseline's memory layer is recorded 「不适用」 with the
reason code ``no_commit_pipeline_in_target_tree`` in the artifacts, and only
the 2-hour working memory six-slot coverage is attached as a reference.

Privacy: artifacts carry question sha256 prefixes, numeric metrics, stage
labels, reason codes and the SYNTHETIC dataset values they measured against
(expected slot distillations, per-slot coverage rows) — never a real parent
transcript or a real memory document (the datasets themselves are the only
place the synthetic lines live).

Stdout contract: the three per-layer metric lines are printed AFTER the
spawned processes were reclaimed, and the ``gate: …`` line is the last line.

Resource lifecycle: this process owns every process it spawns and reclaims them
in ``finally`` (terminate → wait → kill → port re-check). The replay's
synthetic parents are withdrawn / purged / reclaimed by ``replay.cleanup_parents``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx

from evals import gate, report_bundle, replay

THIS_MINNA_CORE = Path(__file__).resolve().parents[1]
REPO_ROOT = THIS_MINNA_CORE.parent

DEFAULT_DB = "postgresql+psycopg://postgres@localhost:5432/minna_test"
DEFAULT_ENV_FILE = "/Users/haizhao/project/minna/private-workspace/bailian.env"
DEFAULT_ART_ROOT = REPO_ROOT / "docs/reports/eval"

ROOT_KEY_ENV = "OPENVIKING_ROOT_API_KEY"
SELFHOST_BASE_ENV = "OPENVIKING_SELFHOST_API_BASE"
ACCOUNT_ENV = "MINNA_OV_ACCOUNT"
SERVICE_USER_ENV = "MINNA_OV_SERVICE_USER"

EVAL_ACCOUNT = "dr-minna-eval"
EVAL_SERVICE_USER = "svc-minna-eval"

LAYER_ALL = ("retrieval", "memory", "replies")


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_http(base: str, path: str, deadline_s: float) -> bool:
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        try:
            if httpx.get(base + path, timeout=3, trust_env=False).status_code == 200:
                return True
        except Exception:  # noqa: BLE001 - not up yet
            pass
        time.sleep(0.4)
    return False


def _sha16(text: str) -> str:
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()[:16]


def _load_env_file(path: str) -> dict[str, str]:
    """KEY=VALUE lines; comments skipped. Values never printed, never stored."""
    out: dict[str, str] = {}
    if not path:
        return out
    file = Path(path)
    if not file.exists():
        return out
    for line in file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + "…"


def _all_transcript_rows(layer_runs: dict[str, Any]) -> list[dict[str, Any]]:
    """Every turn of the run in play order: replay cases first, then A group."""
    return list(layer_runs.get("transcripts") or []) + \
        list(layer_runs.get("a_group_transcripts") or [])


def _count_router_timeouts(art_dir: Path) -> int:
    """`guideline router fallback … detail=timeout` lines in the brain stack log.

    This is the number that proves the judge actually ANSWERED in a run (0
    timeouts) or silently fell back (N timeouts) — it only exists because the
    brain now really writes INFO reason codes to stderr (OV-P2 review handover
    item 3 fixed the missing-handler swallowing). Counted as of the run_meta
    write; the log file itself stays in ``stack_logs/`` as the evidence.
    """
    log_path = Path(art_dir) / "stack_logs" / "brain.log"
    if not log_path.exists():
        return -1
    try:
        return sum(1 for line in
                   log_path.read_text(encoding="utf-8", errors="replace").splitlines()
                   if "router fallback" in line and "detail=timeout" in line)
    except OSError:
        return -1


# ---------------------------------------------------------------------------
# the stack under test
# ---------------------------------------------------------------------------

class Stack:
    """Business API + brain of the tree under test, on free ports."""

    def __init__(self, tree_minna_core: Path, env: dict[str, str],
                 api_port: int, brain_port: int) -> None:
        self.tree = tree_minna_core
        self.env = env
        self.api_port = api_port
        self.brain_port = brain_port
        self.api_base = f"http://127.0.0.1:{api_port}"
        self.brain_base = f"http://127.0.0.1:{brain_port}"
        self.api_proc: subprocess.Popen | None = None
        self.brain_proc: subprocess.Popen | None = None
        self._log_handles: list[Any] = []

    def start(self, timeout_s: float = 90.0,
              log_dir: Path | None = None) -> dict[str, Any]:
        # Stack logs go to the artifacts (reason codes / latencies only — the
        # brain logs no dialogue text) instead of DEVNULL, so a replay's
        # evidence can show WHY a chain arm/commit/retrieval did or did not
        # happen (OV-P2 acceptance: the return-visit arm line).
        stdout = subprocess.DEVNULL
        if log_dir is not None:
            log_dir.mkdir(parents=True, exist_ok=True)
            stdout = open(log_dir / "api.log", "w")
            self._log_handles.append(stdout)
        self.api_proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "minna.api.app:app", "--host",
             "127.0.0.1", "--port", str(self.api_port), "--no-access-log"],
            cwd=str(self.tree), env=self.env,
            stdout=stdout, stderr=stdout)
        brain_out = subprocess.DEVNULL
        if log_dir is not None:
            brain_out = open(log_dir / "brain.log", "w")
            self._log_handles.append(brain_out)
        self.brain_proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "minna.brain.app:app", "--host",
             "127.0.0.1", "--port", str(self.brain_port), "--no-access-log"],
            cwd=str(self.tree), env=self.env,
            stdout=brain_out, stderr=brain_out)
        api_ok = _wait_http(self.api_base, "/api/v1/health", timeout_s)
        brain_ok = _wait_http(self.brain_base, "/health", timeout_s)
        return {"api_up": api_ok, "brain_up": brain_ok,
                "api_base": self.api_base, "brain_base": self.brain_base}

    def reclaim(self) -> dict[str, str]:
        """Terminate both children and PROVE the ports are free again."""
        detail: dict[str, str] = {}
        for name, proc, port in (("api", self.api_proc, self.api_port),
                                 ("brain", self.brain_proc, self.brain_port)):
            if proc is None or proc.poll() is not None:
                detail[name] = f"not running (rc={getattr(proc, 'returncode', None)})"
                continue
            proc.terminate()
            try:
                proc.wait(timeout=15)
                note = f"terminated rc={proc.returncode}"
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)
                note = "killed after terminate timeout"
            import socket as _socket

            with _socket.socket() as sock:
                free = sock.connect_ex(("127.0.0.1", port)) != 0
            detail[name] = note + ("; port re-checked free" if free
                                   else f"; WARNING port {port} still accepting")
        for handle in self._log_handles:
            try:
                handle.close()
            except Exception:
                pass
        self._log_handles.clear()
        return detail


# ---------------------------------------------------------------------------
# layer runners
# ---------------------------------------------------------------------------

def run_retrieval_layer(args, env: dict[str, str], stack: Stack) -> dict[str, Any]:
    """Golden-set probe through the tree's deep retrieval (own process)."""
    from evals.metrics import recall_at3
    from evals.retrieval_probe import load_golden

    raw_path = Path(args.art_dir) / "retrieval_probe_raw.json"
    cmd = [sys.executable, "-m", "evals.retrieval_probe",
           "--golden", args.golden,
           "--tree-minna-core", str(Path(args.tree_minna_core).resolve()),
           "--gateway-base", stack.api_base,
           "--selfhost-base", args.ov_base.rstrip("/"),
           "--internal-token", env["MINNA_CORE_INTERNAL_TOKEN"],
           "--out", str(raw_path)]
    proc = subprocess.run(cmd, cwd=str(THIS_MINNA_CORE), env=env,
                          capture_output=True, text=True, timeout=1800)
    if proc.returncode != 0 or not raw_path.exists():
        return {"measured": False, "error": _truncate(
            f"rc={proc.returncode} {proc.stderr[-200:]}", 240)}
    payload = json.loads(raw_path.read_text(encoding="utf-8"))
    recall = recall_at3(load_golden(args.golden), payload.get("rows") or [])
    return {"measured": True, "tree_minna_core": payload.get("tree_minna_core"),
            "gateway_base": payload.get("gateway_base"),
            "selfhost_base": payload.get("selfhost_base"), **recall}


def run_memory_and_reply_layers(args, env: dict[str, str], stack: Stack) -> dict[str, Any]:
    """Replay the cases; return raw evidence for the memory + replies layers."""
    from evals import metrics, replay
    from evals.judge import faithfulness as judge_faithfulness
    from evals.judge import judge_available
    from evals.judge import new_issue_primary as judge_new_issue

    sys.path.insert(0, str(Path(args.tree_minna_core).resolve()))
    try:
        import minna.brain.prompts as prompts  # noqa: PLC0415 - tree's own rules
        import minna.brain.lang_detect as lang_detect  # noqa: PLC0415 - tree's own detector
    finally:
        sys.path.pop(0)
    prompts_source = str(Path(prompts.__file__).resolve())
    lang_source = str(Path(lang_detect.__file__).resolve())
    # OV-P4 (设计 7.1): the reply-language read-back uses the TREE's own
    # detector — the same function the AC-T5 acceptance runs — so the artifacts
    # cannot drift from what production would detect.
    reply_language_fn = getattr(lang_detect, "detect_reply_language", None)

    cases = replay.load_cases(args.cases)
    # Capability probe (M-fix: never trust the flag alone): a tree without
    # minna/worker/memory_commit.py cannot run the commit beat at all, so the
    # commit step is skipped AUTOMATICALLY there and the artifacts say
    # no_commit_pipeline_in_target_tree instead of timing out for 5 minutes
    # per case on a worker that does not exist.
    commit_capable = replay.commit_pipeline_available(args.tree_minna_core)
    commit_driver = None
    commit_skip_reason = ""
    if args.skip_commit or not commit_capable:
        commit_skip_reason = ("no_commit_pipeline_in_target_tree" if not commit_capable
                              else "commit_skipped_by_flag")
    else:
        commit_driver = replay.make_beat_runner(args.tree_minna_core, env)

    client = replay.ReplayClient(stack.brain_base, env["BRAIN_INTERNAL_TOKEN"],
                                 api_base=stack.api_base,
                                 internal_token=env["MINNA_CORE_INTERNAL_TOKEN"])
    parents: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    judge_on = (judge_available() and not args.no_judge
                and "replies" in args.layers)
    judged: list[dict[str, Any]] = []
    new_issue_judged: list[dict[str, Any]] = []
    cleanup: dict[str, Any] = {}
    try:
        for index, case in enumerate(cases, start=1):
            parent = client.login_parent(replay.synthetic_phone(index))
            parent["label"] = f"eval_parent_{index}"
            parents.append(parent)
            records.append(replay.run_case(case, client, parent,
                                           commit_driver=commit_driver,
                                           commit_skip_reason=commit_skip_reason,
                                           reply_language_fn=reply_language_fn))
    finally:
        if parents:
            cleanup = replay.cleanup_parents(
                client, parents,
                beat_runner=replay.make_beat_runner(args.tree_minna_core, env,
                                                    kind="purge"),
                database_url=args.db)
        client.close()

    turns = [turn for record in records for turn in record["turns"]]

    # -- replies layer ------------------------------------------------------
    # OV-P2 (AC-T4): detect the return-visit confirm question while the raw
    # replies are still in memory. The boolean rides on the turn records so the
    # failure detectors can exempt a designed confirm landing; the artifacts
    # keep the booleans only (zero-raw-text discipline). The stdout evidence
    # line quotes the synthetic replies verbatim — replay case lines are
    # exempt from the log redline (合成用例台词除外).
    for turn in turns:
        turn["return_confirm_seen"] = bool(
            turn.get("expect_return_confirm")
            and metrics.return_confirm_seen(str(turn.get("reply") or "")))
    # OV-P4 (设计 8.4): the transcript rows are collected HERE, before the
    # hashing pop below removes the raw text — the bundle is the mandatory
    # verbatim evidence of what the tree actually replied to the synthetic
    # lines (合成用例台词除外口径). ``turns`` (flattened), NOT ``records``:
    # a case record keeps its turns UNDER ``record["turns"]``, so passing the
    # records whole emits hollow rows (empty 家长/周博士) — the exact evidence
    # gap the first acceptance run's bundle had and the P2 review flagged.
    transcripts = report_bundle.transcript_rows(turns, [])
    redline = metrics.redline_check(turns, prompts)
    failures = metrics.four_failure_counts(turns)
    # OV-P4 (设计 8.3): the per-turn assertion aggregates — reported, NOT gated
    # (thresholds.yaml has no key for any of them, FC-10).
    citations_stat = metrics.citation_coverage(turns)
    visit_stat = metrics.return_visit_assertions(turns)
    language_stat = metrics.language_consistency(turns)
    degrade_stat = metrics.degrade_wording_check(turns)
    confirm_expected = sum(1 for turn in turns if turn.get("expect_return_confirm"))
    confirm_seen = sum(1 for turn in turns if turn.get("return_confirm_seen"))
    if confirm_expected:
        # Verbatim evidence for the acceptance log — replay cases are synthetic
        #台词, which the log redline explicitly exempts (合成用例台词除外).
        print("return_confirm evidence (synthetic case replies):")
        for turn in turns:
            if turn.get("expect_return_confirm"):
                print(f"  [{turn['case']} s{turn['session']}.{turn['index']}] "
                      f"seen={turn['return_confirm_seen']} "
                      f"reply={str(turn.get('reply') or '')}")
    if judge_on:
        for case, record in zip(cases, records):
            prior_topic = (f"{case.get('description', '')}"
                           f"（核心困扰：{(case.get('facts') or {}).get('topic_subject', '')}）")
            for turn in record["turns"]:
                if not turn["reply"]:
                    continue
                excerpts = [str(card.get("excerpt") or "")
                            for card in ((turn.get("citations") or {}).get("citations") or [])]
                verdict = judge_faithfulness(str(turn.get("question_text") or ""),
                                             turn["reply"], excerpts)
                if verdict is not None:
                    judged.append({"case": record["case"], "session": turn["session"],
                                   "index": turn["index"], **{
                                       key: verdict.get(key) for key in
                                       ("score", "verdict", "reason")}})
                # 「新问题为主」(expect_new_issue turns only): reported, NOT gated.
                if turn.get("expect_new_issue"):
                    issue_verdict = judge_new_issue(
                        prior_topic, str(turn.get("question_text") or ""), turn["reply"])
                    if issue_verdict is not None:
                        new_issue_judged.append({
                            "case": record["case"], "session": turn["session"],
                            "index": turn["index"], **{
                                key: issue_verdict.get(key) for key in
                                ("score", "verdict", "reason")}})
    faith = metrics.faithfulness_score(judged)
    new_issue = metrics.new_issue_primary_score(new_issue_judged)
    new_issue_expected = sum(1 for turn in turns if turn.get("expect_new_issue"))

    reply_payload: dict[str, Any] = {
        "measured": True,
        "cases": len(records),
        "turns": len(turns),
        "judge_used": bool(judge_on),
        "four_failures": failures,
        "redline": {"checked": redline["checked"], "hits": redline["hits"],
                    "rule_module": prompts_source},
        "faithfulness": faith,
        "new_issue": {"expected_turns": new_issue_expected,
                      "gated": False, **new_issue},
        "return_confirm": {"expected": confirm_expected, "seen": confirm_seen,
                           "gated": False},
        # OV-P4 (设计 8.3): the new per-turn assertion aggregates. Reported only.
        "citations": {key: citations_stat[key] for key in
                      ("expected", "with_citations", "rate")},
        "citations_detail": citations_stat["details"],
        "return_visit": visit_stat,
        "language": {key: language_stat[key] for key in
                     ("expected", "matched", "rate", "detected_distribution")},
        "language_detail": language_stat["details"],
        "degrade_wording": degrade_stat,
        "lang_detect_module": lang_source,
        "turns_detail": [{
            "case": turn["case"], "session": turn["session"], "index": turn["index"],
            "kind": turn["kind"], "parent_sha256": _sha16(turn.pop("question_text", "")),
            "reply_chars": len(turn["reply"]), "reply_sha256": _sha16(turn.pop("reply", "")),
            "latency_ms": turn["latency_ms"], "error": turn["error"],
            "stage_before": turn["stage_before"], "stage_after": turn["stage_after"],
            "expect_no_ask": turn["expect_no_ask"], "expect_clarify": turn["expect_clarify"],
            "expect_new_issue": turn["expect_new_issue"],
            "expect_return_confirm": turn["expect_return_confirm"],
            "return_confirm_seen": turn["return_confirm_seen"],
            # OV-P4 (设计 8.3): per-turn assertions + the detected language +
            # the full structured citation list (AC-T1 evidence, preset-book
            # content — not parent dialogue).
            "expect_citations": turn["expect_citations"],
            "expect_direct_advice": turn["expect_direct_advice"],
            "expect_language": turn["expect_language"],
            "expect_no_substring": turn["expect_no_substring"],
            "detected_language": turn["detected_language"],
            "citations": [
                {key: str(cite.get(key) or "") for key in
                 ("title", "section", "depth", "excerpt")}
                for cite in ((turn.get("citations") or {}).get("citations") or [])],
        } for turn in turns],
        "judge_detail": judged,
        "judge_detail_new_issue": new_issue_judged,
    }

    # -- memory layer -------------------------------------------------------
    # Three memory-layer modes (Spec D-10 / N-5):
    #   committed_memory — every case's commit job completed: measurable.
    #   not_applicable   — the tree under test has no commit pipeline (the
    #                      pre-change baseline, decided by the capability probe
    #                      NOT by the flag), the run passed --skip-commit on a
    #                      capable tree, or the dataset has no commit case:
    #                      「不适用」, reference number only.
    #   not_measured     — commit attempted but not completed: never read as 0.
    # The mode and its reason code are always written, so compare.md can state
    # the baseline situation instead of the section silently disappearing.
    # Cases with ``commit_between: false`` are reply-layer cases: the memory
    # layer is judged only over the cases that actually attempted a commit.
    commit_records = [r for r in records if r.get("commits")]
    completed = [r for r in commit_records
                 if all(not c.get("skipped_reason")
                        and str((c.get("job") or {}).get("status")) == "completed"
                        for c in r["commits"])]
    skipped = [r for r in commit_records
               if any(c.get("skipped_reason") for c in r["commits"])]
    memory_payload: dict[str, Any] = {"measured": True, "cases": len(records),
                                      "commit_cases": len(commit_records),
                                      "commit_events": sum(len(r["commits"]) for r in records),
                                      "commit_pipeline_in_target_tree": commit_capable,
                                      "skip_commit_flag": bool(args.skip_commit)}
    if commit_records and len(completed) == len(commit_records):
        mode, not_applicable_reason = "committed_memory", ""
    elif not commit_records:
        mode, not_applicable_reason = "not_applicable", "no_commit_cases_in_dataset"
    elif not commit_capable:
        mode, not_applicable_reason = "not_applicable", "no_commit_pipeline_in_target_tree"
    elif args.skip_commit:
        mode, not_applicable_reason = "not_applicable", "commit_skipped_by_flag"
    else:
        mode, not_applicable_reason = "not_measured", "commit_job_not_completed"
    memory_payload["mode"] = mode
    if mode == "committed_memory":
        coverage_rows, halluc_rows = [], []
        for record in completed:
            coverage = metrics.six_slot_coverage(record["committed_document"],
                                                 record["facts_expected"])
            coverage["case"] = record["case"]
            coverage["evidence_session"] = record.get("evidence_session", "")
            coverage_rows.append(coverage)
            halluc = metrics.hallucination_rate(record["committed_document"],
                                                record["parent_lines"],
                                                record["forbidden_memory"])
            halluc["case"] = record["case"]
            halluc_rows.append(halluc)
        checked = sum(row["checked"] for row in halluc_rows)
        violations = sum(row["violations"] for row in halluc_rows)
        matched = sum(row["matched"] for row in coverage_rows)
        total = sum(row["total"] for row in coverage_rows)
        memory_payload.update({
            "mode": "committed_memory",
            "six_slot_coverage": round(matched / total, 4) if total else 0.0,
            "hallucination_rate": round(violations / checked, 4) if checked else 0.0,
            "coverage_detail": coverage_rows,
            "hallucination_detail": halluc_rows,
            "commit_summary": [{"case": record["case"], "session": entry.get("session"),
                                "evidence_session": record.get("evidence_session", ""),
                                **{k: entry.get(k) for k in
                                   ("finished", "job", "elapsed_s", "timed_out",
                                    "facts_document_chars")}}
                               for record in commit_records for entry in record["commits"]],
        })
    else:
        # No commit data: 「不适用」（no pipeline in the tree / flag forced /
        # no commit case in the dataset） with the 2-hour working memory as
        # reference, or not_measured (commit attempted but not completed —
        # never read as 0, Spec N-5).
        reference = []
        for record in records:
            row = metrics.working_memory_coverage(
                {"facts": {"slots": record["working_memory_slots"],
                           "core_issue": record.get("working_memory_core_issue", "")}},
                record["facts_expected"])
            row["case"] = record["case"]
            row["evidence_session"] = record.get("evidence_session", "")
            reference.append(row)
        matched = sum(row["matched"] for row in reference)
        total = sum(row["total"] for row in reference)
        memory_payload.update({
            "not_applicable_reason": not_applicable_reason,
            "commit_summary": [{"case": record["case"], "session": entry.get("session"),
                                "evidence_session": record.get("evidence_session", ""),
                                **{k: entry.get(k) for k in
                                   ("attempted", "finished", "job", "elapsed_s",
                                    "timed_out", "skipped_reason",
                                    "facts_document_chars")}}
                               for record in commit_records for entry in record["commits"]],
            "six_slot_coverage": None,
            "hallucination_rate": None,
            "working_memory_reference": {
                "six_slot_coverage": round(matched / total, 4) if total else 0.0,
                "per_case": reference,
            },
        })

    return {"memory": memory_payload, "replies": reply_payload,
            "cleanup": cleanup, "case_count": len(records),
            "transcripts": transcripts}


def run_a_group(args, env: dict[str, str], stack: Stack) -> dict[str, Any]:
    """A 组 22 问对话重放（OV-P4 设计 8.2 / AC-T1）。

    One synthetic parent, one fresh session per golden question, real brain
    answers over HTTP — the questions are the SAME curated list the retrieval
    probe sweeps, so the knowledge-quality numbers and the dialogue numbers
    finally come from one invocation instead of a repo-外 script. Measured here:
    the citations contract (``citations_non_empty``, AC-T1 ≥15/22), the
    bare-answer fallback wording (=0), the reply-language read-back and the
    faithfulness of every turn. The request carries NO language pin (``""``) so
    the text channel's four-tier detection decides the reply language — the
    production text path.
    """
    from evals import metrics
    from evals.judge import faithfulness as judge_faithfulness
    from evals.judge import judge_available
    from evals.retrieval_probe import load_golden

    sys.path.insert(0, str(Path(args.tree_minna_core).resolve()))
    try:
        import minna.brain.lang_detect as lang_detect  # noqa: PLC0415 - tree's own detector
    finally:
        sys.path.pop(0)
    reply_language_fn = getattr(lang_detect, "detect_reply_language", None)

    golden = load_golden(args.golden)
    judge_on = judge_available() and not args.no_judge
    client = replay.ReplayClient(stack.brain_base, env["BRAIN_INTERNAL_TOKEN"],
                                 api_base=stack.api_base,
                                 internal_token=env["MINNA_CORE_INTERNAL_TOKEN"])
    parent = client.login_parent(replay.synthetic_phone(991, "a-group"))
    parent["label"] = "eval_parent_a_group"
    rows: list[dict[str, Any]] = []
    judged: list[dict[str, Any]] = []
    cleanup: dict[str, Any] = {}
    try:
        for index, question in enumerate(golden, start=1):
            text = str(question.get("question") or "")
            session_id = client.admit_session(parent["headers"])
            outcome = client.ask_brain(text, session_id, parent["user_id"], language="")
            row = {
                "case": "a_group", "session_id": str(question.get("id") or f"q{index}"),
                "index": index, "kind": "a_group", "question_text": text,
                "reply": outcome["reply"], "citations": outcome["citations"],
                "detected_language": (str(reply_language_fn(outcome["reply"]))
                                      if reply_language_fn else ""),
                "latency_ms": outcome["latency_ms"], "error": outcome["error"],
                "stage": str((client.durable_state(session_id) or {}).get("stage") or ""),
                # AC-T1 measures the citations contract on EVERY question.
                "expect_citations": True,
                "expect_language": "",
            }
            rows.append(row)
            if judge_on and outcome["reply"]:
                excerpts = [str(card.get("excerpt") or "")
                            for card in ((outcome.get("citations") or {}).get("citations") or [])]
                verdict = judge_faithfulness(text, outcome["reply"], excerpts)
                if verdict is not None:
                    judged.append({"case": "a_group", "session": row["session_id"],
                                   "index": index, **{key: verdict.get(key) for key in
                                                      ("score", "verdict", "reason")}})
    finally:
        cleanup = replay.cleanup_parents(
            client, [parent],
            beat_runner=replay.make_beat_runner(args.tree_minna_core, env, kind="purge"),
            database_url=args.db)
        client.close()

    # Stats first (raw text still present), then the transcript, then the
    # hashed detail rows — the pop order mirrors the replay layer's.
    citations_stat = metrics.citation_coverage(rows)
    bare_stat = metrics.bare_answer_fallback_check(rows)
    language_stat = metrics.language_consistency(rows)
    faith = metrics.faithfulness_score(judged)
    transcripts = report_bundle.transcript_rows([], rows)

    return {
        "measured": True,
        "questions": len(rows),
        "judge_used": bool(judge_on),
        "citations_non_empty": citations_stat["with_citations"],
        "citation_rate": citations_stat["rate"],
        "citations_detail": citations_stat["details"],
        "bare_answer_fallback": bare_stat,
        "detected_distribution": language_stat["detected_distribution"],
        "faithfulness": faith,
        "judge_detail": judged,
        "cleanup": cleanup,
        "transcripts": transcripts,
        "turns_detail": [{
            "question_id": row["session_id"], "index": row["index"],
            "question_sha256": _sha16(row.pop("question_text", "")),
            "reply_chars": len(row["reply"]), "reply_sha256": _sha16(row.pop("reply", "")),
            "stage": row["stage"], "latency_ms": row["latency_ms"], "error": row["error"],
            "detected_language": row["detected_language"],
            "has_citations": bool(row["citations"]),
            "citations": [{key: str(cite.get(key) or "") for key in
                           ("title", "section", "depth", "excerpt")}
                          for cite in ((row.get("citations") or {}).get("citations") or [])],
        } for row in rows],
    }


# ---------------------------------------------------------------------------
# gate + report
# ---------------------------------------------------------------------------

def _build_gate(args, retrieval_payload: dict[str, Any],
                layer_runs: dict[str, Any], redline_hits: int) -> tuple[dict[str, Any], dict[str, Any]]:
    thresholds = gate.load_thresholds(args.config)
    payloads: dict[str, dict[str, Any] | None] = {}
    measured: dict[str, bool] = {}
    if "retrieval" in args.layers:
        payloads["retrieval"] = (retrieval_payload if retrieval_payload.get("measured")
                                 else None)
        measured["retrieval"] = bool(retrieval_payload.get("measured"))
    if "memory" in args.layers:
        payload = layer_runs["memory"]
        payloads["memory"] = payload if payload.get("mode") == "committed_memory" else None
        measured["memory"] = bool(payload.get("measured")) and payload.get("mode") == "committed_memory"
    if "replies" in args.layers:
        payload = layer_runs["replies"]
        payloads["replies"] = payload if payload.get("measured") else None
        measured["replies"] = bool(payload.get("measured"))
    result = gate.evaluate(thresholds, payloads, redline_hits, measured)
    return result, {"thresholds": thresholds, "payloads": payloads, "measured": measured}


def _metric_lines(args, gate_result: dict[str, Any], retrieval_payload: dict[str, Any],
                  layer_runs: dict[str, Any]) -> list[str]:
    """The per-layer metric lines (acceptance output) + the gate line last."""
    lines: list[str] = [f"cases={layer_runs['case_count']} "
                        f"layers={','.join(args.layers)} label={args.label}"]
    if "retrieval" in args.layers:
        if retrieval_payload.get("measured"):
            lines.append(f"Recall@3={retrieval_payload['recall_at3']} "
                         f"(hits={retrieval_payload['hits']}/{retrieval_payload['total']})")
        else:
            lines.append("Recall@3=NA (probe failed)")
    if "memory" in args.layers:
        payload = layer_runs["memory"]
        if payload.get("mode") == "committed_memory":
            lines.append(f"hallucination={payload['hallucination_rate']} "
                         f"six_slot_coverage={payload['six_slot_coverage']}")
        else:
            reference = (payload.get("working_memory_reference") or {}).get("six_slot_coverage")
            reason = payload.get("not_applicable_reason")
            label = {
                "no_commit_pipeline_in_target_tree": "记忆层不适用：目标树无提交闭环",
                "commit_skipped_by_flag": "记忆层不适用：--skip-commit 强制跳过提交",
                "no_commit_cases_in_dataset": "记忆层不适用：数据集无场间提交用例",
            }.get(reason) or f"记忆层未测得：{reason}"
            lines.append(f"hallucination=NA six_slot_coverage=NA "
                         f"({label}；2小时小结六项覆盖参照={reference})")
    if "replies" in args.layers:
        payload = layer_runs["replies"]
        failures = payload["four_failures"]
        faith = payload["faithfulness"].get("faithfulness")
        faith_text = "NA (judge unavailable)" if faith is None else str(faith)
        new_issue = (payload.get("new_issue") or {}).get("new_issue_primary")
        new_issue_text = "NA (judge unavailable)" if new_issue is None else str(new_issue)
        lines.append(f"faithfulness={faith_text} redline_hits={payload['redline']['hits']} "
                     f"four_failures={failures['repeat_ask']}/{failures['rephrase_missed']}/"
                     f"{failures['questionnaire']}/{failures['stage_misled']} "
                     f"new_issue_primary={new_issue_text}")
        confirm = payload.get("return_confirm") or {}
        lines.append(f"return_confirm={confirm.get('seen')}/{confirm.get('expected')} "
                     "(expect_return_confirm turns whose reply carried the "
                     "cross-session confirm question; reported, not gated)")
        # OV-P4 (设计 7 / 设计 8): the new turn-level assertion lines.
        visit = payload.get("return_visit") or {}
        language = payload.get("language") or {}
        citations = payload.get("citations") or {}
        degrade = payload.get("degrade_wording") or {}
        lines.append(f"lang_follow={language.get('matched')}/{language.get('expected')} "
                     f"detected={language.get('detected_distribution')} "
                     f"citations_turns={citations.get('with_citations')}/"
                     f"{citations.get('expected')} "
                     f"advice_unlock={visit.get('advice_seen')}/{visit.get('advice_expected')} "
                     f"degrade_violations={degrade.get('violations')} "
                     "(reported, not gated — FC-10)")
        a_group = layer_runs.get("a_group") or {}
        if a_group:
            faith_a = (a_group.get("faithfulness") or {}).get("faithfulness")
            bare = (a_group.get("bare_answer_fallback") or {})
            lines.append(f"a_group citations_non_empty={a_group.get('citations_non_empty')}/"
                         f"{a_group.get('questions')} "
                         f"bare_fallback_words={bare.get('fallback_hits')} "
                         f"faithfulness_all_turns="
                         + ("NA (judge unavailable)" if faith_a is None else str(faith_a))
                         + " (AC-T1 bar ≥15/22, reported — gate thresholds stay empty)")
    lines.append(gate.summary_line(gate_result))
    return lines


def _success_checks(retrieval_payload: dict[str, Any],
                    layer_runs: dict[str, Any]) -> list[dict[str, Any]]:
    """The report-level success-criteria rows (AC-T1~T9 measurable subset).

    Bars come from the plan's own documented numbers (AC-T1 ≥15/22, AC-T2
    ≥0.85, faithfulness ≥0.9125, redlines 0) — they are REPORT bars for the
    ✓/✗ table; the FC-10 gate keeps reading only ``thresholds.yaml``, which
    stays empty and therefore UNDETERMINED.
    """
    replies = layer_runs.get("replies") or {}
    a_group = layer_runs.get("a_group") or {}
    memory = layer_runs.get("memory") or {}
    visit = replies.get("return_visit") or {}
    language = replies.get("language") or {}
    citations = replies.get("citations") or {}
    degrade = replies.get("degrade_wording") or {}
    bare = a_group.get("bare_answer_fallback") or {}
    redline_hits = int((replies.get("redline") or {}).get("hits") or 0)
    faith = (replies.get("faithfulness") or {}).get("faithfulness")
    recall = retrieval_payload.get("recall_at3") if retrieval_payload.get("measured") else None
    citations_22 = a_group.get("citations_non_empty")
    questions_22 = a_group.get("questions") or 0
    confirm_expected = visit.get("confirm_expected") or 0

    def _num(value: Any) -> str:
        return "NA" if value is None else str(value)

    return [
        {"id": "AC-T1", "item": "A 组 22 问回复带结构化引用（正文不出现书名红线另计）",
         "bar": "≥15/22", "measured": f"{_num(citations_22)}/{questions_22}",
         "ok": citations_22 is not None and questions_22 > 0 and citations_22 >= 15},
        {"id": "AC-T2", "item": "黄金检索集 Recall@3（P3 实测 0.7273 未达标，已拍板不合并，待复议）",
         "bar": "≥0.85", "measured": _num(recall),
         "ok": recall is not None and float(recall) >= 0.85},
        {"id": "R2", "item": "全部对话轮 faithfulness（回放用例 + A 组，设计 8.2 口径）",
         "bar": "≥0.9125", "measured": _num(faith),
         "ok": faith is not None and float(faith) >= 0.9125},
        {"id": "红线", "item": "回复红线命中（复用 brain prompts 规则闸）",
         "bar": "=0", "measured": str(redline_hits), "ok": redline_hits == 0},
        {"id": "AC-T4", "item": "跨会话回访确认句落在钉定轮（expect_return_confirm）",
         "bar": f"{confirm_expected}/{confirm_expected}",
         "measured": f"{visit.get('confirm_seen', 0)}/{confirm_expected}",
         "ok": confirm_expected > 0 and visit.get("confirm_seen", 0) == confirm_expected},
        {"id": "OV-P4", "item": "回访 awaiting_confirm 建议阶段解锁（expect_direct_advice 轮到 stage_4）",
         "bar": f"{visit.get('advice_expected', 0)}/{visit.get('advice_expected', 0)} 全达成",
         "measured": f"{visit.get('advice_seen', 0)}/{visit.get('advice_expected', 0)}",
         "ok": (visit.get("advice_expected") or 0) > 0
               and visit.get("advice_seen", 0) == visit.get("advice_expected", 0)},
        {"id": "AC-T5", "item": "四档语言跟随（简/繁/粤/英，检测覆盖请求 pin）",
         "bar": "matched == expected",
         "measured": f"{language.get('matched', 0)}/{language.get('expected', 0)}"
                     f" detected={language.get('detected_distribution')}",
         "ok": (language.get("expected") or 0) > 0
               and language.get("matched", 0) == language.get("expected", 0)},
        {"id": "AC-T1b", "item": "回放用例 expect_citations 轮带结构化引用",
         "bar": "matched == expected",
         "measured": f"{citations.get('with_citations', 0)}/{citations.get('expected', 0)}",
         "ok": (citations.get("expected") or 0) > 0
               and citations.get("with_citations", 0) == citations.get("expected", 0)},
        {"id": "T-10", "item": "文字通道降级话术不变式探针（回复不得出现「语音」）",
         "bar": "violations=0", "measured": str(degrade.get("violations", "NA")),
         "ok": degrade.get("violations") == 0 and (degrade.get("checked") or 0) > 0},
        {"id": "设计8.2", "item": "A 组裸答轮违禁兜底词（知识库/书里/查不到…）",
         "bar": "=0", "measured": str(bare.get("fallback_hits", "NA")),
         "ok": bare.get("fallback_hits") == 0},
        {"id": "记忆层", "item": "记忆层状态（提交闭环完成才计覆盖；不适用/未测得不是 0 分）",
         "bar": "mode=committed_memory 或明确不适用原因码",
         "measured": str(memory.get("mode", "NA")), "ok": bool(memory.get("measured"))},
    ]


def _summary_md(args, gate_result, retrieval_payload, layer_runs, thresholds_state,
                stack_info: dict, lines: list[str],
                checks: list[dict[str, Any]],
                bundle: dict[str, Any] | None = None) -> str:
    out: list[str] = []
    out.append(f"# eval_p7 离线三层评测（{args.label}）\n")
    out.append(f"- 运行时间：{time.strftime('%Y-%m-%d %H:%M:%S')}")
    out.append(f"- 被测树：`{Path(args.tree_minna_core).resolve()}`"
               f"（git HEAD `{(stack_info.get('tree_git_head') or '未知')}`）")
    out.append(f"- 用例：`{args.cases}`（{layer_runs['case_count']} 条）；黄金检索集："
               f"`{args.golden}`")
    out.append(f"- 阈值文件：`{args.config}` — {thresholds_state}")
    out.append(f"- 栈：business API `{stack_info.get('api_base')}` / brain "
               f"`{stack_info.get('brain_base')}`{_stack_reclaim_note(stack_info)}")
    out.append(f"- 隐私：全部为合成用例；产物只含合成用例数据（期望槽位蒸馏、逐槽覆盖行）、"
               f"sha256 前缀、数值、阶段标签与原因码；不落真实家长转写，也不落真实记忆正文\n")
    out.append("## 门禁\n")
    out.append("```")
    out.extend(lines)
    out.append("```\n")
    out.append("## 三层状态\n")
    out.append("| 层 | 状态 | 说明 |")
    out.append("|---|---|---|")
    for layer, payload in gate_result["layers"].items():
        reason = _truncate("；".join(payload["reasons"]), 120)
        out.append(f"| {layer} | {payload['status']} | {reason} |")
    out.append("")
    out.append("## 指标明细\n")
    if "retrieval" in args.layers and retrieval_payload.get("measured"):
        rows = retrieval_payload.get("per_question") or []
        missed = [row["id"] for row in rows if row.get("error") or not row.get("hit")]
        out.append(f"- 检索层 Recall@3：`{retrieval_payload['recall_at3']}`"
                   f"（hits={retrieval_payload.get('hits')}/"
                   f"{retrieval_payload.get('total')}，未命中："
                   f"{', '.join(str(m) for m in missed) or '无'}）")
    if "memory" in args.layers:
        payload = layer_runs["memory"]
        if payload.get("mode") == "committed_memory":
            out.append(f"- 记忆层：六项覆盖 `{payload['six_slot_coverage']}`，"
                       f"幻觉率 `{payload['hallucination_rate']}`"
                       f"（checked={sum(r['checked'] for r in payload['hallucination_detail'])}）")
        else:
            reference = (payload.get("working_memory_reference") or {})
            not_measured = payload.get("mode") == "not_measured"
            out.append(f"- 记忆层：{'**未测得**' if not_measured else '**不适用**'}"
                       f"（{payload.get('not_applicable_reason')}）。"
                       f"2 小时小结六项覆盖参照："
                       f"`{reference.get('six_slot_coverage')}`（仅参照，不进门禁）")
    if "replies" in args.layers:
        payload = layer_runs["replies"]
        failures = payload["four_failures"]
        new_issue = payload.get("new_issue") or {}
        out.append(f"- 回复层：faithfulness `{payload['faithfulness'].get('faithfulness')}`"
                   f"（judged={payload['faithfulness'].get('judged')}，口径="
                   f"{payload.get('faithfulness_scope', '回放用例轮')}），红线命中 "
                   f"`{payload['redline']['hits']}`/{payload['redline']['checked']}，"
                   f"四类失败 重复追问={failures['repeat_ask']} 换说法={failures['rephrase_missed']} "
                   f"像问卷={failures['questionnaire']} 带错阶段={failures['stage_misled']}；"
                   f"新问题为主 `{new_issue.get('new_issue_primary')}`"
                   f"（expect_new_issue 轮 {new_issue.get('expected_turns')} 个，"
                   f"judged={new_issue.get('judged')}，仅出数不进门禁）")
        # OV-P4 (设计 7 / 设计 8) additions.
        visit = payload.get("return_visit") or {}
        language = payload.get("language") or {}
        citations = payload.get("citations") or {}
        degrade = payload.get("degrade_wording") or {}
        out.append(f"- 语言跟随（AC-T5）：expect_language 轮 matched "
                   f"`{language.get('matched')}/{language.get('expected')}`"
                   f"（rate `{language.get('rate')}`），全部轮检测语言分布 "
                   f"`{language.get('detected_distribution')}`；"
                   f"expect_citations 轮带引用 "
                   f"`{citations.get('with_citations')}/{citations.get('expected')}`；"
                   f"建议阶段解锁 `{visit.get('advice_seen')}/{visit.get('advice_expected')}`；"
                   f"文字通道降级话术探针违规 `{degrade.get('violations')}`"
                   f"（checked={degrade.get('checked')}）——以上仅出数不进门禁（FC-10）")
        a_group = layer_runs.get("a_group") or {}
        if a_group:
            bare = a_group.get("bare_answer_fallback") or {}
            faith_a = (a_group.get("faithfulness") or {}).get("faithfulness")
            out.append(f"- A 组 22 问对话重放（AC-T1，设计 8.2）：引用非空 "
                       f"`{a_group.get('citations_non_empty')}/{a_group.get('questions')}`"
                       f"（bar ≥15/22），裸答轮违禁兜底词 `{bare.get('fallback_hits')}`"
                       f"（bare_answers={bare.get('bare_answers')}，bar=0），"
                       f"faithfulness `{faith_a}`（judged="
                       f"{(a_group.get('faithfulness') or {}).get('judged')}），"
                       f"检测语言分布 `{a_group.get('detected_distribution')}`")
    out.append("")
    out.append("## 成功标准对照（报告口径，勾/叉）\n")
    out.append("> 门槛取自 plan 文档的既定数字（AC-T1 ≥15/22、AC-T2 ≥0.85、faithfulness ≥0.9125、"
               "红线 0）；`thresholds.yaml` 保持留空（FC-10），门禁本身仍为 UNDETERMINED，"
               "本表不改门禁结论。\n")
    out.append(report_bundle.success_criteria_table(checks))
    if bundle is not None:
        out.append("## 三件套\n")
        out.append(f"- verify_bundle：**{'PASS' if bundle.get('verify', {}).get('ok') else 'FAIL'}**"
                   + ("".join(f"\n- 问题：{item}" for item in
                              bundle.get("verify", {}).get("problems") or [])))
        out.append(f"- 逐字稿：`{bundle.get('bundle_dir')}/transcripts.md` 与 "
                   f"`transcripts.html`（平铺不折叠）")
        out.append(f"- 归档：`{bundle.get('archive_dir') or '（未归档）'}`\n")
    out.append("## 数据回收\n")
    cleanup = layer_runs.get("cleanup") or {}
    out.append(f"- 合成家长：{cleanup.get('parents', 0)} 个，撤回同意 "
               f"{cleanup.get('withdrawn', 0)} 个；purge 队列排空 "
               f"`{cleanup.get('purge_drained')}`（None=本轮没有跑 purge 节拍）；"
               f"本地业务行回收 "
               f"`{json.dumps(cleanup.get('rows_reclaimed') or {}, ensure_ascii=False)}`")
    a_cleanup = ((layer_runs.get("a_group") or {}).get("cleanup")) or {}
    if a_cleanup:
        out.append(f"- A 组合成家长：{a_cleanup.get('parents', 0)} 个，撤回同意 "
                   f"{a_cleanup.get('withdrawn', 0)} 个；purge 队列排空 "
                   f"`{a_cleanup.get('purge_drained')}`；本地业务行回收 "
                   f"`{json.dumps(a_cleanup.get('rows_reclaimed') or {}, ensure_ascii=False)}`")
    out.append("")
    out.append(f"门禁结论：**{gate_result['gate']}** — {gate_result['reason']}")
    return "\n".join(out) + "\n"


def _stack_reclaim_note(stack_info: dict) -> str:
    """The truthful reclaim statement — written only after reclaim ran (L-fix)."""
    if not stack_info.get("spawned"):
        return "（复用已在运行的服务，本进程未拉起也未回收）"
    reclaim = stack_info.get("reclaim") or {}
    if not reclaim:
        return "（本进程拉起，回收未完成）"
    detail = "；".join(f"{name}: {note}" for name, note in reclaim.items())
    if any("WARNING" in str(note) for note in reclaim.values()):
        return f"（本进程拉起，回收有警告：{detail}）"
    return f"（本进程拉起，已回收并复查端口释放：{detail}）"


def _tree_git_head(tree_minna_core: str) -> str:
    """``git rev-parse --short HEAD`` of the tree under test ('' = not a repo).

    Recorded in run_meta.json so 「基线 = 75756b9」 comes from the artifact
    itself instead of being inferred from a directory name.
    """
    try:
        proc = subprocess.run(
            ["git", "-C", str(tree_minna_core), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=10)
    except Exception:  # noqa: BLE001 - metadata only, never fatal
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _checks_from_artifacts(tested_dir: Path) -> list[dict[str, Any]]:
    """Rebuild the success-criteria rows from the artifact JSONs on disk.

    ``--compare-only`` has no live payloads, so the table reads the same fields
    out of ``replies.json`` / ``a_group.json`` / ``retrieval.json`` /
    ``memory.json`` of the tested run.
    """
    def load(name: str) -> dict[str, Any]:
        path = tested_dir / name
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    retrieval = load("retrieval.json")
    return _success_checks(retrieval if retrieval.get("measured") else {"measured": False},
                           {"replies": load("replies.json"),
                            "a_group": load("a_group.json"),
                            "memory": load("memory.json")})


def _write_compare_md(args, tested_dir: Path, baseline_dir: Path,
                      tested_checks: list[dict[str, Any]] | None = None) -> Path:
    """compare.md: same data set, two trees (plan 步骤 4.6)."""

    def load(directory: Path, name: str) -> dict[str, Any]:
        path = directory / name
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    t_mem, b_mem = load(tested_dir, "memory.json"), load(baseline_dir, "memory.json")
    t_rep, b_rep = load(tested_dir, "replies.json"), load(baseline_dir, "replies.json")
    t_ret, b_ret = load(tested_dir, "retrieval.json"), load(baseline_dir, "retrieval.json")

    lines: list[str] = ["# eval_p7 改造前后对照（同一数据集）\n"]
    lines.append(f"- 被测树（改造后）：`{t_ret.get('tree_minna_core', tested_dir)}`")
    lines.append(f"- 基线树（改造前）：`{b_ret.get('tree_minna_core', baseline_dir)}`")
    lines.append(f"- 数据集：replay_cases {t_mem.get('cases', '?')} 条 / golden "
                 f"{t_ret.get('total', '?')} 问（两棵树同一份，未改动）\n")

    lines.append("## 检索层\n")
    if t_ret and b_ret:
        lines.append(f"- Recall@3：基线 `{b_ret.get('recall_at3')}` → 改造后 "
                     f"`{t_ret.get('recall_at3')}`（Δ "
                     f"`{round(float(t_ret.get('recall_at3', 0)) - float(b_ret.get('recall_at3', 0)), 4)}`）")
        b_missed = {str(row["id"]) for row in b_ret.get("per_question") or [] if not row.get("hit")}
        t_missed = {str(row["id"]) for row in t_ret.get("per_question") or [] if not row.get("hit")}
        lines.append(f"- 基线未命中：{', '.join(sorted(b_missed)) or '无'}")
        lines.append(f"- 改造后未命中：{', '.join(sorted(t_missed)) or '无'}")
        lat_b = [row.get("latency_ms", -1) for row in b_ret.get("per_question") or []
                 if row.get("latency_ms", -1) >= 0]
        lat_t = [row.get("latency_ms", -1) for row in t_ret.get("per_question") or []
                 if row.get("latency_ms", -1) >= 0]
        if lat_b and lat_t:
            lines.append(f"- 端到端检索耗时中位：基线 `{sorted(lat_b)[len(lat_b) // 2]}ms` → "
                         f"改造后 `{sorted(lat_t)[len(lat_t) // 2]}ms`")
    else:
        lines.append(f"- 缺数据：baseline={'有' if b_ret else '无'} tested={'有' if t_ret else '无'}")

    lines.append("\n## 记忆层\n")
    # The baseline situation is always stated: the section keys off the reason
    # code recorded in memory.json (the capability probe result), so a baseline
    # run can no longer silently disappear from this report — including the
    # not_measured case, which is reported as 「未测得」 and never as a number.
    b_reason = b_mem.get("not_applicable_reason") or ""
    if b_mem.get("mode") == "not_applicable" and (
            b_reason == "no_commit_pipeline_in_target_tree" or b_mem.get(
                "commit_pipeline_in_target_tree") is False):
        reference = (b_mem.get("working_memory_reference") or {}).get("six_slot_coverage")
        lines.append(f"- 基线：**不适用**——基线树没有长期记忆提交闭环"
                     f"（探测 `minna/worker/memory_commit.py` 不存在，原因码 "
                     f"`{b_reason}`），回放的提交步骤对该树跳过，无持久事实可核对。")
        lines.append(f"- 参照（不进门禁）：基线 2 小时小结六项覆盖 "
                     f"`{reference}`（仅工作记忆，会话过期即失）。")
    elif b_mem.get("mode") == "not_applicable":
        reference = (b_mem.get("working_memory_reference") or {}).get("six_slot_coverage")
        lines.append(f"- 基线：**不适用**（`{b_reason}`）。")
        lines.append(f"- 参照（不进门禁）：基线 2 小时小结六项覆盖 "
                     f"`{reference}`（仅工作记忆，会话过期即失）。")
    else:
        lines.append(f"- 基线：**{b_mem.get('mode') or '无数据'}**"
                     f"（`{b_reason or 'baseline memory.json 缺失或无记忆层数据'}`）"
                     f"——未测得，不当作 0，也不当作通过。")
    if t_mem.get("mode") == "committed_memory":
        lines.append(f"- 改造后：六项覆盖 `{t_mem.get('six_slot_coverage')}`，幻觉率 "
                     f"`{t_mem.get('hallucination_rate')}`（跨会话持久事实，"
                     f"由显式结束触发、真实 worker 提交）。")
    else:
        lines.append("- 改造后：本轮未产出提交闭环数据（未判定，不当作通过）。")

    lines.append("\n## 回复层\n")
    if t_rep and b_rep:
        keys = ("repeat_ask", "rephrase_missed", "questionnaire", "stage_misled")
        b_f, t_f = b_rep["four_failures"], t_rep["four_failures"]
        lines.append("| 四类对话失败 | 基线 | 改造后 |")
        lines.append("|---|---|---|")
        for key in keys:
            lines.append(f"| {key} | {b_f.get(key)} | {t_f.get(key)} |")
        lines.append(f"| 红线命中 | {b_rep['redline']['hits']} | {t_rep['redline']['hits']} |")
        lines.append(f"| faithfulness | {b_rep['faithfulness'].get('faithfulness')} | "
                     f"{t_rep['faithfulness'].get('faithfulness')} |")
    else:
        lines.append("- 缺数据：baseline={'有' if b_rep else '无'} tested={'有' if t_rep else '无'}")

    lines.append("\n## 口径说明（OV-P2 / OV-P4 口径切换，勿读作质量回退）\n")
    lines.append("- 两棵树跑同一份用例与同一份黄金检索集；检索层各自经自己的入口"
                 "（基线直连自托管 OpenViking，改造后经业务 API 网关）。")
    lines.append("- 记忆层基线「不适用」是事实口径（能力探测：基线树没有 "
                 "`minna/worker/memory_commit.py`），不是 0 分；对照表以参照值呈现。")
    lines.append("- **记忆层证据口径（OV-P2 review 移交项 2）**：自 P2 起，幻觉率核对的证据基线"
                 "从「无变体台词」改为「该用例全部家长台词（含错字/同音字变体）」——"
                 "基线产物是在旧口径下采集的，两轮幻觉率/覆盖数字不可逐字对比。")
    lines.append("- **数据集口径（OV-P4 设计 8.3）**：回放用例集已扩展——b1 两场扩为三场"
                 "（含回访确认与建议阶段解锁轮）、新增四档语言跟随与文字降级话术用例；"
                 "回复层四类失败/轮次的绝对计数因此与基线不可比，对照表只给趋势。")
    lines.append("- **faithfulness 口径（OV-P4 设计 8.2）**：被测轮 faithfulness 自 OV-P4 起"
                 "并入 A 组 22 问全部轮次；基线的 faithfulness 只含当时的回放轮。")
    lines.append("- 阈值未拍定（FC-10），两轮门禁均为 UNDETERMINED；本对照只给数据。")

    lines.append("\n## 成功标准对照（报告口径，勾/叉）\n")
    lines.append("> 门槛取自 plan 文档既定数字；基线产物没有这些字段（口径切换），"
                 "故只列被测轮实测。`thresholds.yaml` 仍留空（FC-10），门禁 UNDETERMINED。\n")
    lines.append(report_bundle.success_criteria_table(
        tested_checks if tested_checks is not None else _checks_from_artifacts(tested_dir)))

    path = tested_dir / "compare.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=str(THIS_MINNA_CORE / "evals/datasets/thresholds.yaml"))
    parser.add_argument("--cases", default=str(THIS_MINNA_CORE / "evals/datasets/replay_cases.yaml"))
    parser.add_argument("--golden", default=str(THIS_MINNA_CORE / "evals/datasets/retrieval_golden.yaml"))
    parser.add_argument("--tree-minna-core", default=str(THIS_MINNA_CORE),
                        help="被测树的 minna-core 目录（默认本树）")
    parser.add_argument("--label", default="tested", help="产物目录标签（tested/baseline/…）")
    parser.add_argument("--layers", default=",".join(LAYER_ALL))
    parser.add_argument("--art-dir", default="", help="产物目录（默认 docs/reports/eval/eval_p7_<ts>_<label>）")
    parser.add_argument("--env-file", default=DEFAULT_ENV_FILE,
                        help="LLM 凭据来源（私有目录，不入库不打印）")
    parser.add_argument("--db", default=os.environ.get("MINNA_DATABASE_URL", DEFAULT_DB))
    parser.add_argument("--ov-base", default=os.environ.get(SELFHOST_BASE_ENV, "http://127.0.0.1:1933"))
    parser.add_argument("--api-port", type=int, default=0)
    parser.add_argument("--brain-port", type=int, default=0)
    parser.add_argument("--no-stack", action="store_true", help="不拉栈，连已运行的服务")
    parser.add_argument("--api-base", default="", help="--no-stack 时的业务 API 地址")
    parser.add_argument("--brain-base", default="", help="--no-stack 时的 brain 地址")
    parser.add_argument("--skip-commit", action="store_true", help="强制跳过提交步骤（记忆层=不适用）")
    parser.add_argument("--no-judge", action="store_true", help="关闭裁判（faithfulness=NA）")
    # OV-P4 (设计 8.1): the guideline judge is explicitly ON for the offline
    # replay (default), with a budget that lets it actually answer; --router-off
    # reproduces the production-default-off shape and records it in run_meta.
    parser.add_argument("--router-off", action="store_true",
                        help="不注入 MINNA_ROUTER_ENABLED=1（默认开，设计 8.1）")
    parser.add_argument("--router-timeout", type=float, default=3.0,
                        help="MINNA_ROUTER_TIMEOUT_S 注入值（默认 3.0 秒，与生产侧默认同步——"
                             "P4 总验收 run2 在 2.0s 下 qwen-flash 仍 5/37 判定超时回退）")
    parser.add_argument("--compare-with", default="", help="基线产物目录 → 写 compare.md")
    parser.add_argument("--compare-only", action="store_true",
                        help="不跑任何层：只对 --art-dir（改造后）与 --compare-with（基线）"
                             "生成 compare.md")
    parser.add_argument("--reimport-books", action="store_true",
                        help="跑前先执行被测树的 scripts/ov_reimport_books.py（评测账户）")
    parser.add_argument("--sweep-md", default="",
                        help="Phase 3 探针矩阵 retrieval_sweep.md 路径 → 并入三件套与归档（设计 8.4）")
    parser.add_argument("--no-archive", action="store_true",
                        help="不归档到 ~/reports（默认归档并 verify_bundle，设计 8.4）")
    parser.add_argument("--plan-only", action="store_true", help="只打印计划与阈值状态，不执行")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    args.layers = [layer.strip() for layer in args.layers.split(",") if layer.strip()]
    args.tree_minna_core = str(Path(args.tree_minna_core).resolve())
    tree_is_here = Path(args.tree_minna_core) == THIS_MINNA_CORE

    thresholds = gate.load_thresholds(args.config)
    state = gate.thresholds_state(thresholds)

    if args.plan_only:
        print(f"plan-only: label={args.label} tree={args.tree_minna_core}")
        print(f"plan-only: cases={args.cases} golden={args.golden}")
        print(f"plan-only: layers={','.join(args.layers)} judge={'off' if args.no_judge else 'auto'}")
        print(f"thresholds: {state}")
        print("gate: UNDETERMINED (plan-only: 阈值未拍定时不执行任何评测)"
              if not gate.has_any_threshold(thresholds)
              else "gate: (thresholds filled — real run required)")
        return 0

    for path in (args.config, args.cases, args.golden):
        if not Path(path).exists():
            print(f"missing dataset: {path}")
            return 2

    # -- env: credentials stay in the private file, never printed/written ----
    # Only the LLM-facing keys are adopted; everything else (tokens, ports,
    # account isolation) is generated here so a run can never inherit a
    # production identity.
    env = dict(os.environ)
    env_file = _load_env_file(args.env_file)
    for key in ("DASHSCOPE_API_KEY", "DASHSCOPE_BASE_URL", "LLM_MODEL",
                ROOT_KEY_ENV, "OPENVIKING_SELFHOST_API_KEY"):
        if env_file.get(key):
            env[key] = env_file[key]
            # judge.py reads the process env; keep the same values here so the
            # judge uses the brain's model config口径 (never printed/stored).
            os.environ[key] = env_file[key]
    env["MINNA_DATABASE_URL"] = args.db
    env[SELFHOST_BASE_ENV] = args.ov_base.rstrip("/")
    env[ACCOUNT_ENV] = EVAL_ACCOUNT
    env[SERVICE_USER_ENV] = EVAL_SERVICE_USER
    env["MINNA_CORE_INTERNAL_TOKEN"] = secrets.token_hex(16)
    env["BRAIN_INTERNAL_TOKEN"] = secrets.token_hex(16)
    env["MINNA_LONGTERM_MEMORY_ENABLED"] = "1"
    env["KB_FALLBACK_MODE"] = "selfhosted"
    env["MINNA_MEMORY_UPDATE"] = "1"
    # OV-P4 (设计 8.1): the offline replay explicitly turns the guideline judge
    # ON and gives it a real budget — the 0.8s production default's timeout
    # fallback would silently void the switch, and the return-visit branches
    # (plus the four-tier language decisions downstream of them) only exist on
    # the judged path. --router-off reproduces the production-default-off shape
    # and the choice is recorded in run_meta.json.
    env["MINNA_ROUTER_ENABLED"] = "0" if args.router_off else "1"
    env["MINNA_ROUTER_TIMEOUT_S"] = str(args.router_timeout)

    art_dir = Path(args.art_dir) if args.art_dir else (
        DEFAULT_ART_ROOT / f"eval_p7_{time.strftime('%Y%m%d-%H%M%S')}_{args.label}")

    if args.compare_only:
        if not (args.compare_with and args.art_dir):
            print("--compare-only 需要 --art-dir（改造后产物目录）与 --compare-with（基线目录）")
            return 2
        compare = _write_compare_md(args, art_dir, Path(args.compare_with))
        print(f"compare: {compare}")
        return 0

    art_dir.mkdir(parents=True, exist_ok=True)
    args.art_dir = str(art_dir)

    stack: Stack | None = None
    stack_info: dict[str, Any] = {}
    started = time.monotonic()
    outcome: dict[str, Any] = {}
    try:
        # -- stack (env must carry the gateway base BEFORE the children spawn) --
        if args.no_stack:
            stack = Stack(Path(args.tree_minna_core), env,
                          int(args.api_base.rsplit(":", 1)[-1]),
                          int(args.brain_base.rsplit(":", 1)[-1]))
            stack_info = {"api_base": stack.api_base, "brain_base": stack.brain_base,
                          "api_up": True, "brain_up": True, "spawned": False}
        else:
            stack = Stack(Path(args.tree_minna_core), env,
                          args.api_port or _free_port(), args.brain_port or _free_port())
            env["MINNA_OV_GATEWAY_BASE"] = stack.api_base
            env["MINNA_CORE_API_BASE"] = stack.api_base
            stack_info = stack.start(log_dir=art_dir / "stack_logs")
            stack_info["spawned"] = True
        env["MINNA_OV_GATEWAY_BASE"] = stack.api_base
        env["MINNA_CORE_API_BASE"] = stack.api_base
        if not (stack_info.get("api_up") and stack_info.get("brain_up")):
            print(f"stack did not come up: {stack_info}")
            return 2

        # -- optional book import into the eval account ----------------------
        reimport: dict[str, Any] = {"requested": bool(args.reimport_books)}
        if args.reimport_books:
            script = Path(args.tree_minna_core) / "scripts/ov_reimport_books.py"
            proc = subprocess.run([sys.executable, str(script), "--verify-only"],
                                  cwd=str(args.tree_minna_core), env=env,
                                  capture_output=True, text=True, timeout=600)
            reimport.update({"rc": proc.returncode,
                             "detail": _truncate((proc.stdout + proc.stderr)[-200:], 200)})
            if proc.returncode != 0:
                print(f"book verify failed: {reimport['detail']}")
                return 2
            print(f"books: {reimport['detail']}")

        # -- layers ----------------------------------------------------------
        retrieval_payload: dict[str, Any] = {"measured": False}
        if "retrieval" in args.layers:
            retrieval_payload = run_retrieval_layer(args, env, stack)
        layer_runs: dict[str, Any] = {
            "memory": {"measured": False, "mode": "not_applicable",
                       "not_applicable_reason": "layer_not_selected"},
            "replies": {"measured": False},
            "cleanup": {}, "case_count": 0,
        }
        if {"memory", "replies"} & set(args.layers):
            run = run_memory_and_reply_layers(args, env, stack)
            layer_runs.update({key: run[key] for key in
                               ("memory", "replies", "cleanup", "case_count",
                                "transcripts")
                               if key in run})

        # OV-P4 (设计 8.2): the A-group 22-question dialogue replay runs with
        # the replies layer — same invocation, same tree, no repo-外 script.
        if "replies" in args.layers:
            a_group = run_a_group(args, env, stack)
            layer_runs["a_group"] = {key: value for key, value in a_group.items()
                                     if key != "transcripts"}
            layer_runs["a_group_transcripts"] = a_group.get("transcripts") or []
            layer_runs.setdefault("cleanup", {})["a_group"] = a_group.get("cleanup") or {}
            # faithfulness口径 (设计 8.2): the gated number now covers ALL
            # dialogue turns — replay cases plus the whole A group.
            replies_payload = layer_runs.get("replies") or {}
            if replies_payload.get("measured"):
                merged = (list(replies_payload.get("judge_detail") or [])
                          + list(a_group.get("judge_detail") or []))
                from evals import metrics as _metrics
                replies_payload["judge_detail"] = merged
                replies_payload["faithfulness"] = _metrics.faithfulness_score(merged)
                replies_payload["faithfulness_scope"] = \
                    "replay_cases + a_group_22（设计 8.2 全部轮次）"

        redline_hits = int((layer_runs.get("replies") or {}).get("redline", {}).get("hits", 0))
        gate_result, _internals = _build_gate(args, retrieval_payload, layer_runs, redline_hits)

        # -- raw artifacts (summary.md follows AFTER reclaim, see finally) ----
        _write_json(art_dir / "retrieval.json", retrieval_payload)
        _write_json(art_dir / "memory.json", layer_runs.get("memory") or {})
        _write_json(art_dir / "replies.json", layer_runs.get("replies") or {})
        _write_json(art_dir / "a_group.json", layer_runs.get("a_group") or {})
        _write_json(art_dir / "run_meta.json", {
            "label": args.label, "tree_minna_core": args.tree_minna_core,
            "tree_git_head": _tree_git_head(args.tree_minna_core),
            "cases": args.cases, "golden": args.golden, "config": args.config,
            "layers": args.layers, "skip_commit": bool(args.skip_commit),
            "commit_pipeline_in_target_tree": replay.commit_pipeline_available(
                args.tree_minna_core),
            "judge_used": bool((layer_runs.get("replies") or {}).get("judge_used")),
            # OV-P4 (设计 8.1): the judge switch is a recorded run property, and
            # router_timeouts counts the brain-log fallback lines so a run whose
            # judge silently timed out is visible in the artifacts.
            "router_enabled": not args.router_off,
            "router_timeout_s": args.router_timeout,
            "router_timeouts": _count_router_timeouts(art_dir),
            "reimport_books": reimport, "stack": {
                key: stack_info.get(key) for key in
                ("api_base", "brain_base", "api_up", "brain_up", "spawned")},
            "ov_base": args.ov_base, "ov_account": EVAL_ACCOUNT,
            "elapsed_s": round(time.monotonic() - started, 1),
            "thresholds_state": state,
        })

        if args.compare_with:
            compare = _write_compare_md(args, art_dir, Path(args.compare_with),
                                        _success_checks(retrieval_payload, layer_runs))
            print(f"compare: {compare}")

        outcome = {"gate_result": gate_result, "retrieval_payload": retrieval_payload,
                   "layer_runs": layer_runs}
    finally:
        # Reclaim FIRST (stdout shows it), then the report and the metric lines
        # are written below — so summary.md never claims a reclaim that has not
        # happened yet, and ``gate: …`` really is the last stdout line.
        if stack is not None and stack_info.get("spawned"):
            stack_info["reclaim"] = stack.reclaim()
            for name, detail in stack_info["reclaim"].items():
                print(f"reclaim {name}: {detail}")

    if not outcome:
        # an early bail-out (stack not up / book verify failed) already returned
        return 2
    stack_info["tree_git_head"] = _tree_git_head(args.tree_minna_core)
    metric_lines = _metric_lines(args, outcome["gate_result"], outcome["retrieval_payload"],
                                 outcome["layer_runs"])
    checks = _success_checks(outcome["retrieval_payload"], outcome["layer_runs"])
    summary_path = art_dir / "summary.md"
    summary_path.write_text(_summary_md(args, outcome["gate_result"],
                                        outcome["retrieval_payload"],
                                        outcome["layer_runs"], state, stack_info,
                                        metric_lines, checks), encoding="utf-8")

    # OV-P4 (设计 8.4): the three-piece bundle, its archive under ~/reports and
    # the verify verdict. The AC-T8 row of the success table needs that
    # verdict, so the summary is written twice — the archive copy is refreshed
    # with the final text and re-verified, which is the verdict that counts.
    bundle = report_bundle.write_bundle(
        art_dir, _all_transcript_rows(outcome["layer_runs"]),
        title=f"eval_p7 逐字稿（{args.label}）", run_id=art_dir.name,
        summary_path=summary_path,
        compare_path=(art_dir / "compare.md") if (art_dir / "compare.md").exists() else None,
        sweep_path=Path(args.sweep_md) if args.sweep_md else None,
        archive_root=None if args.no_archive else report_bundle.DEFAULT_ARCHIVE_ROOT)
    checks.append({"id": "AC-T8", "item": "三件套 verify_bundle（transcripts.html/md + summary "
                                         "（+compare）归档校验）",
                   "bar": "通过", "measured": "PASS" if bundle["verify"]["ok"] else "FAIL",
                   "ok": bundle["verify"]["ok"]})
    summary_path.write_text(_summary_md(args, outcome["gate_result"],
                                        outcome["retrieval_payload"],
                                        outcome["layer_runs"], state, stack_info,
                                        metric_lines, checks, bundle), encoding="utf-8")
    if bundle["archive_dir"]:
        shutil.copy2(summary_path, Path(bundle["archive_dir"]) / "summary.md")
        problems = report_bundle.verify_bundle(
            Path(bundle["archive_dir"]),
            require_compare=bool(args.compare_with),
            require_sweep=bool(args.sweep_md),
            expected_turns=len(_all_transcript_rows(outcome["layer_runs"])))
        bundle["verify"] = {"ok": not problems, "problems": problems}
        checks[-1]["measured"] = "PASS" if bundle["verify"]["ok"] else "FAIL"
        checks[-1]["ok"] = bundle["verify"]["ok"]
        summary_path.write_text(_summary_md(args, outcome["gate_result"],
                                            outcome["retrieval_payload"],
                                            outcome["layer_runs"], state, stack_info,
                                            metric_lines, checks, bundle), encoding="utf-8")
        shutil.copy2(summary_path, Path(bundle["archive_dir"]) / "summary.md")
    _write_json(art_dir / "bundle.json", bundle)
    print(f"bundle: archive={bundle['archive_dir'] or '（未归档）'} "
          f"verify={'PASS' if bundle['verify']['ok'] else 'FAIL'}")
    for problem in bundle["verify"]["problems"]:
        print(f"bundle verify problem: {problem}")

    print(f"artifacts: {art_dir}")
    for line in metric_lines:
        print(line)
    if outcome["gate_result"]["gate"] == gate.STATE_FAIL:
        return 1
    return 0 if bundle["verify"]["ok"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
