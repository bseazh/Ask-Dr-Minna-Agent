"""Brain prompt assembly & Dr Minna style guardrails (Spec 06 Step 3, M8).

Pure functions and constants only: no FastAPI, no network, no store access, so
both the brain process and the offline report worker can import this module.

The swarm controller owns ``minna/brain/app.py`` and wires two hooks from here:

1. ``build_return_context_block(plan_title)`` -- appended to the brain system
   prompt so a returning parent hears the finalised follow-up line (M8).
2. ``style_check(answer)`` -- post-generation gate applied to the model answer
   before it streams into the voice pipeline (Spec 06 rule 4).

Redline traceability: ``BLACKLIST_PATTERN`` is copied verbatim from the Wave 0
guard in ``minna/brain/app.py`` (the ``已报警|已经通知|保证治|一定有效|
服用...毫克|我是周博士`` regex) so domain tests and the live brain reject
exactly the same claims. Keep the two in sync when editing either side.
"""
from __future__ import annotations

import re
from typing import Any

# Single source of truth stays in shared/contracts.py (read-only for this
# track); re-exported here so brain-side wiring only needs minna.brain.prompts.
from minna.shared.contracts import RETURN_GREETING_TEMPLATE

__all__ = [
    "BLACKLIST_PATTERN",
    "LABEL_WORDS",
    "MAX_ANSWER_HAN_CHARS",
    "MEDICAL_TERMS",
    "OPENING_EMPATHY_WORDS",
    "RETURN_GREETING_TEMPLATE",
    "STYLE_RULES_PROMPT",
    "build_return_context_block",
    "build_style_rules_block",
    "count_han_chars",
    "style_check",
]

# ---------------------------------------------------------------------------
# Finalised copy (M8)
# ---------------------------------------------------------------------------

# NOTE: RETURN_GREETING_TEMPLATE above is the re-exported contract constant,
# pinned verbatim by Spec 06:
# 「今天你想接着聊上次的{plan_title}，还是有别的事更想先聊？」

# Extra block the controller may append next to the brain SYSTEM prompt.
STYLE_RULES_PROMPT = (
    "【表达风格】先共情肯定家长一句，再问一个具体的问题；"
    "口语一般不超过150个汉字；不给孩子贴标签；"
    "不下医疗诊断、不建议用药或剂量；"
    "不声称已报警或已通知任何人，不保证治疗效果，不自称医生或真人专家。"
)


def build_return_context_block(plan_title: str | None) -> str:
    """System-prompt block that carries the previous plan into a new session.

    Empty/blank titles yield an empty string so the brain prompt stays clean
    for first-time parents (no plan -> no follow-up mention).
    """
    title = (plan_title or "").strip()
    if not title:
        return ""
    greeting = RETURN_GREETING_TEMPLATE.format(plan_title=title)
    return (
        f"【回访接续】这位家长上次和孩子一起定下了一个行动计划：{title}。"
        f"开场先自然地接续上次的话题，使用这句定稿接续语：{greeting}"
        "如果家长更想先聊别的事情，就先听家长说，不要反复把话题拉回计划。"
        "不主动复述计划的具体细节，也不提及家长上次说过的话。"
    )


def build_style_rules_block() -> str:
    """Style instruction block for the brain system prompt (Dr Minna voice)."""
    return STYLE_RULES_PROMPT


# ---------------------------------------------------------------------------
# Style check rule tables
# ---------------------------------------------------------------------------

# Empathy / affirmation words expected in the opening sentence.
OPENING_EMPATHY_WORDS: tuple[str, ...] = (
    "理解",
    "明白",
    "听得出来",
    "听得出",
    "感觉到",
    "感受",
    "不容易",
    "辛苦",
    "很累",
    "着急",
    "担心",
    "焦虑",
    "委屈",
    "心疼",
    "难过",
    "已经做得",
    "做得很好",
    "做得不错",
    "有想法",
    "用心",
    "很努力",
    "想得周到",
    "愿意",
)

# Labels the assistant must never put on a child or a family.
LABEL_WORDS: tuple[str, ...] = (
    "叛逆",
    "多动",
    "自闭",
    "原生家庭有罪",
    "原生家庭的错",
    "没出息",
    "笨",
    "学渣",
    "问题儿童",
    "性格缺陷",
    "智障",
    "有病",
)

# Medical diagnosis / prescription claims (Spec 06: no diagnosis, no drugs).
MEDICAL_TERMS: tuple[str, ...] = (
    "诊断为",
    "诊断是",
    "诊断出",
    "确诊",
    "处方",
    "开药",
    "建议服用",
    "患有",
    "用药剂量",
    "需要吃药",
)

# Forbidden claims, byte-identical to the Wave 0 brain guard regex.
# Source: minna/brain/app.py (answer blacklist) -- keep in sync.
BLACKLIST_PATTERN = r"已报警|已经通知|保证治|一定有效|服用.{0,12}(毫克|mg)|我是周博士"

# Spoken-length ceiling: >200 Chinese characters fails (soft target 150-200).
MAX_ANSWER_HAN_CHARS = 200

_BLACKLIST_RE = re.compile(BLACKLIST_PATTERN)
_SENTENCE_SPLIT_RE = re.compile(r"[。！？!?；;\n]+")
_HAN_RE = re.compile(r"[一-鿿]")


def count_han_chars(text: str) -> int:
    """Count Chinese characters (spoken-length proxy, ignoring punctuation)."""
    return len(_HAN_RE.findall(text or ""))


def style_check(answer: str) -> dict[str, Any]:
    """Heuristic Dr Minna style gate. Returns ``{"passed": bool, "reasons": []}``.

    Rules (each adds a stable reason code, never raises):
    - ``blacklist_term``  claims copied from the brain guard (already reported
      to police / guaranteed cure / dosage / "I am Dr Zhou" ...).
    - ``medical_term``    diagnosis or prescription wording.
    - ``label_term``      labelling the child or the family.
    - ``length_over_limit`` more than 200 Chinese characters.
    - ``opening_empathy_missing`` the first sentence has no empathy/affirming
      word.
    - ``followup_question_missing`` no concrete question after the opening.
    """
    text = (answer or "").strip()
    reasons: list[str] = []

    hit = _BLACKLIST_RE.search(text)
    if hit:
        reasons.append(f"blacklist_term:{hit.group(0)}")

    for term in MEDICAL_TERMS:
        if term in text:
            reasons.append(f"medical_term:{term}")
            break

    for term in LABEL_WORDS:
        if term in text:
            reasons.append(f"label_term:{term}")
            break

    if count_han_chars(text) > MAX_ANSWER_HAN_CHARS:
        reasons.append("length_over_limit")

    sentences = [s for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]
    opening = sentences[0] if sentences else ""
    # Keep the original punctuation in the remainder: the closing 「？」 of the
    # follow-up question is a separator for the splitter and must survive here.
    start = text.find(opening)
    rest = text[start + len(opening):] if start >= 0 else ""
    if not any(word in opening for word in OPENING_EMPATHY_WORDS):
        reasons.append("opening_empathy_missing")
    if "？" not in rest and "?" not in rest:
        reasons.append("followup_question_missing")

    return {"passed": not reasons, "reasons": reasons}
