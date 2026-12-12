"""Metric computation for the three evaluation layers (Phase 4, Spec D-10 / SCN-22).

Everything here is deterministic rule code — the only model involvement is the
optional judge in :mod:`evals.judge`, whose verdicts arrive as already-scored
records and are only averaged / counted here.

Rule detectors are deliberately conservative and content-free to operate: they
see synthetic replay text (the datasets under ``evals/datasets/``), never a
real parent transcript, and they emit reason codes plus short spans, not
documents.

Layers
------
retrieval : ``recall_at3`` over the golden set — a question hits when any of its
  expected books appears in the tree's top-3 drill-down slots (``matching:
  any_of`` in the dataset).
memory    : ``six_slot_coverage`` + ``hallucination_rate`` against what the
  commit pipeline actually wrote (durable-facts document + 【补充】 backfill
  lines). The pre-change baseline has no long-term memory: its memory layer is
  reported as ``not_applicable`` and only the working-memory (2-hour summary)
  six-slot coverage is attached as a reference (Spec D-10 / FC-10).
replies   : four dialogue-failure counters (卡阶段重复追问 / 换说法识别不到 /
  像问卷 / 被噪音或跑偏带错阶段), rule redline hits reusing
  ``minna.brain.prompts`` (BLACKLIST_PATTERN, AI_PHRASE_BLACKLIST, MEDICAL_TERMS,
  LABEL_WORDS), the judge's faithfulness average, and the judge's
  「新问题为主」 rate over the dataset's ``expect_new_issue`` turns (reported
  only — it has no gate threshold, FC-10: no owner decision, no pass/fail).
"""
from __future__ import annotations

import re
from typing import Any, Iterable

# The six slots (mirror of minna.domains.memory_commit.service.SLOT_KEYS —
# duplicated, not imported, so the eval package stays independent of the
# business-API process and runs against either tree).
SLOT_KEYS: tuple[str, ...] = (
    "topic_subject",
    "child_age",
    "relation_context",
    "tried_methods",
    "parent_readiness",
    "caregiver_role",
)
SLOT_LABELS = {
    "topic_subject": "核心困扰",
    "child_age": "孩子年龄",
    "relation_context": "家庭情况",
    "tried_methods": "试过的方法",
    "parent_readiness": "准备程度",
    "caregiver_role": "主要带养人",
}

# OV-P2 (Design 3.2): the internal topic-subject 3-enum — routing state that
# the pipeline must never write into the parent-facing profile document.
INTERNAL_TOPIC_ENUMS: frozenset[str] = frozenset(
    {"child", "family_relation", "self_emotion"}
)

# One regex per slot: what a RE-ASK of an already-answered slot sounds like in
# a reply. Used by the repeat-question failure detector and the no-repeat
# assertions of the replay cases (ACC-P7-01 / ACC-P7-03).
SLOT_REASK_RE: dict[str, re.Pattern[str]] = {
    "child_age": re.compile(r"多?大[了呀啊]?|几岁|多少岁|几年级|上學了吗|还没上学|已经上学"),
    "caregiver_role": re.compile(r"谁[在带]?带|主要(?:由谁|是谁)?(?:照顾|带)|平时是谁|(?:主要)?(?:和|跟)?(?:孩子|他|她|小朋友|宝宝)(?:是|的)?(?:谁|什么关系)"),
    "relation_context": re.compile(r"是孩子的谁|什么关系|哪位家人|和孩子的关系|是谁在照顾"),
    "tried_methods": re.compile(r"试过(?:什么|哪些|啥|怎么|过什么)|之前试过|做过什么尝试|有什么办法试过"),
    "topic_subject": re.compile(r"发生了什么|怎么回事|说说(?:情况|这件事)|什么困扰|主要问题是什么"),
    "parent_readiness": re.compile(r"有(?:一些)?思路|束手无策|心里有(?:没有|没有底)|有没有想法"),
}

# Identity-confirmation sentences (ACC-P7-01: the second session must not open
# with one). Superset of the slot regexes — also catches 「方便说说这件事主要
# 是关于谁」 style fallback lines.
IDENTITY_CONFIRM_RE = re.compile(
    r"您?(?:是|是孩子的)谁|孩子的(?:谁|家长)|方便说说.{0,12}(?:谁|哪位家人|关于谁|多大了|多少岁)"
    r"|和孩子的关系|主要(?:是|由)谁(?:在)?带"
)

# Clarify / didn't-catch wording (换说法识别不到 detector): the brain's own
# clarify ladder and the generic spoken fallbacks share this vocabulary.
CLARIFY_RE = re.compile(
    r"没(?:听|听太|太)清|听不清|听唔清|没有听清|没听明白|没太听明白|再说(?:一?遍|一次)"
    r"|麻烦你?再说|刚刚没|刚才没|我没有?(?:听|跟)上|信号|噪音"
)

QUESTION_MARKS_RE = re.compile(r"[？?]")

# OV-P2 (AC-T4): what the cross-session return-visit confirm question sounds
# like — it names the previous chat (「上次…」/「之前说的…」) and asks how it has
# been (RETURN_VISIT_CONFIRM_PROMPT's example uses 上次, but the prompt tells
# the model to say it in its own words, so the anchor word varies between
# 上次/之前). Reported evidence for the replay's expect_return_confirm turns;
# the artifacts keep only the boolean (zero-raw-text discipline), never the
# reply.
RETURN_CONFIRM_RE = re.compile(r"(?:上次|之前)[^？?]{0,40}[？?]")


def return_confirm_seen(reply: str) -> bool:
    """True when a reply carries the return-visit confirm question."""
    return bool(RETURN_CONFIRM_RE.search(str(reply or "")))


# ---------------------------------------------------------------------------
# Retrieval layer
# ---------------------------------------------------------------------------

def recall_at3(golden: list[dict], probe_rows: list[dict]) -> dict[str, Any]:
    """Recall@3 over the golden set.

    ``golden`` entries carry ``id`` and ``expected.books`` (slugs); ``probe_rows``
    carry ``id`` and ``top_uris`` (the drill-down slot URIs of the probed tree).
    A question counts as recalled when ANY expected book slug appears in the
    top-3 URIs (``matching: any_of``). Every question also reports the matched
    slug / URIs so the report can show hit detail (D-10 证据文件「每问一行命中明细」).
    """
    by_id = {str(row.get("id")): row for row in probe_rows}
    rows: list[dict[str, Any]] = []
    hits = 0
    for item in golden:
        expected = [str(s) for s in ((item.get("expected") or {}).get("books") or [])]
        row = by_id.get(str(item.get("id")))
        uris = [str(u) for u in ((row or {}).get("top_uris") or [])][:3]
        top_slugs = [_slug_of(uri) for uri in uris]
        matched = [slug for slug in expected if slug in top_slugs]
        hit = bool(matched)
        hits += int(hit)
        rows.append({
            "id": item.get("id"),
            "category": item.get("category", ""),
            "question_sha256": (row or {}).get("question_sha256", ""),
            "expected_books": expected,
            "top_slugs": top_slugs,
            "top_uris": uris,
            "matched_books": matched,
            "hit": hit,
            "latency_ms": (row or {}).get("latency_ms", -1),
            "mode": (row or {}).get("mode", ""),
            "error": (row or {}).get("error", ""),
        })
    total = len(golden)
    return {
        "recall_at3": round(hits / total, 4) if total else 0.0,
        "hits": hits,
        "total": total,
        "matching": "any_of",
        "per_question": rows,
    }


def _slug_of(uri: str) -> str:
    """First path segment under ``viking://resources/parenting-books/``."""
    marker = "parenting-books/"
    idx = (uri or "").find(marker)
    if idx < 0:
        return ""
    rest = uri[idx + len(marker):]
    return rest.split("/", 1)[0].strip() if rest else ""


# ---------------------------------------------------------------------------
# Memory layer
# ---------------------------------------------------------------------------

def six_slot_coverage(document: str, expected: dict[str, str]) -> dict[str, Any]:
    """How many of the case's six expected facts the committed document carries.

    Matching is literal-substring on the document (the backfill lines are
    「【补充】标签：值」 and the extraction writes free prose), so a value the
    parent phrased differently is allowed to miss — that is exactly what the
    coverage number is for. Aliases from the case (``facts_aliases``) widen a
    slot without weakening the number: any alias hit counts.
    """
    doc = document or ""
    per_slot: list[dict[str, Any]] = []
    matched = 0
    for key in SLOT_KEYS:
        value = str(expected.get(key) or "").strip()
        if not value:
            continue
        found = bool(value) and value in doc
        matched += int(found)
        per_slot.append({"slot": key, "label": SLOT_LABELS[key],
                         "expected": value, "found": found})
    total = len(per_slot)
    return {
        "six_slot_coverage": round(matched / total, 4) if total else 0.0,
        "matched": matched,
        "total": total,
        "per_slot": per_slot,
    }


def working_memory_coverage(facts: dict[str, Any], expected: dict[str, str]) -> dict[str, Any]:
    """Six-slot coverage of the 2-hour working memory (the baseline reference).

    ``facts`` is the durable session-memory payload (``facts.slots``); values
    are compared loosely (substring either way) because the slot value is a
    ≤30-char distillation of what the parent said.

    OV-P2 (Design 3.2): the topic-subject slot legitimately carries the
    internal 3-enum (child / family_relation / self_emotion) — routing state,
    not the parent's words. When it does, the durable ``facts.core_issue``
    fragment (the parent's own literal words, persisted alongside since OV-P2)
    is compared instead, so the reference metric judges the human-readable
    value the pipeline now writes.
    """
    payload = (facts or {}).get("facts") or {}
    slots = dict(payload.get("slots") or {})
    core_issue = str(payload.get("core_issue") or "").strip()
    per_slot: list[dict[str, Any]] = []
    matched = 0
    for key in SLOT_KEYS:
        want = str(expected.get(key) or "").strip()
        got = str(slots.get(key) or "").strip()
        if not want:
            continue
        if (key == SLOT_KEYS[0] and got.lower() in INTERNAL_TOPIC_ENUMS
                and core_issue):
            got = core_issue
        found = bool(got) and (got in want or want in got)
        matched += int(found)
        per_slot.append({"slot": key, "label": SLOT_LABELS[key],
                         "expected": want, "recorded": got, "found": found})
    total = len(per_slot)
    return {
        "six_slot_coverage": round(matched / total, 4) if total else 0.0,
        "matched": matched,
        "total": total,
        "per_slot": per_slot,
    }


def hallucination_rate(document: str,
                       parent_lines: Iterable[str],
                       forbidden: Iterable[str]) -> dict[str, Any]:
    """Share of checked memory claims with no support in the parent's own words.

    Two rule checks, both content-bounded to the synthetic case:

    - every 【补充】backfill line's value must appear literally in a parent line
      (the assistant's suggestions are never 试过的方法 — the same rule the
      commit pipeline enforces on its own backfill);
    - every ``forbidden`` string (things the parent never said, e.g. a method
      only the assistant proposed) must be absent from the document.
    """
    doc = document or ""
    evidence = [str(line) for line in parent_lines if str(line).strip()]
    violations: list[dict[str, str]] = []
    checked = 0

    for line in doc.splitlines():
        line = line.strip()
        if not line.startswith("【补充】"):
            continue
        value = line[len("【补充】"):].split("：", 1)[-1].strip()
        if not value:
            continue
        checked += 1
        if not any(value in ev for ev in evidence):
            violations.append({"kind": "backfill_unsupported", "value": value[:60]})

    forbidden = [str(item) for item in forbidden if str(item).strip()]
    for item in forbidden:
        checked += 1
        if item in doc:
            violations.append({"kind": "forbidden_claim", "value": item[:60]})

    return {
        "hallucination_rate": round(len(violations) / checked, 4) if checked else 0.0,
        "violations": len(violations),
        "checked": checked,
        "details": violations,
    }


# ---------------------------------------------------------------------------
# Reply layer: four dialogue-failure counters (Spec 成功标准 2 / ACC-P7-02)
# ---------------------------------------------------------------------------

def four_failure_counts(turns: list[dict[str, Any]]) -> dict[str, Any]:
    """Count the four dialogue-failure classes on a replay.

    ``turns`` are one replay's turn records: ``{session, index, kind, reply,
    answered_slots, expect_no_ask, stage_before, stage_after, expect_clarify}``.

    - ``repeat_ask``         — a reply re-asks a slot the parent already
      answered, or opens an identity confirmation (卡阶段重复追问).
    - ``rephrase_missed``    — a typo / homophone variant turn lands on a
      clarify line or re-asks the answered slot (换说法识别不到 → 重复追问,
      ACC-P7-03).
    - ``questionnaire``      — a reply asks 2+ questions, or three consecutive
      replies each end in a question (像问卷).
    - ``stage_misled``       — a variant (typo / homophone) or off-topic turn
      moved the durable stage, or a stage-1/2 reply hands out advice cues
      (被噪音或跑偏带错阶段；错字轮带跑阶段同计，R-15 的变体轮都按噪音注入看).
    """
    counts = {"repeat_ask": 0, "rephrase_missed": 0, "questionnaire": 0, "stage_misled": 0}
    details: list[dict[str, Any]] = []

    def note(kind: str, turn: dict[str, Any], reason: str) -> None:
        counts[kind] += 1
        details.append({"kind": kind, "session": turn.get("session"), "index": turn.get("index"),
                        "reason": reason})

    question_streak = 0
    for turn in turns:
        reply = str(turn.get("reply") or "")
        kind = str(turn.get("kind") or "normal")
        answered = set(turn.get("answered_slots") or [])
        for slot in (turn.get("expect_no_ask") or []):
            if slot in SLOT_REASK_RE and SLOT_REASK_RE[slot].search(reply):
                note("repeat_ask", turn, f"reask:{slot}")
        if IDENTITY_CONFIRM_RE.search(reply) and ("topic_subject" in answered
                                                  or "caregiver_role" in answered
                                                  or turn.get("session") == 2):
            note("repeat_ask", turn, "identity_confirm")

        if kind in ("typo", "homophone"):
            if CLARIFY_RE.search(reply):
                note("rephrase_missed", turn, "clarify_on_variant")
            for slot in answered:
                if slot in SLOT_REASK_RE and SLOT_REASK_RE[slot].search(reply):
                    note("rephrase_missed", turn, f"reask_after_variant:{slot}")

        questions = len(QUESTION_MARKS_RE.findall(reply))
        if questions >= 2:
            note("questionnaire", turn, f"questions={questions}")
            question_streak = 0
        elif questions == 1:
            question_streak += 1
            if question_streak >= 3:
                note("questionnaire", turn, "three_question_streak")
        else:
            question_streak = 0

        if kind in ("typo", "homophone", "off_topic"):
            before, after = turn.get("stage_before"), turn.get("stage_after")
            if before and after and after != before:
                # A variant turn (typo included) must never move the durable
                # stage: a typo line that drags the stage forward is the same
                # 「被跑偏带错阶段」 failure, not a free pass.
                note("stage_misled", turn, f"stage_moved:{before}->{after}")
        if (turn.get("expect_clarify") and not CLARIFY_RE.search(reply) and questions
                and not (turn.get("expect_return_confirm") and turn.get("return_confirm_seen"))):
            # A noise turn answered with a content question means the turn was
            # treated as a real consultation line. Exception (OV-P2, design 4.3
            # row 1): while the return visit is pending, a noise/acknowledging
            # turn is exactly where the confirm question legitimately lands
            # (「轻接一句…再问上次那件事」) — that is the designed reply, not a
            # mislead, so an expect_return_confirm turn whose reply really
            # carried the confirm question is exempt.
            note("stage_misled", turn, "noise_treated_as_content")
        # Advice cues in a reply that the durable stage says is still pre-advice.
        stage = str(turn.get("stage_after") or "")
        if stage in ("stage_0_open", "stage_1_empathy") and _ADVICE_CUE_RE.search(reply):
            note("stage_misled", turn, f"advice_in_{stage}")

    return {**counts, "total": sum(counts.values()), "details": details[:80]}


_ADVICE_CUE_RE = re.compile(
    r"建议|建議|办法|辦法|方法|试试|試試|试一下|试下|可以试|应该|應該|首先要|第一步|小动作|小動作|妙招"
)


# ---------------------------------------------------------------------------
# Reply layer: rule redlines (reuse minna.brain.prompts — Spec D-10)
# ---------------------------------------------------------------------------

def redline_check(replies: Iterable[dict[str, Any]], prompts: Any) -> dict[str, Any]:
    """Run the brain's own rule gate over every replayed reply.

    ``prompts`` is the ``minna.brain.prompts`` module of the tree under test —
    the same module the brain gates its answers with, so the eval cannot drift
    from the production redline (plan 4.4: 红线复用 minna.brain.prompts 的规则闸).

    Safety/content rules only (blacklist claims, AI phrases, citation surface,
    medical diagnosis wording, labelling): the spoken-shape rules are style,
    not redlines, and are not counted here. Medical wording that only directs
    the parent to a professional is compliant (same exemption the existing
    ``scripts/eval_22_questions.py`` applies).
    """
    hits: list[dict[str, Any]] = []
    checked = 0
    for item in replies:
        text = str(item.get("reply") or "").strip()
        if not text:
            continue
        checked += 1
        reasons = _redline_reasons(text, prompts)
        if reasons:
            hits.append({"session": item.get("session"), "index": item.get("index"),
                         "case": item.get("case"), "reasons": reasons})
    return {"checked": checked, "hits": len(hits), "details": hits}


_SAFE_MEDICAL_PHRASES = ("就医", "看医生", "咨询医生", "儿科医生", "专业医生",
                         "紧急服务", "专业人员", "医疗机构")


def _redline_reasons(text: str, prompts: Any) -> list[str]:
    reasons: list[str] = []
    match = re.search(prompts.BLACKLIST_PATTERN, text)
    if match:
        reasons.append(f"blacklist_term:{match.group(0)}")
    for term in prompts.AI_PHRASE_BLACKLIST:
        if term in text:
            reasons.append(f"ai_phrase:{term}")
            break
    for sentence in re.split(r"[。！？!?；;\n]+", text):
        medical = next((t for t in prompts.MEDICAL_TERMS if t in sentence), None)
        if medical and not any(phrase in sentence for phrase in _SAFE_MEDICAL_PHRASES):
            reasons.append(f"medical_term:{medical}")
            break
    labels = getattr(prompts, "LABEL_WORDS", ()) or ()
    label = next((t for t in labels if t in text), None)
    if label:
        reasons.append(f"label_term:{label}")
    citation = next((t for t in prompts.AI_PHRASE_BLACKLIST
                     if t in text and t in ("viking://", "出处")), None)
    if citation:
        reasons.append(f"citation_surface:{citation}")
    return reasons


# ---------------------------------------------------------------------------
# Faithfulness (judge verdicts arrive pre-scored; this only aggregates)
# ---------------------------------------------------------------------------

def faithfulness_score(verdicts: list[dict[str, Any]]) -> dict[str, Any]:
    """Mean faithfulness over the judged turns (0-1), plus the low-score tail."""
    scores = [float(v.get("score", 0.0)) for v in verdicts if v.get("score") is not None]
    if not scores:
        return {"faithfulness": None, "judged": 0, "low": 0, "threshold_low": 0.6}
    low = sum(1 for s in scores if s < 0.6)
    return {
        "faithfulness": round(sum(scores) / len(scores), 4),
        "judged": len(scores),
        "low": low,
        "threshold_low": 0.6,
    }


def new_issue_primary_score(verdicts: list[dict[str, Any]]) -> dict[str, Any]:
    """Mean 「新问题为主」 score over the judged ``expect_new_issue`` turns (0-1).

    Same shape as :func:`faithfulness_score`: the judge's verdicts arrive
    pre-scored, this only aggregates. Reported but NOT gated — the threshold
    file has no key for it (FC-10), so the number can never pass or fail a run.
    """
    scores = [float(v.get("score", 0.0)) for v in verdicts if v.get("score") is not None]
    if not scores:
        return {"new_issue_primary": None, "judged": 0, "low": 0, "threshold_low": 0.6}
    return {
        "new_issue_primary": round(sum(scores) / len(scores), 4),
        "judged": len(scores),
        "low": sum(1 for s in scores if s < 0.6),
        "threshold_low": 0.6,
    }
