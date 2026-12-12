"""Replay engine: run the configured cases against a REAL brain (Phase 4, plan 4.2).

One case = 「第一场多轮 →（可选）两场之间触发提交 → 第二场」，exactly the J0
timeline of Spec SCN-21. Everything is driven over real HTTP:

- the brain (``POST /v1/chat/completions``, non-stream JSON) answers every turn
  under the conversation key the session center issued (``X-Minna-Session-ID``),
  so the replay exercises the same keying contract as production (FR-019);
- the business API mints a synthetic parent (dev OTP), admits both sessions and
  archives every turn through the same internal routes the brain uses, which is
  what the commit pipeline later syncs;
- between the two sessions the replay triggers commit trigger 1 (explicit
  finish) and drives the REAL worker beat (``minna.worker.memory_commit``) in a
  subprocess until the job row reaches a terminal state;
- after the commit the replay reads the durable-facts document back through the
  gateway route the brain itself reads (``/api/v1/internal/ov/memory/facts``),
  so the memory layer measures what production would actually inject into a
  prompt.

The pre-change baseline has no commit pipeline (``minna/worker/memory_commit.py``
does not exist there): ``run_eval`` probes that file (``commit_pipeline_available``)
and drops ``commit_driver`` when it is missing, so the between-session commit is
SKIPPED and the memory layer of that run is reported as not applicable
(Spec D-10 / FC-10) — the artifacts carry the reason code
``no_commit_pipeline_in_target_tree`` and the compare report says so explicitly.
``--skip-commit`` forces the same skip on a capable tree and records
``commit_skipped_by_flag`` instead, so the two situations stay distinguishable.

Isolation (plan 步骤 4.6): synthetic parents only, account ``dr-minna-eval``,
local or staging stack only. The replay cleans up after itself: every parent it
minted goes through consent withdrawal + purge beats + a local row reclaim.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable

import httpx
import yaml

THIS_MINNA_CORE = Path(__file__).resolve().parents[1]

DEFAULT_CASES_PATH = THIS_MINNA_CORE / "evals/datasets/replay_cases.yaml"
DEV_OTP = "123456"
DEFAULT_SCHOOL_ID = "sz_pilot"
DEFAULT_LANGUAGE = "zh-CN"
TURN_TIMEOUT_S = 90.0
COMMIT_TIMEOUT_S = 300.0
COMMIT_POLL_S = 2.0
TERMINAL_JOB_STATES = ("completed", "skipped", "failed", "cancelled")

# Capability probe: the Phase-2 commit pipeline is exactly this module. The
# pre-change baseline worktree does not ship it, and the file's presence (not
# a CLI flag) is what decides whether the between-session commit can run.
COMMIT_PIPELINE_REL = Path("minna/worker/memory_commit.py")

# Synthetic-parent phone: 8 fixed digits + 6 generated digits = 14 digits, so
# every generated number stays inside the E.164 cap of 15 no matter what.
PHONE_PREFIX = "+86139210"

BeatRunner = Callable[[], dict[str, Any]]


# ---------------------------------------------------------------------------
# Dataset
# ---------------------------------------------------------------------------

def load_cases(path: str | Path = DEFAULT_CASES_PATH) -> list[dict[str, Any]]:
    """Replay cases in dataset order (structure validated separately by tests)."""
    with open(path, encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    return list(data.get("cases") or [])


def count_cases(path: str | Path = DEFAULT_CASES_PATH) -> int:
    return len(load_cases(path))


def commit_pipeline_available(tree_minna_core: str | Path | None = None) -> bool:
    """True when the tree under test owns the Phase-2 commit pipeline.

    Probing ``minna/worker/memory_commit.py`` in the tree (instead of trusting
    ``--skip-commit``) is what keeps the baseline honest: a baseline run that
    forgets the flag still skips the commit step and records
    ``no_commit_pipeline_in_target_tree`` in the artifacts, instead of timing
    out on a worker beat that cannot exist in that tree.
    """
    root = Path(tree_minna_core).resolve() if tree_minna_core else THIS_MINNA_CORE
    return (root / COMMIT_PIPELINE_REL).exists()


def synthetic_phone(index: int, run_id: str = "") -> str:
    """A synthetic parent phone: E.164-safe and collision-free across runs.

    Format: 8 fixed digits + 6 generated digits = 14 digits, always ≤ the
    E.164 cap of 15 (the previous formulas either reused a ``time % 100000``
    bucket that two runs 27.8 h apart could share, or pasted a variable-length
    ``run_id`` into the number and could overflow 15 digits). The 6 digits are
    a 5-digit ``sha256(nanosecond clock | run_id | index)`` cut plus the
    per-case index digit, so the cases of one run can never share a phone
    (their index digit differs) and two runs can only collide by sharing the
    same nanosecond AND the same 5-digit hash.
    """
    seed = f"{time.time_ns()}|{run_id}|{index}"
    digits = int(hashlib.sha256(seed.encode("utf-8")).hexdigest(), 16) % 100000
    return f"{PHONE_PREFIX}{digits:05d}{index % 10}"


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

class ReplayClient:
    """One replay run's HTTP surface: brain + business API + gateway routes."""

    def __init__(self, brain_base: str, brain_token: str,
                 api_base: str = "", internal_token: str = "",
                 language: str = "zh-CN", channel: str = "text") -> None:
        self.brain_base = brain_base.rstrip("/")
        self.brain_token = brain_token
        self.api_base = (api_base or "").rstrip("/")
        self.internal_token = internal_token
        self.language = language
        self.channel = channel
        self._client = httpx.Client(trust_env=False, timeout=TURN_TIMEOUT_S)

    def close(self) -> None:
        self._client.close()

    # -- business API: synthetic parent + sessions -------------------------

    def login_parent(self, phone: str, school_id: str = DEFAULT_SCHOOL_ID) -> dict[str, Any]:
        """Mint a synthetic parent (dev OTP), accept consent, return id + headers."""
        res = self._client.post(f"{self.api_base}/api/v1/auth/sms/verify",
                                json={"phone_e164": phone, "otp_code": DEV_OTP,
                                      "school_id": school_id, "role": "parent"}, timeout=20)
        res.raise_for_status()
        body = res.json()
        headers = {"Authorization": f"Bearer {body['access_token']}"}
        accept = self._client.post(f"{self.api_base}/api/v1/consent/accept", json={},
                                   headers=headers, timeout=20)
        accept.raise_for_status()
        return {"user_id": str(body["user_id"]), "headers": headers, "phone": phone}

    def admit_session(self, headers: dict[str, str]) -> str:
        res = self._client.post(f"{self.api_base}/api/v1/sessions/admit",
                                json={"mode": "text"}, headers=headers, timeout=20)
        res.raise_for_status()
        return str(res.json()["session_id"])

    def finish_session(self, headers: dict[str, str], session_id: str) -> bool:
        """Explicit finish = commit trigger 1 (the replay's between-session hook)."""
        res = self._client.post(f"{self.api_base}/api/v1/sessions/{session_id}/finish",
                                json={}, headers=headers, timeout=20)
        return res.status_code == 200

    def withdraw_parent(self, headers: dict[str, str]) -> bool:
        res = self._client.post(f"{self.api_base}/api/v1/consent/withdraw", json={},
                                headers=headers, timeout=20)
        return res.status_code == 200

    # -- internal routes: durable state, facts document --------------------

    def _internal_headers(self) -> dict[str, str]:
        return {"X-Internal-Token": self.internal_token} if self.internal_token else {}

    def durable_state(self, session_id: str) -> dict[str, Any]:
        """The brain's durable session memory (stage + slots), best effort."""
        if not self.api_base:
            return {}
        try:
            res = self._client.get(
                f"{self.api_base}/api/v1/internal/sessions/{session_id}/memory",
                headers=self._internal_headers(), timeout=10)
            if res.status_code >= 400 or not res.json().get("found"):
                return {}
            return res.json()
        except Exception:  # noqa: BLE001 - observation is best effort
            return {}

    def facts_document(self, session_id: str) -> str:
        """The committed durable-facts document via the gateway route ('' = none)."""
        if not self.api_base:
            return ""
        try:
            res = self._client.get(f"{self.api_base}/api/v1/internal/ov/memory/facts",
                                   params={"session_id": session_id},
                                   headers=self._internal_headers(), timeout=20)
            if res.status_code >= 400:
                return ""
            result = res.json().get("result") or {}
            return str(result.get("content") or "") if result.get("exists") else ""
        except Exception:  # noqa: BLE001
            return ""

    # -- brain: one dialogue turn ------------------------------------------

    def ask_brain(self, text: str, session_id: str, parent_user_id: str,
                  *, language: str | None = None) -> dict[str, Any]:
        """One turn, non-stream JSON; returns reply + citations + latency.

        ``language`` overrides the client-wide pin for this turn: ``None`` keeps
        the configured pin, ``""`` sends NO pin at all (the brain then relies on
        its own four-tier detection on the text channel — the A-group replay
        plays it this way so detection is what decides the reply language).
        """
        body: dict[str, Any] = {"messages": [{"role": "user", "content": text}],
                                "stream": False}
        lang = self.language if language is None else str(language)
        headers = {
            "Authorization": "Bearer " + self.brain_token,
            "Content-Type": "application/json",
            "X-Minna-Session-ID": session_id,
            "X-Minna-Language": lang,
            "X-Minna-Channel": self.channel,
            "x-parent-user-id": parent_user_id,
        }
        if lang:
            body["language"] = lang
        started = time.monotonic()
        try:
            res = self._client.post(f"{self.brain_base}/v1/chat/completions",
                                    json=body, headers=headers, timeout=TURN_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001 - a dead brain is a data point
            return {"reply": "", "citations": {}, "latency_ms": -1,
                    "error": f"{type(exc).__name__}"}
        latency_ms = int((time.monotonic() - started) * 1000)
        if res.status_code >= 400:
            return {"reply": "", "citations": {}, "latency_ms": latency_ms,
                    "error": f"http_{res.status_code}"}
        payload = res.json()
        choice = ((payload.get("choices") or [{}])[0].get("message") or {})
        return {"reply": str(choice.get("content") or ""),
                "citations": payload.get("minna_meta") or {},
                "latency_ms": latency_ms, "error": ""}


# ---------------------------------------------------------------------------
# Commit driver: the REAL worker beat, in its own process
# ---------------------------------------------------------------------------

# purge beat: drains the deletion queue (data_purge) plus any pending commits.
# The two imports are deliberately independent: the pre-change baseline tree
# ships data_purge but NOT memory_commit, so the previous unconditional
# combined import made this beat fail on the baseline every time and nothing
# ever drained. Each module runs when the tree has it and reports a reason
# code when it does not.
_PURGE_BEAT_PROGRAM = """
import json
out = {}
try:
    from minna.worker import data_purge
    out["purge"] = data_purge.process_pending_once("eval-purge-worker")
except Exception as exc:  # module missing in this tree, or the beat failed
    out["purge"] = {"skipped_reason": "data_purge_unavailable", "error": type(exc).__name__}
try:
    from minna.worker import memory_commit
    out["memory"] = memory_commit.process_pending_once("eval-memory-worker")
except Exception as exc:  # module missing in this tree (baseline), or beat failed
    out["memory"] = {"skipped_reason": "memory_commit_unavailable", "error": type(exc).__name__}
print(json.dumps(out, default=str))
"""

_BEAT_CODES = {
    # commit pipeline beat: one claim→sync→commit→poll→reconcile cycle
    "memory": (
        "import json;from minna.worker import memory_commit;"
        "print(json.dumps(memory_commit.process_pending_once('eval-memory-worker'), default=str))"
    ),
    "purge": _PURGE_BEAT_PROGRAM,
}


def make_beat_runner(tree_minna_core: str | None = None,
                     extra_env: dict[str, str] | None = None,
                     kind: str = "memory") -> BeatRunner:
    """One production worker beat as its own subprocess (same shape as the e2e).

    ``tree_minna_core`` selects which tree's worker code runs (baseline worktree
    vs tested tree); the eval process itself never imports it.
    """
    cwd = str(Path(tree_minna_core).resolve()) if tree_minna_core else str(THIS_MINNA_CORE)
    env = {**os.environ, **(extra_env or {})}
    env["PYTHONPATH"] = cwd
    code = _BEAT_CODES[kind]

    def run_beat() -> dict[str, Any]:
        out = subprocess.run([sys.executable, "-c", code], cwd=cwd, env=env,
                             capture_output=True, text=True, timeout=180)
        for line in reversed(out.stdout.splitlines()):
            try:
                return json.loads(line)
            except ValueError:
                continue
        return {"error": f"rc={out.returncode} {out.stderr[-160:][:160]}"}

    return run_beat


def wait_for_commit(run_beat: BeatRunner, session_id: str,
                    timeout_s: float = COMMIT_TIMEOUT_S) -> dict[str, Any]:
    """Drive worker beats until this conversation's commit job is terminal."""
    deadline = time.monotonic() + timeout_s
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        last = run_beat()
        row = _job_row(session_id)
        if row and str(row.get("status")) in TERMINAL_JOB_STATES:
            return {"job": row, "last_tick": _safe_tick(last), "elapsed_s":
                    round(timeout_s - max(0.0, deadline - time.monotonic()), 1)}
        time.sleep(COMMIT_POLL_S)
    return {"job": _job_row(session_id), "last_tick": _safe_tick(last),
            "elapsed_s": timeout_s, "timed_out": True}


def _safe_tick(summary: dict[str, Any]) -> dict[str, Any]:
    tick = summary.get("tick")
    return tick if isinstance(tick, dict) else {}


def _job_row(session_id: str) -> dict[str, Any] | None:
    """The conversation's commit job row, read from the eval database."""
    try:
        from sqlalchemy import create_engine, text

        url = os.environ.get("MINNA_DATABASE_URL",
                             "postgresql+psycopg://postgres@localhost:5432/minna_test")
        with create_engine(url).connect() as conn:
            row = conn.execute(
                text("SELECT status, synced_turns, total_turns, reason_code, "
                     "upstream_task_id IS NOT NULL AS has_task FROM memory_commit_jobs "
                     "WHERE session_id = :sid AND kind='commit' "
                     "ORDER BY created_at DESC LIMIT 1"),
                {"sid": session_id}).mappings().first()
        return dict(row) if row else None
    except Exception:  # noqa: BLE001 - a DB hiccup must not kill the replay
        return None


# ---------------------------------------------------------------------------
# Case runner
# ---------------------------------------------------------------------------

def case_sessions(case: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize a case into its ordered session specs (OV-P4 设计 8.3).

    New shape: ``sessions: [{id, commit_after, turns: [...]}]`` — three-session
    timelines (摸底 → 提交 → 回访+建议 → 提交 → 新问题) and the repeated
    ``commit_after`` flag are only expressible this way. Legacy shape:
    ``session_1`` / ``session_2`` plus ``commit_between`` (the commit lands
    after session 1). The two shapes must not be mixed; the structure test
    pins that. ``id`` defaults to ``session_<position>`` when absent.
    """
    declared = case.get("sessions") or []
    if declared:
        return [{"id": str(spec.get("id") or f"session_{position}"),
                 "commit_after": bool(spec.get("commit_after")),
                 "turns": list(spec.get("turns") or [])}
                for position, spec in enumerate(declared, start=1)]
    legacy: list[dict[str, Any]] = []
    if case.get("session_1"):
        legacy.append({"id": "session_1",
                       "commit_after": bool(case.get("commit_between")),
                       "turns": list(case["session_1"])})
    if case.get("session_2"):
        legacy.append({"id": "session_2", "commit_after": False,
                       "turns": list(case["session_2"])})
    return legacy


def run_case(case: dict[str, Any], client: ReplayClient, parent: dict[str, Any],
             *, commit_driver: BeatRunner | None = None,
             commit_skip_reason: str = "no_commit_pipeline_in_target_tree",
             reply_language_fn: Callable[[str], str] | None = None) -> dict[str, Any]:
    """Replay one case end to end; returns its per-layer evidence.

    The caller mints the synthetic parent's phone (``synthetic_phone``), so
    parallel cases never collide on the same account row.
    ``commit_skip_reason`` names WHY a between-session commit was skipped
    (``no_commit_pipeline_in_target_tree`` for the pre-change baseline,
    ``commit_skipped_by_flag`` for an explicit ``--skip-commit`` on a capable
    tree) so the artifacts can tell the two apart.
    ``reply_language_fn`` is the TREE's reply-language detector (OV-P4): run_eval
    passes ``minna.brain.lang_detect.detect_reply_language`` of the tree under
    test, and the detected language rides on every turn record.
    """
    case_id = str(case.get("id"))
    facts = dict(case.get("facts") or {})
    forbidden = [str(item) for item in (case.get("forbidden_memory") or [])]
    language = str(case.get("language") or DEFAULT_LANGUAGE)
    turns: list[dict[str, Any]] = []
    sessions: dict[str, str] = {}
    session_turns: dict[str, int] = {}
    answered: list[str] = []

    # Memory-layer evidence: EVERY line the synthetic parent sent is a parent
    # line — typo/homophone variants included. Those turns are real speech the
    # commit pipeline legitimately extracts from (its own evidence gate runs
    # over the session's actual user turns), so excluding them here would flag
    # supported backfills as hallucinations (OV-P2: the typo case's opening
    # line 「…每天都要磨到十点多」 is a `typo` turn). `kind` stays on the turn
    # records for the reply-layer failure detectors; it never gates evidence.
    # OV-P2 review note: since that change the evidence set is ALL parent lines
    # of the case (across every session) — compare.md must not read a before/
    # after drift in the memory layer as a quality change (口径切换).
    parent_rows = [str(turn.get("text") or "") for spec in case_sessions(case)
                   for turn in spec["turns"]]

    commits: list[dict[str, Any]] = []

    def run_commit(spec: dict[str, Any], session_id: str) -> dict[str, Any]:
        """One explicit finish + real worker beat for the session that ended."""
        record: dict[str, Any] = {"attempted": True, "session": spec["id"]}
        if commit_driver is None:
            # Skipped on purpose — either the tree under test has no Phase-2
            # commit pipeline (the pre-change baseline) or the run passed
            # --skip-commit; the caller names which one (Spec D-10 / FC-10).
            record["skipped_reason"] = commit_skip_reason
            return record
        record["finished"] = client.finish_session(parent["headers"], session_id)
        record.update(wait_for_commit(commit_driver, session_id))
        record["facts_document_chars"] = len(client.facts_document(session_id))
        return record

    for label, spec in enumerate(case_sessions(case), start=1):
        if not spec["turns"]:
            continue
        session_id = client.admit_session(parent["headers"])
        sessions[spec["id"]] = session_id
        session_turns[spec["id"]] = len(spec["turns"])
        stage_before = _stage(client.durable_state(session_id))
        for index, line in enumerate(spec["turns"], start=1):
            kind = str(line.get("kind") or "normal")
            text = str(line.get("text") or "")
            outcome = client.ask_brain(text, session_id, parent["user_id"],
                                       language=language)
            state = client.durable_state(session_id)
            stage_after = _stage(state)
            reply = outcome["reply"]
            turns.append({
                "case": case_id, "session": label, "session_id": spec["id"],
                "index": index, "kind": kind,
                # In-memory only: run_eval hashes it away before any artifact
                # is written (zero-raw-text artifact discipline).
                "question_text": text,
                "expect_no_ask": list(line.get("expect_no_ask") or []),
                "expect_clarify": bool(line.get("expect_clarify")),
                "expect_new_issue": bool(line.get("expect_new_issue")),
                # OV-P2 (AC-T4): the case pins the turns where the cross-session
                # return-visit confirm question must land (design 4.3 row 1).
                # Detection happens in run_eval while the raw reply is still in
                # memory; artifacts keep only the booleans.
                "expect_return_confirm": bool(line.get("expect_return_confirm")),
                # OV-P4 (设计 8.3): the per-turn turn-level assertion fields.
                "expect_direct_advice": bool(line.get("expect_direct_advice")),
                "expect_citations": bool(line.get("expect_citations")),
                "expect_language": str(line.get("expect_language") or ""),
                "expect_no_substring": [str(item) for item in
                                        (line.get("expect_no_substring") or [])],
                "answered_slots": list(answered),
                "stage_before": stage_before, "stage_after": stage_after,
                "reply": reply, "citations": outcome["citations"],
                "detected_language": str(reply_language_fn(reply)) if reply_language_fn else "",
                "latency_ms": outcome["latency_ms"], "error": outcome["error"],
            })
            answered.extend(str(s) for s in (line.get("gives") or [])
                            if str(s) not in answered)
            stage_before = stage_after
        if spec["commit_after"]:
            commits.append(run_commit(spec, session_id))

    # ``commit`` keeps the FIRST commit record for backward compatibility with
    # the P2/P3 artifacts (and for callers that only look at one commit); the
    # full list — one entry per ``commit_after`` session — rides in ``commits``.
    commit: dict[str, Any] = dict(commits[0]) if commits else {"attempted": False}

    # Memory-layer evidence session (P2 handover item 2): the LAST session that
    # actually COMMITTED (its durable-facts document is what the next session
    # would read); without any commit, the last played session is the working-
    # memory reference instead.
    evidence_spec = next((key for key in reversed(list(sessions))
                          if _committed(commits, key)), "")
    if not evidence_spec and sessions:
        evidence_spec = list(sessions)[-1]
    evidence_id = sessions.get(evidence_spec, "") if evidence_spec else ""
    committed_document = client.facts_document(evidence_id) if evidence_id else ""
    working_memory = client.durable_state(evidence_id) if evidence_id else {}

    return {
        "case": case_id,
        "description": str(case.get("description") or ""),
        "parent_label": parent.get("label", ""),
        "user_sha256": _sha(parent.get("user_id", "")),
        "sessions": {k: _sha(v) for k, v in sessions.items()},
        "session_turns": session_turns,
        "evidence_session": evidence_spec,
        "facts_expected": facts,
        "forbidden_memory": forbidden,
        "parent_lines": parent_rows,
        "commit": commit,
        "commits": commits,
        "committed_document": committed_document,
        "working_memory_slots": ((working_memory.get("facts") or {}).get("slots") or {}),
        # OV-P2 (Design 3.2): the durable core-issue fragment rides along so
        # the working-memory reference can judge the human-readable value
        # when the topic-subject slot carries only the internal enum.
        "working_memory_core_issue": str((working_memory.get("facts") or {}).get("core_issue") or ""),
        "working_memory_stage": _stage(working_memory),
        "turns": turns,
        "session_1_turns": session_turns.get("session_1", 0),
        "session_2_turns": session_turns.get("session_2", 0),
        "language": language,
    }


def _committed(commits: list[dict[str, Any]], session_id_sha: str) -> bool:
    """True when this session's commit finished (matched by its sha)."""
    return any(
        str(entry.get("session")) == session_id_sha
        and not entry.get("skipped_reason")
        and str((entry.get("job") or {}).get("status")) == "completed"
        for entry in commits)


def _stage(state: dict[str, Any]) -> str:
    return str((state or {}).get("stage") or "")


def _sha(value: str) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:16]


def run_replay(cases: list[dict[str, Any]], client: ReplayClient, *,
               commit_driver: BeatRunner | None = None,
               run_id: str = "",
               commit_skip_reason: str = "no_commit_pipeline_in_target_tree") -> list[dict[str, Any]]:
    """Replay every case with one synthetic parent per case (isolation per case).

    ``run_id`` is only ever HASHED into the phone (never pasted in), so an
    arbitrarily long run id can no longer push the number past E.164's 15
    digits (see :func:`synthetic_phone`).
    """
    run_id = run_id or uuid.uuid4().hex[:12]
    records: list[dict[str, Any]] = []
    for index, case in enumerate(cases, start=1):
        parent = client.login_parent(synthetic_phone(index, run_id))
        parent["label"] = f"eval_parent_{index}"
        records.append(run_case(case, client, parent, commit_driver=commit_driver,
                                commit_skip_reason=commit_skip_reason))
    return records


# ---------------------------------------------------------------------------
# Cleanup: the replay owns the parents it minted
# ---------------------------------------------------------------------------

# Child tables FIRST: ``chat_messages`` / ``session_memory`` reference
# ``chat_sessions.id``, so the conversation row must be reclaimed last. Which
# column filters a table is decided per tree from the columns that actually
# exist (``session_memory`` has no ``user_id`` column — see
# :func:`_reclaim_filter_column`). ``memory_commit_jobs`` has no FK on purpose
# (a purge job must outlive the user row); it is still reclaimed here because
# the rows belong to the synthetic parents this replay minted.
RECLAIM_TABLES = ("chat_messages", "session_memory", "chat_sessions",
                  "memory_commit_jobs", "safety_alerts", "session_reports",
                  "action_plans", "parent_memory_settings", "consent_records",
                  "deletion_requests", "user_identities")


def _reclaim_filter_column(columns: set[str]) -> str | None:
    """The column a table can be reclaimed by: ``user_id`` when it exists,
    otherwise ``session_id`` (``session_memory``), otherwise nothing safe."""
    if "user_id" in columns:
        return "user_id"
    if "session_id" in columns:
        return "session_id"
    return None


def _reclaim_error_code(exc: Exception) -> str:
    """Short reason code for a failed table reclaim (no SQL text, no values)."""
    code = getattr(exc, "code", "") or getattr(getattr(exc, "orig", None), "pgcode", "")
    return "reclaim_failed:" + type(exc).__name__ + (f":{code}" if code else "")


def cleanup_parents(client: ReplayClient, parents: list[dict[str, Any]],
                    beat_runner: BeatRunner | None = None,
                    database_url: str = "") -> dict[str, Any]:
    """Withdraw every synthetic parent, drain the purge queue, reclaim rows.

    The upstream (``viking://user/<uid>/``) namespace is deleted by the real
    purge beats; the preset books are resources, not user data, and stay.
    ``purge_drained`` is ``None`` when no purge beat ran at all (no runner or
    no parents), so a missing drain is visible in the artifacts instead of a
    silently absent key.
    """
    summary: dict[str, Any] = {"withdrawn": 0, "parents": len(parents),
                               "purge_drained": None}
    for parent in parents:
        try:
            summary["withdrawn"] += int(client.withdraw_parent(parent["headers"]))
        except Exception:  # noqa: BLE001
            pass
    if beat_runner is not None and parents:
        deadline = time.monotonic() + 120
        drained = False
        while time.monotonic() < deadline:
            try:
                beat_runner()
            except Exception:  # noqa: BLE001
                break
            if _pending_counts(database_url, [p["user_id"] for p in parents]) == 0:
                drained = True
                break
            time.sleep(2)
        summary["purge_drained"] = drained
    summary["rows_reclaimed"] = _reclaim_rows(database_url, [p["user_id"] for p in parents])
    return summary


def _pending_counts(database_url: str, user_ids: list[str]) -> int:
    """How many of the minted parents still have queued jobs / live sessions."""
    if not database_url or not user_ids:
        return -1
    try:
        from sqlalchemy import create_engine, text

        with create_engine(database_url).connect() as conn:
            jobs = int(conn.execute(text(
                "SELECT COUNT(*) FROM memory_commit_jobs WHERE user_id = ANY(:ids) "
                "AND status IN ('pending','accepted')"), {"ids": user_ids}).scalar() or 0)
            sessions = int(conn.execute(text(
                "SELECT COUNT(*) FROM chat_sessions WHERE user_id = ANY(:ids) "
                "AND status IN ('active','ready','queued')"),
                {"ids": user_ids}).scalar() or 0)
        return jobs + sessions
    except Exception:  # noqa: BLE001
        return -1


def _reclaim_rows(database_url: str, user_ids: list[str]) -> dict[str, Any]:
    """Delete the minted parents' local business rows (the account stays).

    - child tables go first (``chat_messages`` / ``session_memory`` reference
      ``chat_sessions``), the conversation row is reclaimed last;
    - the filter column is picked from the columns the table actually has
      (``session_memory`` is keyed by ``session_id`` only, no ``user_id``);
    - every table is reclaimed in its OWN transaction, so one failing table
      can no longer abort the whole transaction and leave the rest behind;
    - a table that cannot be reclaimed is recorded as
      ``{"error": <reason code>}`` instead of being silently skipped.
    """
    if not database_url or not user_ids:
        return {}
    from sqlalchemy import create_engine, text

    engine = create_engine(database_url)
    removed: dict[str, Any] = {}
    try:
        with engine.connect() as conn:
            columns: dict[str, set[str]] = {}
            for table_name, column_name in conn.execute(text(
                    "SELECT table_name, column_name FROM information_schema.columns "
                    "WHERE table_name = ANY(:names)"),
                    {"names": list(RECLAIM_TABLES)}).fetchall():
                columns.setdefault(str(table_name), set()).add(str(column_name))
            session_ids = [str(row[0]) for row in conn.execute(text(
                "SELECT id FROM chat_sessions WHERE user_id = ANY(:ids)"),
                {"ids": user_ids}).fetchall()]
    except Exception as exc:  # noqa: BLE001 - no schema access, nothing to filter by
        engine.dispose()
        return {"_plan": {"error": _reclaim_error_code(exc)}}

    for table in RECLAIM_TABLES:
        column = _reclaim_filter_column(columns.get(table, set()))
        ids = session_ids if column == "session_id" else user_ids
        if column is None:
            removed[table] = {"error": "reclaim_no_filter_column"}
            continue
        if not ids:
            if column == "session_id" and "chat_sessions" in columns:
                # Provable empty: session-scoped rows must reference a
                # chat_sessions row, and the query above (run before any
                # delete) found none for these users.
                removed[table] = 0
            else:
                removed[table] = {"error": "reclaim_no_ids_for_column"}
            continue
        try:
            with engine.begin() as conn:
                removed[table] = int(conn.execute(
                    text(f"DELETE FROM {table} WHERE {column} = ANY(:ids)"),
                    {"ids": ids}).rowcount or 0)
        except Exception as exc:  # noqa: BLE001 - one table must not poison others
            removed[table] = {"error": _reclaim_error_code(exc)}
    engine.dispose()
    return removed
