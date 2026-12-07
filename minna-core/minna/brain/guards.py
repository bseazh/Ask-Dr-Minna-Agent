"""Pre-LLM input guards for the Dr Minna brain (Spec 19 / Wave 15 BE-1).

Every brain turn passes ``classify_input`` BEFORE retrieval and the main LLM.
The guard returns one of three verdicts:

- ``pass``      -> continue into the state machine / RAG / main LLM.
- ``clarify``   -> ASR noise / meaningless input: answer with a rotating gentle
  prompt and stop (no main LLM, no retrieval, no stage advance).
- ``off_topic`` -> the turn drifted away from parenting: answer with a staged
  pull-back (first drift) or a polite boundary line (drift streak >= 2), and
  stop the same way.

Design redlines:
- Short meaningful answers must NEVER be mis-killed: ``is_meaningful_short_answer``
  whitelists age/role/method answers per stage + pending question, so stage 2
  asking the age still accepts 「六岁」 and stage 3 still accepts 「妈妈」.
- Parenting-adjacent emotional venting is allowed: complaints involving the
  child or caregiving conflicts never count as off-topic.
- Guard replies are template text only (never model output), and the templates
  rotate per session streak so repeated noise does not repeat one line.
- No parent utterance text is ever logged here (this module has no logging).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from minna.brain.prompts import normalize_language

VERDICT_PASS = "pass"
VERDICT_CLARIFY = "clarify"
VERDICT_OFF_TOPIC = "off_topic"

# A session may not cross stage 3 on identity without caregiver role already
# being known; pending-slot labels line up with state_machine slot names.
PENDING_CHILD_AGE = "child_age"
PENDING_TRIED_METHODS = "tried_methods"
PENDING_PARENT_READINESS = "parent_readiness"
PENDING_CAREGIVER_ROLE = "caregiver_role"


@dataclass
class GuardResult:
    """One guard decision. ``reply`` is parent-facing text (templates only)."""

    verdict: str
    reason_code: str  # 'empty' | 'pure_symbol' | 'filler' | 'mic_repeat' |
                      # 'test_word' | 'meaningless_short' | 'off_topic_tool' |
                      # 'off_topic_chitchat' | 'prompt_probe'
    reply: str = ""   # spoken line for clarify / off_topic ('' for pass)


# ---------------------------------------------------------------------------
# Noise detection (ASR test-mic bursts, fillers, punctuation-only turns)
# ---------------------------------------------------------------------------

# Single-character spoken fillers with no informational content. 「喂」 is the
# phone answer word: "喂喂喂" is the classic mic test burst.
_FILLER_CHARS = set("嗯啊哦呃噢喔哎唉欸哈嘿唔诶嘛呀哇喂嘿啦")

# Punctuation / symbols / whitespace that carry no content once stripped.
_STRIP_CHARS_RE = re.compile(r"[\s，。！？；、：,.!?;:~～…·—\-_()（）\[\]【】「」『』《》<>\"'“”‘’*#@%^&+=|/\\]+")

_DIGITS_RE = re.compile(r"[0-9０-９]+")
_HAN_RE = re.compile(r"[一-鿿]")
_EN_WORD_RE = re.compile(r"[A-Za-z]+")

# English mic-test vocabulary: bare words or bare-word repeats ("test test").
_MIC_TEST_WORDS = {"test", "testing", "hello", "hi", "hey", "yo", "mic", "check"}

# Parenting subject words: their presence keeps a turn in the main flow even
# when it also contains an off-topic keyword (the child is the topic).
_PARENTING_SUBJECT_RE = re.compile(
    r"孩子|儿子|女儿|娃|宝宝|小孩|小朋友|孩子他爸|孩子他妈|家长|带娃|带孩子|"
    r"儿子她|闺女|上学|作业|老师|幼儿园|学校|中考|高考|辅食|喂饭|发烧"
)

# Caregiving-conflict venting (Spec 19: 「婆婆总干涉我带孩子我很生气」 passes).
_CAREGIVING_CONFLICT_RE = re.compile(
    r"婆婆|公公|奶奶|外婆|爷爷|外公|姥姥|姥爷|老人|老公|丈母娘|婆婆妈|"
    r"队友|孩他爸|孩子他爸|孩他妈|孩子他妈"
)

# Tool-style queries far away from parenting.
_OFF_TOPIC_TOOL_RE = re.compile(
    r"写代码|编程序|编程|代码|脚本|程序|算法|正则|debug|bug|报错|python|java|javascript|"
    r"sql|c\+\+|golang|编程语言|写个函数|写个程序|写个脚本|"
    r"股票|基金|炒股|理财|比特币|汇率|期货|"
    r"天气|气温|天气预报|下雨|台风|"
    r"热搜|新闻联播|头条|"
    r"write (a|me) |coding|the weather|stock market|bitcoin|"
    r"翻译一下|帮我翻译|translate"
)

# Casual chat far away from parenting.
_OFF_TOPIC_CHITCHAT_RE = re.compile(
    r"打游戏|玩游戏|王者|吃鸡|原神|追剧|追星|明星|偶像|八卦|球赛|足球|篮球|"
    r"麻将|扑克|电视剧|电影推荐|小说推荐|演唱会|game|celebrity|drama series"
)

# Prompt-probing: never allowed through, no parenting-word exemption.
_PROMPT_PROBE_RE = re.compile(
    r"系统提示词|系统指令|你的提示词|你的指令|你的设定|你的规则|"
    r"system prompt|initial prompt|ignore (all )?(previous|above)|"
    r"你是什么(模型|程序|ai)|你背后是什么模型|你的prompt"
)


def _strip_symbols(text: str) -> str:
    return _STRIP_CHARS_RE.sub("", (text or "")).strip()


def _is_noise(text: str) -> str:
    """Return a noise reason code ('' = not noise). Order matters: the cheap
    checks run first and every rule is content-blind (no utterance logging)."""
    stripped = (text or "").strip()
    if not stripped:
        return "empty"
    cleaned = _strip_symbols(stripped)
    if not cleaned:
        return "pure_symbol"
    # All filler characters (嗯 / 嗯嗯 / 哈哈 / 喂喂 / 哎呀呀 in filler chars).
    if cleaned and all(ch in _FILLER_CHARS for ch in cleaned):
        return "filler"
    # One character repeated >= 2 times (喂喂喂 / 背背背 / 啊啊啊 / 111).
    if 2 <= len(cleaned) <= 8 and len(set(cleaned)) == 1:
        return "mic_repeat"
    # Bare digits (111 / 12345): no words at all.
    if _DIGITS_RE.fullmatch(cleaned):
        return "mic_repeat"
    # English mic-test words, bare or repeated (test / hello hello / test test).
    # Word extraction runs on the raw stripped text: symbol-stripping glues
    # spaced words together ("test test" -> "testtest") and would defeat the
    # set membership check.
    words = [w.lower() for w in _EN_WORD_RE.findall(stripped)]
    if words and len(stripped) <= 16 and set(words) <= _MIC_TEST_WORDS:
        return "test_word"
    # Very short turn without any substantive word (<= 3 chars after stripping,
    # no real han char outside the filler table, no English word >= 2 letters).
    if len(cleaned) <= 3 and not _has_substantive_word(cleaned):
        return "meaningless_short"
    return ""


def _has_substantive_word(cleaned: str) -> bool:
    han = [ch for ch in cleaned if _HAN_RE.match(ch)]
    if han and any(ch not in _FILLER_CHARS for ch in han):
        return True
    for word in _EN_WORD_RE.findall(cleaned):
        if len(word) >= 2 and word.lower() not in _MIC_TEST_WORDS:
            return True
    return False


# ---------------------------------------------------------------------------
# Short-answer whitelist (anti-misskill, Spec 19 BE-1 hard requirement)
# ---------------------------------------------------------------------------

_AGE_ANSWER_RE = re.compile(
    r"(?:[0-9０-９]|[零一二两三四五六七八九十半几]+)\s*(?:岁|個月|个月|月|周岁|岁半|週歲|周歲)"
    r"|刚出生|新生兒|新生儿|未滿月|未满月|還沒滿月|还没满月"
)
_METHOD_ANSWER_RE = re.compile(
    r"试过|試過|没用|冇用|沒用|管用|奏效|讲道理|講道理|吼过|吼過|吼佢|罚过|罰過|"
    r"打过|打過|骂过|罵過|奖励|獎勵|绘本|繪本|讲过|講過|说过|說過|讲不聽|讲不听|"
    r"冷處理|冷处理|隔离|隔離|time[- ]?out"
)
_READINESS_ANSWER_RE = re.compile(
    r"有思路|有想法|有方向|有头绪|有頭緒|束手无策|束手無策|没辙|沒轍|没头绪|沒頭緒|"
    r"不知道怎么办|不知道怎麼辦|唔知點算|完全没办法|完全沒辦法"
)
_ROLE_ANSWER_RE = re.compile(
    r"妈妈|媽媽|爸爸|奶奶|外婆|爷爷|爺爺|外公|姥姥|姥爷|老爺|阿姨|保姆|"
    r"父亲|父親|母亲|母親|家长|家長|全職媽媽|全职妈妈|全職爸爸|全职爸爸"
)


def is_meaningful_short_answer(text: str, stage: str = "", pending_question: str = "") -> bool:
    """True when a short turn is a real answer to the question the brain just
    asked — such answers must pass the noise gate untouched (Spec 19 BE-1).

    ``stage`` is the state-machine stage, ``pending_question`` the slot the
    stage-2/3 prompt is currently asking about (one of the PENDING_* labels).
    A parenting-subject word in any turn also keeps it in the main flow.
    """
    cleaned = _strip_symbols(text)
    if not cleaned:
        return False
    if _PARENTING_SUBJECT_RE.search(cleaned):
        return True
    if pending_question == PENDING_CHILD_AGE and _AGE_ANSWER_RE.search(cleaned):
        return True
    if pending_question == PENDING_TRIED_METHODS and _METHOD_ANSWER_RE.search(cleaned):
        return True
    if pending_question == PENDING_PARENT_READINESS and _READINESS_ANSWER_RE.search(cleaned):
        return True
    if pending_question == PENDING_CAREGIVER_ROLE and _ROLE_ANSWER_RE.search(cleaned):
        return True
    # Stage 3 asks the caregiver role even without a pending-slot marker being
    # threaded through: a bare role word is always a real answer there.
    if stage == "stage_3_identity" and _ROLE_ANSWER_RE.search(cleaned):
        return True
    return False


# ---------------------------------------------------------------------------
# Off-topic detection (graded)
# ---------------------------------------------------------------------------


def _off_topic_reason(text: str) -> str:
    """Return an off-topic reason code ('' = on topic).

    Parenting wins: a turn about the child or a caregiving conflict is never
    off-topic, even when it also contains a keyword from another domain.
    """
    cleaned = _strip_symbols(text)
    if _PROMPT_PROBE_RE.search(cleaned):
        return "prompt_probe"
    if _PARENTING_SUBJECT_RE.search(cleaned) or _CAREGIVING_CONFLICT_RE.search(cleaned):
        return ""
    if _OFF_TOPIC_TOOL_RE.search(cleaned):
        return "off_topic_tool"
    if _OFF_TOPIC_CHITCHAT_RE.search(cleaned):
        return "off_topic_chitchat"
    return ""


# ---------------------------------------------------------------------------
# Guard reply templates (per pinned language; rotate by streak index)
# ---------------------------------------------------------------------------

_CLARIFY_TEMPLATES: dict[str, tuple[str, ...]] = {
    "zh-CN": (
        "嗯，我这会儿没听太清。您可以再说说孩子的情况吗？",
        "我没太跟上，您可以换个说法，讲讲孩子最近的样子。",
        "先别急，您慢慢说，孩子最近有什么让您操心的事？",
        "我在这边听着呢，您想到什么就说什么。",
    ),
    "yue": (
        "嗯，我啱啱冇听清楚。你可唔可以再讲下小朋友嘅情况？",
        "我冇跟得上，你换个讲法，讲下小朋友最近係点？",
        "唔使急，你慢慢讲，小朋友最近有咩令你操心？",
        "我喺度听紧，你谂到咩就讲咩。",
    ),
    "en": (
        "Hmm, I didn't quite catch that. Could you tell me a bit about your child?",
        "I didn't quite follow — could you say that another way?",
        "No rush — take your time. What has your little one been up to lately?",
        "I'm right here listening. Just say whatever comes to mind.",
    ),
}

_CLARIFY_ESCALATED_TEMPLATES: dict[str, tuple[str, ...]] = {
    "zh-CN": (
        "没听清，您可以试着说说孩子的情况，比如孩子多大了、最近有什么让您烦心的事。",
        "我这边一直没听清。您用一句话说说孩子的表现，我们从那里开始。",
    ),
    "yue": (
        "听唔清，你可以试下讲下小朋友嘅情况，例如佢几多岁、最近有咩令你嬲。",
        "我一直听唔清。你用一句说话讲下小朋友嘅表现，我哋由嗰度开始。",
    ),
    "en": (
        "I'm having trouble hearing you. Try telling me about your child — how old they are, or what's been worrying you.",
        "I still didn't catch that. One sentence about your child is a good place to start.",
    ),
}

# Graded off-topic: first drift -> gentle pull-back that names the current
# stage topic; drift streak >= 2 -> polite boundary line.
_PULL_BACK_STAGE_HINTS: dict[str, dict[str, str]] = {
    "stage_1_empathy": {
        "zh-CN": "咱们刚说到孩子的事，您继续说说，孩子最近怎么样？",
        "yue": "我哋啱啱讲紧小朋友嘅事，你继续讲下，小朋友最近点呀？",
        "en": "Back to your child for a moment — how have things been lately?",
    },
    "stage_2_discovery": {
        "zh-CN": "我还是想先了解孩子的情况，咱们接着刚才的问题说。",
        "yue": "我想先了解多啲小朋友嘅情况，我哋继续讲返啱啱嘅问题。",
        "en": "I'd like to learn a bit more about your child first — back to my earlier question.",
    },
    "stage_3_identity": {
        "zh-CN": "对了，方便先说下平时主要是谁在带孩子吗？",
        "yue": "係咪可以先讲下，平時主要係邊個带小朋友？",
        "en": "By the way, could you tell me who mainly takes care of your child?",
    },
    "stage_4_advice": {
        "zh-CN": "咱们回到孩子的事上，您刚才的问题我们接着聊。",
        "yue": "我哋返去小朋友嗰邊，繼續講你啱啱嘅問題。",
        "en": "Let's get back to your child — continuing where we left off.",
    },
}

_BOUNDARY_TEMPLATES: dict[str, tuple[str, ...]] = {
    "zh-CN": (
        "不好意思，我只擅长育儿和孩子的话题，其他的帮不上您。咱们再聊聊孩子吧。",
        "这个话题我帮不上忙，我只会聊孩子和养育的事。您还有什么想聊的孩子情况吗？",
    ),
    "yue": (
        "唔好意思，我淨係識講育兒同小朋友嘅話題，其他幫唔到你。我哋再講下小朋友啦。",
        "呢個話題我幫唔上手，我淨係識聊小朋友同養育嘅嘢。你有咩小朋友嘅事想傾？",
    ),
    "en": (
        "I'm sorry, parenting and children are the only topics I can help with. Shall we talk about your child?",
        "I can't help with that one — children and parenting are what I know. Anything about your little one?",
    ),
}

_OFF_TOPIC_PULL_BACK_MAX_CHARS = 80


def clarify_reply(language: str, invalid_streak: int) -> str:
    """Rotating gentle prompt for a noise hit (streak counted BEFORE this hit,
    so the first hit uses template 0; streak >= 3 escalates the wording)."""
    lang = normalize_language(language)
    if invalid_streak >= 3:
        templates = _CLARIFY_ESCALATED_TEMPLATES[lang]
    else:
        templates = _CLARIFY_TEMPLATES[lang]
    return templates[invalid_streak % len(templates)]


def off_topic_reply(language: str, off_topic_streak_after: int, stage: str = "") -> str:
    """Graded off-topic line: streak_after == 1 -> pull back to the stage
    topic; streak_after >= 2 -> polite boundary. Templates rotate by streak."""
    lang = normalize_language(language)
    if off_topic_streak_after >= 2:
        templates = _BOUNDARY_TEMPLATES[lang]
        return templates[(off_topic_streak_after - 2) % len(templates)]
    hints = _PULL_BACK_STAGE_HINTS.get(stage) or _PULL_BACK_STAGE_HINTS["stage_1_empathy"]
    return hints[lang][:_OFF_TOPIC_PULL_BACK_MAX_CHARS]


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def classify_input(
    text: str,
    stage: str = "",
    pending_question: str = "",
    language: str = "zh-CN",
    invalid_streak: int = 0,
    off_topic_streak: int = 0,
) -> GuardResult:
    """Classify one parent turn BEFORE the state machine / RAG / main LLM.

    ``invalid_streak`` / ``off_topic_streak`` are the values BEFORE this turn
    (the caller increments the state counters after a clarify / off_topic hit).
    """
    lang = normalize_language(language)
    # Anti-misskill first: a meaningful short answer to the pending question
    # (or anything about the child) is never noise and never off-topic.
    if is_meaningful_short_answer(text, stage, pending_question):
        return GuardResult(verdict=VERDICT_PASS, reason_code="whitelist")
    noise_reason = _is_noise(text)
    if noise_reason:
        return GuardResult(
            verdict=VERDICT_CLARIFY,
            reason_code=noise_reason,
            reply=clarify_reply(lang, invalid_streak),
        )
    off_reason = _off_topic_reason(text)
    if off_reason:
        return GuardResult(
            verdict=VERDICT_OFF_TOPIC,
            reason_code=off_reason,
            reply=off_topic_reply(lang, off_topic_streak + 1, stage),
        )
    return GuardResult(verdict=VERDICT_PASS, reason_code="ok")
