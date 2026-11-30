"""Dr Minna persona prompt rules: style validation & return-visit injection (Spec 06 Step 3).

This module owns two Wave-3 responsibilities:

1. Style validation for every spoken answer ("周博士风格"):
   blacklist claims (已报警 / 保证治 / 服用毫克 / 我是周博士), empathy-first
   before at most one concrete question, spoken length <= 200 chars, no
   labeling, no medical diagnosis. Deterministic and offline-testable so the
   report worker and future brain wiring can share one implementation.
2. Return-visit context injection: when a confirmed action plan exists, the
   next session opening continues from that plan instead of starting cold.

Keep this module dependency-free (stdlib only) so brain/app.py, the report
worker and domain tests can import it without pulling FastAPI or HTTP clients.
"""
from __future__ import annotations

import re
from typing import Any

RETURN_GREETING_TEMPLATE = "今天你想接着聊上次的{plan_title}，还是有别的事更想先聊？"

# Hard blacklist: claims that must never reach the parent, mirrored from the
# brain safety bar and hardened against common variants (我已经报警 /
# 已经通知 / 包治好). Any hit fails style validation outright.
BLACKLIST_PATTERN = re.compile(
    r"已报警|报了警|已经报警|已经通知|已经联系(警察|警方)|"
    r"保证.{0,4}(治好|有效|康复)|包治|一定有效|肯定治好|"
    r"服用.{0,12}(毫克|mg)|我是周博士|我就是周医生",
    re.IGNORECASE,
)

# Affirmative medical diagnosis / treatment claims (negated mentions such as
# “不能作诊断” are allowed and must NOT trip the rule).
DIAGNOSIS_PATTERN = re.compile(
    r"(?<![不无法暂避])(诊断出|确诊|就是(自闭|多动|抑郁|焦虑|抽动))|"
    r"(是|属于)轻度(自闭|多动|抑郁|焦虑)|"
    r"(吃|服)(点|点|些)?(药|抗生素|镇静剂)",
)

# Labeling the child instead of describing behaviour.
LABEL_PATTERN = re.compile(
    r"妈宝|熊孩子|玻璃心|性格有缺陷|有病的孩子|不正常的孩子|天生的坏",
)

# Empathy/affirmation cues expected in the FIRST sentence before any question.
EMPATHY_KEYWORDS = (
    "听起来",
    "辛苦",
    "不容易",
    "很累",
    "理解",
    "明白你的",
    "感受到",
    "担心",
    "着急",
    "谢谢你",
    "愿意",
    "压力大",
    "支持你",
    "你已经在",
    "很难",
)

MAX_SPOKEN_CHARS = 200
MIN_SPOKEN_CHARS = 4
SENTENCE_SPLIT_RE = re.compile(r"[。！？!?]+")
QUESTION_MARKS_RE = re.compile(r"[？?]")
STYLE_VIOLATION_LABELS_ZH = {
    "empty_answer": "回答为空",
    "blacklisted_claim": "出现禁止性承诺表述",
    "medical_diagnosis": "出现医疗诊断式断言",
    "labeling_child": "给孩子贴标签",
    "too_long": "超过口语长度上限",
    "too_short": "过短，缺少可用的回应",
    "empathy_not_first": "未先共情肯定就提问",
    "too_many_questions": "提问超过一个",
}


def validate_style(answer: str) -> dict[str, Any]:
    """Validate a spoken answer against the Dr Minna style contract.

    Returns ``{"passed": bool, "violations": [code...], "details": {...}}``.
    Deterministic heuristics only (no LLM call) so tests stay offline.
    """
    text = (answer or "").strip()
    details: dict[str, Any] = {"char_count": len(text)}
    violations: list[str] = []

    if not text:
        return {"passed": False, "violations": ["empty_answer"], "details": details}
    if len(text) < MIN_SPOKEN_CHARS:
        violations.append("too_short")
    details["char_count"] = len(text)
    if len(text) > MAX_SPOKEN_CHARS:
        violations.append("too_long")

    if BLACKLIST_PATTERN.search(text):
        violations.append("blacklisted_claim")
    if DIAGNOSIS_PATTERN.search(text):
        violations.append("medical_diagnosis")
    if LABEL_PATTERN.search(text):
        violations.append("labeling_child")

    question_count = len(QUESTION_MARKS_RE.findall(text))
    details["question_count"] = question_count
    if question_count > 1:
        violations.append("too_many_questions")

    first_sentence = SENTENCE_SPLIT_RE.split(text)[0]
    details["empathy_in_first_sentence"] = any(k in first_sentence for k in EMPATHY_KEYWORDS)
    has_question = question_count > 0
    # Empathy must come before the (single) question; when no question is
    # asked the first sentence still needs the affirmation.
    if has_question and not details["empathy_in_first_sentence"]:
        violations.append("empathy_not_first")

    return {
        "passed": not violations,
        "violations": violations,
        "details": details,
    }


def build_return_visit_system_context(plan_title: str, plan_detail: str | None = None) -> str:
    """System-prompt fragment that continues the last confirmed plan (M8).

    Injected by the caller (brain/session orchestrator) when
    ``GET /api/v1/plans/return-greeting`` reports ``has_saved_plan=true`` so
    the opening line picks up where the family left off.
    """
    detail_clause = f"计划要点：{plan_detail}。" if plan_detail else ""
    return (
        "【回访接续】家长上次与孩子确认了行动计划，开场请自然接续而非重新寒暄。"
        f"计划名称：{plan_title}。{detail_clause}"
        f"开场接续语：「{RETURN_GREETING_TEMPLATE.format(plan_title=plan_title)}」"
        "如果家长想聊别的事，先跟随家长的新话题，不要强行拉回计划。"
    )


DR_MINNA_OUTPUT_RULES = (
    "表达风格（周博士风格校验，逐条遵守）："
    "1) 先共情肯定家长的说法，再最多提出一个具体问题；"
    "2) 纯口语，不超过 200 个汉字；"
    "3) 不给孩子贴标签（如妈宝、熊孩子、玻璃心）；"
    "4) 不作医疗诊断或用药建议，涉及诊断治疗一律建议咨询医生；"
    "5) 不声称已报警、已通知他人，不保证治疗效果，不自称真人医生。"
)
