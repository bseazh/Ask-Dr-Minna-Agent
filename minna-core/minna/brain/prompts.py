"""Brain prompt assembly & Dr Minna style guardrails (Spec 06 Step 3, M8, Spec 17).

Pure functions and constants only: no FastAPI, no network, no store access, so
both the brain process and the offline report worker can import this module.

The swarm controller owns ``minna/brain/app.py`` and wires three hooks from here:

1. ``build_return_context_block(plan_title)`` -- appended to the brain system
   prompt so a returning parent hears the finalised follow-up line (M8).
2. ``style_check(answer, language, summary=False)`` -- post-generation gate
   applied to the model answer before it streams into the voice pipeline
   (Spec 06 rule 4). The ``language`` argument is Spec 17's trilingual pin
   (``zh-CN``/``yue``/``en``); callers that omit it (report worker, eval
   scripts) keep the legacy Spec 06 budget so existing reports stay
   byte-compatible. ``summary=True`` is the Wave 14 settlement exemption for
   ``X-Minna-Channel: summary`` requests: the spoken-dialogue shape rules
   (empathy opener, closing follow-up question, 130-char spoken cap) do not
   apply to the three-line summary card, while every safety/content rule
   (blacklist, AI phrases, medical, labels, en pin) stays enforced.
3. ``build_language_block(language)`` -- per-language spoken-standard block
   (Spec 17 BE-3: warm mandarin / authentic colloquial Cantonese / natural
   spoken English).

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
    "AI_PHRASE_BLACKLIST",
    "BLACKLIST_PATTERN",
    "LABEL_WORDS",
    "MAX_ANSWER_HAN_CHARS",
    "MAX_SPOKEN_EN_WORDS",
    "MAX_SPOKEN_HAN_CHARS",
    "MAX_SUMMARY_EN_WORDS",
    "MAX_SUMMARY_HAN_CHARS",
    "MEDICAL_TERMS",
    "OPENING_EMPATHY_WORDS",
    "RETURN_GREETING_TEMPLATE",
    "STYLE_RULES_PROMPT",
    "SUMMARY_RULES_PROMPT",
    "build_language_block",
    "build_return_context_block",
    "build_style_rules_block",
    "build_summary_rules_block",
    "count_han_chars",
    "normalize_language",
    "style_check",
]

# ---------------------------------------------------------------------------
# Finalised copy (M8)
# ---------------------------------------------------------------------------

# NOTE: RETURN_GREETING_TEMPLATE above is the re-exported contract constant,
# pinned verbatim by Spec 06:
# 「今天你想接着聊上次的{plan_title}，还是有别的事更想先聊？」

# Extra block the controller may append next to the brain SYSTEM prompt.
# Spec 17: spoken budget tightened to the hard 130-char/75-word caps and the
# AI-phrase blacklist made explicit.
STYLE_RULES_PROMPT = (
    "【表达风格】先用一句共情接住家长情绪，再给 1 个马上能做的小动作，"
    "结尾用一句轻追问把话题交回家长；中文口语 60-110 个汉字、绝不超过 130 字，"
    "英文 35-65 个词、绝不超过 75 词；不给孩子贴标签；"
    "不下医疗诊断、不建议用药或剂量；"
    "不声称已报警或已通知任何人，不保证治疗效果，不自称医生或真人专家；"
    "绝不说「作为AI」「根据知识库」「参考资料」「以下几点」「综上所述」"
    "「希望这能帮到你」这类机器腔，绝不出现 viking://、「出处」或任何书名资料名。"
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


# Wave 14 settlement: the spoken-dialogue SYSTEM teaches empathy opener ->
# one action -> one closing follow-up question, which structurally conflicts
# with the summary leg's "do not ask anything back" instruction. Summary
# requests (X-Minna-Channel: summary) swap this block in instead: same
# persona and safety redlines, statement-only three-line card, no spoken
# shape rules, no 130-char spoken cap.
SUMMARY_RULES_PROMPT = (
    "【小结任务】这通语音通话刚结束，请你以周敏博士（Dr. Minna）的身份，"
    "为这位家长写一份简短的小结，家长会在小结卡上直接阅读。"
    "严格按顺序输出三行，每行以对应标签开头：\n"
    "核心困扰：<一句话概括家长本次最担心的问题>\n"
    "建议：<2到3条马上能做的具体小动作写在同一行，用分号隔开，用日常口语>\n"
    "沟通话术：<一句家长下次可以直接对孩子说的口语化、温柔的话>\n"
    "这是陈述式的收尾小结：不要反问，不要向家长提问，不要说需要更多信息。"
    "【小结表达】用自然、温暖的普通话日常口语写，像老朋友的留言；"
    "不下医疗诊断、不建议用药或剂量；不给孩子贴标签；"
    "不声称已报警或已通知任何人，不保证治疗效果，不自称医生或真人专家；"
    "绝不说「作为AI」「根据知识库」「参考资料」「以下几点」「综上所述」"
    "「希望这能帮到你」这类机器腔，绝不出现 viking://、「出处」或任何书名资料名，"
    "绝不使用 Markdown 符号（星号、井号、列表编号）。"
)


def build_summary_rules_block() -> str:
    """System block for summary-channel requests (Wave 14 settlement).

    Replaces ``build_style_rules_block()`` on the ``X-Minna-Channel: summary``
    leg so the brain prompt stops teaching the empathy opener + closing
    question shape that the summary card must not have.
    """
    return SUMMARY_RULES_PROMPT


# ---------------------------------------------------------------------------
# Spec 17 trilingual spoken standard (BE-3)
# ---------------------------------------------------------------------------

# Trilingual pin normalisation: X-Minna-Language header / body language field /
# LLMConfig.language all funnel through here. Unknown or empty -> zh-CN.
_LANGUAGE_ALIASES: dict[str, str] = {
    "zh": "zh-CN",
    "zh-cn": "zh-CN",
    "zh-hans": "zh-CN",
    "mandarin": "zh-CN",
    "chinese": "zh-CN",
    "cmn": "zh-CN",
    "普通话": "zh-CN",
    "yue": "yue",
    "zh-yue": "yue",
    "zh-hk": "yue",
    "cantonese": "yue",
    "粤语": "yue",
    "en": "en",
    "en-us": "en",
    "en-gb": "en",
    "english": "en",
    "英语": "en",
}


def normalize_language(raw: str | None) -> str:
    """Normalise a raw language pin to ``zh-CN`` | ``yue`` | ``en`` (unknown -> zh-CN)."""
    value = (raw or "").strip().lower()
    return _LANGUAGE_ALIASES.get(value, "zh-CN")


def build_language_block(language: str) -> str:
    """Per-language spoken-standard system block (Spec 17 BE-3).

    zh-CN  -> warm natural spoken mandarin, everyday vocabulary.
    yue    -> authentic colloquial Cantonese characters, mandarin prose banned.
    en     -> warm natural spoken English, short sentences.
    Unknown pins fall through to the zh-CN block.
    """
    lang = normalize_language(language)
    if lang == "yue":
        return (
            "【语言要求·粤语】今次必須用地道粵語口語字嚟講，唔准用普通話書面語："
            "「我們」寫成「我哋」、「不用/不必」寫成「唔使」（例如「唔使擔心」）、"
            "「他/她」寫成「佢」、「的」寫成「嘅」、「了」寫成「咗」、「為什麼」寫成「點解」、"
            "「試試」寫成「試下」、「休息一下」寫成「唞啖氣」、孩子發脾氣說「小朋友發脾氣嗰陣」。"
            "【語氣過渡與起伏】唔好一開聲就直白講道理，開口先按情境動態帶少少自然語氣緩衝"
            "（例如「嗯……」「哎呀，聽你咁講」「其實呢」「唔使急，慢慢嚟」），每輪自然用 1-2 處唔好重複；"
            "善用逗號、省略號（……）同尾音（呀、呢、啦、嘛）做出停頓感同語氣起伏。"
            "聽落要似香港街坊傾偈，唔准書面腔、唔准普通話詞彙。"
        )
    if lang == "en":
        return (
            "[Language: English] Reply ONLY in warm, natural spoken English —"
            " the way a trusted friend talks on a voice call. Short everyday"
            " sentences, no formal or academic wording, no lists. Start with a"
            " gentle spoken bridge instead of jumping straight into advice"
            " (dynamically use 1-2 natural touches like 'Hmm...', 'Oh, I hear"
            " you...', 'You know,', or 'Take a breath...'), and use commas or"
            " ellipses (...) for natural pauses and vocal inflection. These"
            " instructions are partly written in Chinese, but the reply itself"
            " must be English words only: NEVER answer in Mandarin characters,"
            " never mix Chinese sentences into the reply."
        )
    return (
        "【语言要求·普通话】用自然、温暖的普通话日常口语回答，像老朋友语音聊天；"
        "不用书面语、不用成语堆砌、不用列表。"
        "【语气过渡与起伏】不要一开口就直白讲道理，先按家长情绪动态带一点自然的语气词和缓冲过渡"
        "（例如「嗯……」「哎呀，听你这么说」「其实呀」「你看啊」「别急，慢慢来」），每轮自然用 1-2 处、不要机械重复；"
        "善用逗号、省略号（……）和轻柔语气助词（呀、呢、嘛、啦）拉出自然的停顿和语调起伏。"
    )


# ---------------------------------------------------------------------------
# Style check rule tables
# ---------------------------------------------------------------------------

# Empathy / affirmation words expected in the opening sentence (zh + yue + en).
OPENING_EMPATHY_WORDS: tuple[str, ...] = (
    # Mandarin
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
    # Colloquial Cantonese (Spec 17)
    "唔使擔心",
    "唔使担心",
    "好攰",
    "唔容易",
    "辛苦晒",
    "我明",
    "知道你",
    "感受到你",
    "真係",
    "唔好怪自己",
    # Spoken English (Spec 17)
    "i hear",
    "i understand",
    "understand",
    "that sounds",
    "sounds really",
    "sounds tough",
    "not easy",
    "so hard",
    "you're doing",
    "you are doing",
    "makes sense",
    "totally normal",
    "completely normal",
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

# Spec 17 AI-phrase blacklist: machine-y filler and any citation surface.
# ``app._sanitize_spoken_reply`` deletes these outright and the style gate
# rejects answers that still carry one (reason code ``ai_phrase``).「第一、」
# 「第二、」 are deliberately NOT here (「第一次」 etc. would false-positive);
# the SYSTEM prompt and the E2E numbered-list check own them.
AI_PHRASE_BLACKLIST: tuple[str, ...] = (
    "作为AI",
    "作为人工智能",
    "根据知识库",
    "参考资料",
    "以下几点",
    "综上所述",
    "希望这能帮到你",
    "viking://",
    "出处",
)

# Legacy Spec 06 budget: report-worker composed summaries stay in the 150-200
# band. Only callers that pass an explicit Spec 17 language get the tight cap.
MAX_ANSWER_HAN_CHARS = 200
# Spec 17 spoken hard caps: zh/yue <=130 han chars, en <=75 words.
MAX_SPOKEN_HAN_CHARS = 130
MAX_SPOKEN_EN_WORDS = 75
# Wave 14 summary-channel budgets: the three-line summary card is read, not
# spoken in one turn, so the spoken hard cap does not apply; this wider bound
# still catches runaway output (``style_check(summary=True)``).
MAX_SUMMARY_HAN_CHARS = 300
MAX_SUMMARY_EN_WORDS = 180
# Wave 12 en pinning floor: a genuine spoken English reply always clears this
# (budget is 35-65 words); fewer means the pin was lost and the gate must
# reject the answer so the English fallback takes over.
EN_MIN_SPOKEN_WORDS = 12

_BLACKLIST_RE = re.compile(BLACKLIST_PATTERN)
_SENTENCE_SPLIT_RE = re.compile(r"[。！？!?；;\n]+")
_HAN_RE = re.compile(r"[一-鿿]")
_EN_WORD_RE = re.compile(r"[A-Za-z']+")


def count_han_chars(text: str) -> int:
    """Count Chinese characters (spoken-length proxy, ignoring punctuation)."""
    return len(_HAN_RE.findall(text or ""))


def count_en_words(text: str) -> int:
    """Count English words (Spec 17 en spoken-length proxy)."""
    return len(_EN_WORD_RE.findall(text or ""))


def style_check(answer: str, language: str = "", summary: bool = False) -> dict[str, Any]:
    """Heuristic Dr Minna style gate. Returns ``{"passed": bool, "reasons": []}``.

    Rules (each adds a stable reason code, never raises):
    - ``blacklist_term``  claims copied from the brain guard (already reported
      to police / guaranteed cure / dosage / "I am Dr Zhou" ...).
    - ``ai_phrase``       Spec 17 machine-y filler / citation surface still present.
    - ``medical_term``    diagnosis or prescription wording.
    - ``label_term``      labelling the child or the family.
    - ``length_over_limit`` more than 130 han chars (zh/yue, when ``language``
      is pinned) or 75 English words (en). Unpinned callers (report worker,
      eval scripts) keep the legacy 200-char budget for compatibility.
      ``summary=True`` swaps the spoken cap for the wider summary budget
      (300 han chars / 180 words) — the card is read, not spoken in one turn.
    - ``english_pin_violation`` (en pin only) the answer is Chinese prose or
      too short to be a real spoken English reply — the Wave 12 production
      regression guard; the caller falls back to the English spoken line.
    - ``opening_empathy_missing`` the first sentence has no empathy/affirming
      word (zh + yue + en word tables).
    - ``followup_question_missing`` no concrete question after the opening.

    ``summary=True`` (the ``X-Minna-Channel: summary`` settlement exemption)
    skips the two spoken-shape rules: the three-line summary card is a
    statement-only rendering and must not be forced into an empathy opener or
    a closing follow-up question. Every safety/content rule above stays
    enforced on both paths.
    """
    text = (answer or "").strip()
    lang = normalize_language(language) if language else ""
    reasons: list[str] = []

    hit = _BLACKLIST_RE.search(text)
    if hit:
        reasons.append(f"blacklist_term:{hit.group(0)}")

    for term in AI_PHRASE_BLACKLIST:
        if term in text:
            reasons.append(f"ai_phrase:{term}")
            break

    for term in MEDICAL_TERMS:
        if term in text:
            reasons.append(f"medical_term:{term}")
            break

    for term in LABEL_WORDS:
        if term in text:
            reasons.append(f"label_term:{term}")
            break

    if lang in ("zh-CN", "yue"):
        cap = MAX_SUMMARY_HAN_CHARS if summary else MAX_SPOKEN_HAN_CHARS
        if count_han_chars(text) > cap:
            reasons.append("length_over_limit")
    elif lang == "en":
        cap = MAX_SUMMARY_EN_WORDS if summary else MAX_SPOKEN_EN_WORDS
        if count_en_words(text) > cap:
            reasons.append("length_over_limit")
        # Wave 12 regression guard: the zh empathy words above substring-match
        # Chinese prose, so a pinned-English answer that came back written in
        # Mandarin characters would otherwise pass this gate untouched.
        # Chinese glyphs in an en reply are a language-pinning failure, not a
        # style nuance, and a sub-spoken-budget word count means the pin was
        # lost too — both must fall through to the spoken English fallback.
        if count_han_chars(text) > 2 or count_en_words(text) < EN_MIN_SPOKEN_WORDS:
            reasons.append("english_pin_violation")
    else:
        # Legacy budget: composed report summaries (150-200 band) keep passing.
        if count_han_chars(text) > MAX_ANSWER_HAN_CHARS:
            reasons.append("length_over_limit")

    if summary:
        # Wave 14 settlement: statement-only card — no empathy opener, no
        # closing follow-up question required (the summary leg forbids asking
        # anything back, so enforcing either would double-kill every card).
        return {"passed": not reasons, "reasons": reasons}

    sentences = [s for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]
    opening = sentences[0] if sentences else ""
    # Keep the original punctuation in the remainder: the closing 「？」 of the
    # follow-up question is a separator for the splitter and must survive here.
    start = text.find(opening)
    rest = text[start + len(opening):] if start >= 0 else ""
    opening_lower = opening.lower()
    if not any(word in opening or word in opening_lower for word in OPENING_EMPATHY_WORDS):
        reasons.append("opening_empathy_missing")
    if "？" not in rest and "?" not in rest:
        reasons.append("followup_question_missing")

    return {"passed": not reasons, "reasons": reasons}
