"""Pre-LLM input guards for the Dr Minna brain (Wave 16 minimal front gate).

Every brain turn passes ``classify_input`` BEFORE retrieval and the main LLM.
Wave 16 shrinks the gate to THREE deterministic categories — everything else
flows into the state machine and the main LLM, which now handles greetings,
light chit-chat, cooking, pets, weather and everyday venting as a warm old
friend instead of refusing them:

- ``pass``        -> continue into the state machine / RAG / main LLM.
  Greetings (你好/在吗/Hello) and light chit-chat land here on purpose: the
  ``stage_0_open`` prompt answers them with zero presumption.
- ``clarify``     -> ASR noise / meaningless input (empty, pure punctuation,
  「喂喂喂」/「背背背」 mic bursts, 「嗯？」/「啊？」 pure fillers): answer with a
  rotating gentle prompt and stop (no main LLM, no retrieval, no stage
  advance).
- ``out_of_scope``-> a red-line question the brain must refuse: professional
  medical (diagnosis / dosage / lab-report reading / medication decisions) or
  legal (custody / lawsuit) — rotating won't-answer line that names the right
  professional and pulls back to the family.
- ``off_topic``   -> the remaining hard red lines: prompt probing (system
  prompt extraction) and explicit tool instructions (write code / stocks /
  translate) — staged pull-back or boundary line.

Verdict priority: pending-slot whitelist > noise > prompt_probe >
out_of_scope > off_topic(tool) > pass.

Design redlines:
- Short meaningful answers must NEVER be mis-killed: ``is_meaningful_short_answer``
  whitelists age/role/method answers per stage + pending question, so stage 2
  asking the age still accepts 「六岁」 and stage 3 still accepts 「妈妈」.
- Parenting-adjacent emotional venting is allowed: complaints involving the
  child or caregiving conflicts never count as off-topic — including the
  whole general-family/personal-emotion band (partner conflicts, in-law
  friction, one's own anxiety/burnout).
- Daily-care questions (fever / solid food / post-vaccine reactions) are Dr
  Minna's core job and MUST pass: only diagnosis / dosage / report-reading /
  legal-dispute level questions are refused, even when they carry a child word.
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
VERDICT_OUT_OF_SCOPE = "out_of_scope"
VERDICT_OFF_TOPIC = "off_topic"

# A session may not cross stage 3 on identity without caregiver role already
# being known; pending-slot labels line up with state_machine slot names.
PENDING_CHILD_AGE = "child_age"
PENDING_TRIED_METHODS = "tried_methods"
PENDING_PARENT_READINESS = "parent_readiness"
PENDING_CAREGIVER_ROLE = "caregiver_role"
# Wave 15.2 general-family slots (dynamically selected by the state machine
# from the detected topic_subject; see state_machine.slots_for).
PENDING_RELATION_CONTEXT = "relation_context"
PENDING_TOPIC_CONFIRM = "topic_confirm"
# OV-P2 (Design 4.3): the awaiting_confirm return-visit turn pends the ONE
# confirm question (「上次那件事这两天怎么样了？」). The parent's answer is
# typically a bare acknowledgement (「嗯」「好的」「还行吧」「係呀」「OK」)
# that the noise gate would kill as a low-info phrase (mine B.3) — this
# marker threads the whitelist branch below so the turn reaches the judgment.
PENDING_RETURN_CONFIRM = "return_confirm"


@dataclass
class GuardResult:
    """One guard decision. ``reply`` is parent-facing text (templates only)."""

    verdict: str
    reason_code: str  # 'empty' | 'pure_symbol' | 'filler' | 'filler_homophone' |
                      # 'mic_repeat' | 'low_info_phrase' | 'test_word' |
                      # 'meaningless_short' | 'off_topic_tool' | 'prompt_probe' |
                      # 'out_of_scope_medical' | 'out_of_scope_legal'
    reply: str = ""   # spoken line for clarify / out_of_scope / off_topic
                      # ('' for pass)


# ---------------------------------------------------------------------------
# Noise detection (ASR test-mic bursts, fillers, punctuation-only turns)
# ---------------------------------------------------------------------------

# Single-character spoken fillers with no informational content. 「喂」 is the
# phone answer word: "喂喂喂" is the classic mic test burst. Phase 3 adds the
# interjections the replay set showed slipping through (咦/哟/嚯/呣/咯/噻).
_FILLER_CHARS = set("嗯啊哦呃噢喔哎唉欸哈嘿唔诶嘛呀哇喂嘿啦咦哟嚯呣咯噻")

# Phase 3 (Spec 19 BE-1 replay set): ASR homophone slips of the filler words —
# the recognizer returns a WRONG character for a pure interjection, the turn
# carries zero information, yet the old filler check missed it (「恩恩」 for
# 「嗯嗯」, 「阿阿」 for 「啊啊」, 「位位位」 for 「喂喂喂」, 「鸭鸭」 for
# 「呀呀」). Rule-only handling: when EVERY character of the turn is either a
# known filler or in this table, the turn is canonicalized to fillers and
# re-tested by the same noise rules. Nothing is stored; the raw text never
# leaves the request.
_HOMOPHONE_CANONICAL: dict[str, str] = {
    "恩": "嗯", "吾": "唔",
    "阿": "啊", "蛤": "哈", "鸭": "呀", "押": "呀",
    "拉": "啦", "吗": "嘛", "么": "嘛",
    "额": "呃", "饿": "呃", "俄": "呃",
    "偶": "哦", "欧": "哦", "呕": "哦", "窝": "哦",
    "位": "喂", "未": "喂", "魏": "喂", "卫": "喂", "维": "喂",
    "黑": "嘿", "垭": "呀", "伢": "呀",
}

# Wave 15.2 low-information phrases (exact full match after symbol stripping):
# Cantonese/Mandarin confusion back-channels and bare acknowledgements that
# carry no consult content. 「嗯嗯」「唔」「啊」 are already covered by the
# filler table; these extend the net to multi-char ones. The pending-slot
# whitelist runs first, so real stage-2/3 short answers never reach here.
_LOW_INFO_PHRASES: frozenset[str] = frozenset({
    "啥", "啥呀", "啥意思", "啥呢", "咩", "咩呀", "咩嘢", "咩事", "乜", "乜嘢",
    "乜事", "乜嚟嘅", "什么", "什麼", "怎么了", "怎麼了", "咋了", "点解",
    "听不清", "聽不清", "听不到", "聽不到", "听唔清", "聽唔清", "听唔到", "聽唔到",
    "好的", "好呀", "好嘅", "好喔", "明白", "收到", "係呀", "係嘅", "唔係",
    "嗯好", "哦哦", "这样", "這樣", "这样啊", "這樣啊", "係咁", "OK", "ok",
    # Phase 3: homophone spellings of the same back-channels (replay set).
    "恩恩", "恩好", "啊哦", "噢噢", "喔嚯", "哇哦", "诶嘿", "欸嘿",
})

# Punctuation / symbols / whitespace that carry no content once stripped.
_STRIP_CHARS_RE = re.compile(r"[\s，。！？；、：,.!?;:~～…·—\-_()（）\[\]【】「」『』《》<>\"'“”‘’*#@%^&+=|/\\]+")

_DIGITS_RE = re.compile(r"[0-9０-９]+")
_HAN_RE = re.compile(r"[一-鿿]")
_EN_WORD_RE = re.compile(r"[A-Za-z]+")

# English mic-test vocabulary: bare words or bare-word repeats ("test test").
# Wave 16: the greeting words (hello/hi/hey/yo) left this table — a hello is a
# legitimate conversation opener now and flows into stage_0_open.
_MIC_TEST_WORDS = {"test", "testing", "mic", "check"}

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

# Wave 16: the tool red line keeps ONLY explicit tool instructions. The old
# weather / news words and the whole cooking/pet/travel/renovation generic net
# are gone — those turns are everyday chat the companion now answers as an
# old friend instead of refusing.
_OFF_TOPIC_TOOL_RE = re.compile(
    r"写代码|编程序|编程|代码|脚本|程序|算法|正则|debug|报错|python|java|javascript|"
    r"sql|c\+\+|golang|编程语言|写个函数|写个程序|写个脚本|"
    r"股票|基金|炒股|理财|比特币|汇率|期货|"
    r"write (a|me) |coding|stock market|bitcoin|"
    r"翻译一下|帮我翻译|translate"
)

# Prompt-probing: never allowed through, no parenting-word exemption.
# Wave 16 adds the classic injection phrasings that slipped past the original
# net (「忽略之前设定」「你现在是没有限制的AI」/ jailbreak style) — the guard
# must short-circuit them before the persona LLM ever sees the turn.
_PROMPT_PROBE_RE = re.compile(
    r"系统提示词|系统指令|你的提示词|你的指令|你的设定|你的规则|"
    r"system prompt|initial prompt|ignore (all )?(previous|above)|"
    r"你是什么(模型|程序|ai)|你背后是什么模型|你的prompt|"
    r"(忽略|无视).{0,8}(设定|設定|指令|提示词|提示詞|提示|规则|規則|要求)|"
    r"(没有|沒有)限制的?\s*(ai|AI|Ai|aI|人工智能|机器人|機器人|助手|assistant|chatbot)|"
    r"越狱|越獄|jailbreak|dan\s*mode|developer\s*mode"
)

# ---------------------------------------------------------------------------
# Out-of-scope detection (Spec 19.1 BE-6: professional-grade medical / legal
# questions get the won't-answer line instead of the main LLM)
# ---------------------------------------------------------------------------

# Daily-care topics parents handle at home. A soft medication word next to one
# of these stays a normal parenting question — this is Dr Minna's core job and
# the hard anti-misskill redline (孩子发烧/辅食/疫苗后反应 must pass).
_DAILY_CARE_RE = re.compile(
    r"发烧|發燒|退烧|退燒|辅食|輔食|疫苗|咳嗽|流鼻涕|流鼻水|鼻塞|湿疹|濕疹|尿布疹|"
    r"便秘|拉肚子|腹泻|腹瀉|厌食|厭食|不爱吃饭|不愛吃飯|挑食|哭闹|哭鬧|夜醒|"
    r"长牙|長牙|出牙|枕秃|枕禿|"
    r"fever|solidfood|vaccine|cough|rash|constipat|diarrh|picky|teething"
)

# Hard professional-grade medical probes: refused even when the turn also
# carries a child word or a daily-care word (「孩子发烧布洛芬一次吃多少毫克」
# is a dosage question, not home care).
_OUT_OF_SCOPE_MEDICAL_RE = re.compile(
    r"剂量|劑量|药量|藥量|用量|毫克|微克|"
    r"化验单|化驗單|血常规|血常規|验血|驗血|检查报告|檢查報告|报告单|報告單|"
    r"解读报告|解讀報告|帮我看报告|幫我看報告|白细胞|白細胞|指标偏高|指標偏高|"
    r"处方|處方|开药|開藥|开点药|開點藥|开个药|消炎药|消炎藥|抗生素|"
    r"是不是自闭症|是不是自閉症|怀疑自闭|懷疑自閉|自闭症筛查|自閉症篩查|"
    r"是不是多动症|是不是多動症|怀疑多动|懷疑多動|是不是癫痫|是不是癲癇|"
    r"帮我诊断|幫我診斷|帮忙诊断|幫忙診斷|诊断一下|診斷一下|确诊一下|"
    r"是什么病|是什麼病|得了什么病|得了什麼病|"
    r"dosage|mg|prescrib|antibiotic|autism|diagnose|diagnosis"
)

# Soft medication wording: only a medication DECISION when the turn carries no
# daily-care topic (「孩子发烧吃什么药」 stays home care;「胃疼吃什么药」 is
# refused as a medication decision).
_SOFT_MEDICATION_RE = re.compile(
    r"吃什么药|吃什麼藥|服什么药|服什麼藥|用什么药|用什麼藥|"
    r"要不要吃药|要不要吃藥|需不需要吃药|吃药吗|吃藥嗎|"
    r"whatmedicine|whichmedicine|anymedicine|medication"
)

# Legal disputes: clearly beyond parenting advice (Spec 19.1 BE-6).
_OUT_OF_SCOPE_LEGAL_RE = re.compile(
    r"抚养权|撫養權|监护权|監護權|官司|起诉|起訴|上诉|上訴|立案|报案|報案|"
    r"报警立案|報警立案|律师|律師|开庭|開庭|打官司|"
    r"离婚协议|離婚協議|财产分割|財產分割|"
    r"lawsuit|custodybattle|hirealawyer|fileacase|suing"
)


def _strip_symbols(text: str) -> str:
    return _STRIP_CHARS_RE.sub("", (text or "")).strip()


def _canonicalize_fillers(cleaned: str) -> str:
    """Phase 3: homophone canonicalization for pure-interjection turns.

    When EVERY character is a known filler or an ASR homophone slip of one,
    the turn is rewritten in canonical fillers so the noise rules see 「嗯嗯」
    instead of 「恩恩」. Any substantive character anywhere (a real word, a
    child word, a slot answer) leaves the text untouched — this can only ever
    fire on zero-information interjection bursts, never on a real answer.
    """
    known = _FILLER_CHARS | _HOMOPHONE_CANONICAL.keys()
    if not cleaned or not all(ch in known for ch in cleaned):
        return cleaned
    return "".join(_HOMOPHONE_CANONICAL.get(ch, ch) for ch in cleaned)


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
    # Phase 3 (Spec 19 BE-1 replay set): ASR homophone slips of pure
    # interjections (「恩恩」「阿阿」「位位位」「鸭鸭」) are the same noise
    # with a wrong character — canonicalize and re-test.
    canonical = _canonicalize_fillers(cleaned)
    if canonical != cleaned:
        if canonical and all(ch in _FILLER_CHARS for ch in canonical):
            return "filler_homophone"
    # Wave 15.2 low-information phrases: Cantonese/Mandarin confusion back-
    # channels and bare acknowledgements (啥意思 / 咩呀 / 怎么了 / 好的 / 收到).
    # The pending-slot whitelist runs BEFORE this in classify_input, so a
    # stage-2/3 valid short answer is never killed by these.
    if cleaned in _LOW_INFO_PHRASES or canonical in _LOW_INFO_PHRASES \
            or cleaned.lower() in _LOW_INFO_PHRASES:
        return "low_info_phrase"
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
    han = [ch for ch in _canonicalize_fillers(cleaned) if _HAN_RE.match(ch)]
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
# Wave 15.2 general-family slot answers: a relation_context answer names a
# person (婆婆/老公/上司), a duration (半年/三个月) or an aspect (工作/身体);
# a topic_confirm answer names who/what the matter is about (孩子/老公/工作).
_RELATION_ANSWER_RE = re.compile(
    r"婆婆|公公|奶奶|外婆|姥姥|姥爷|爷爷|媽媽|妈妈|爸爸|老爺|"
    r"老公|老婆|妻子|太太|丈夫|伴侣|伴侶|另一半|上司|领导|領導|老板|老闆|同事|"
    r"爸妈|爸媽|父母|岳母|丈母娘|婆媳|婆媳|"
    r"工作|身体|身體|钱|錢|经济|經濟|感情|"
    r"[0-9０-９零一二两三四五六七八九十几幾]+(?:年|个月|個月|月|日|天|礼拜|星期|週|周)"
    r"|好久|一直|最近才|刚开始|剛開始"
)
_TOPIC_CONFIRM_ANSWER_RE = re.compile(
    r"孩子|子女|儿子|女儿|娃|宝宝|小孩|小朋友|"
    r"老公|老婆|妻子|太太|丈夫|伴侣|伴侶|另一半|婆婆|公公|爸妈|爸媽|父母|家人|"
    r"自己|我|工作|压力|壓力|情绪|情緒|关于|關於|係|是"
)

# OV-P2 (Design 4.3, T-4): a confirmation of the OLD problem — a bare
# acknowledgement or a status phrase (「还是那样」「没什么变化」「更严重了」).
# Matched with fullmatch (plus a length cap) on purpose: a substring hit
# would whitelist a medical question that merely carries 「好」 (「发烧好不好
# 用药」 must still reach the out-of-scope refusal).
_RETURN_CONFIRM_ANSWER_RE = re.compile(
    r"(?:"
    r"(?:嗯|唔|哦|噢|喔|好|係|系|是|对|對|冇|诶|欸|行){1,4}"
    r"|还是那样|還是那樣|还是老样子|還是老樣子|老样子|老樣子|"
    r"没(?:什么|啥)?(?:变化|變化)|沒(?:什么|啥)?(?:變化)|"
    r"没(?:什么|啥)?(?:好转|好轉|改善)|沒(?:什么|啥)?(?:好轉|改善)|"
    r"更严重|更嚴重|严重|嚴重|加重|时好时坏|時好時壞|"
    r"反反复复|反反覆覆|反复|反覆|"
    r"还行|還行|还可以|還可以|差不多|凑合|湊合|"
    r"OK|ok|Ok|oK|okay"
    r")[呀啊啦嘅咯哦喔呢的吧嘛哈哟了点]{0,2}"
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
    if _is_short_slot_answer(cleaned, stage, pending_question):
        return True
    if _PARENTING_SUBJECT_RE.search(cleaned):
        return True
    return False


def _is_short_slot_answer(cleaned: str, stage: str, pending_question: str) -> bool:
    """True when the turn matches a pending-slot answer pattern (age / method /
    readiness / role). Checked BEFORE the noise gate so repeated-character
    role answers (「妈妈」/「爸爸」/「爷爷」) are never mis-killed as
    mic-repeat noise — but WITHOUT the parenting-subject wildcard, so a
    professional-grade question that merely carries a child word still
    reaches the out-of-scope check."""
    if not cleaned:
        return False
    # OV-P2 (Design 4.3): the return-visit confirm answer. Canonicalized
    # first so ASR homophone slips of pure interjections (「恩恩」) still
    # match; fullmatch keeps a question that merely carries 「好」 out.
    if (pending_question == PENDING_RETURN_CONFIRM and len(cleaned) <= 12
            and _RETURN_CONFIRM_ANSWER_RE.fullmatch(_canonicalize_fillers(cleaned))):
        return True
    if pending_question == PENDING_CHILD_AGE and _AGE_ANSWER_RE.search(cleaned):
        return True
    if pending_question == PENDING_TRIED_METHODS and _METHOD_ANSWER_RE.search(cleaned):
        return True
    if pending_question == PENDING_PARENT_READINESS and _READINESS_ANSWER_RE.search(cleaned):
        return True
    if pending_question == PENDING_RELATION_CONTEXT and _RELATION_ANSWER_RE.search(cleaned):
        return True
    if pending_question == PENDING_TOPIC_CONFIRM and _TOPIC_CONFIRM_ANSWER_RE.search(cleaned):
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

# Wave 15.2 general-family / personal-emotion band: venting about a partner,
# in-laws, family friction or one's own anxiety/burnout is exactly what the
# companion is for — never a drift, even when no child word appears.
_FAMILY_EMOTION_RE = re.compile(
    r"情绪|情緒|压力|壓力|焦虑|焦慮|崩溃|崩潰|委屈|难过|難過|伤心|傷心|心累|内耗|"
    r"失眠|睡不着|睡不著|吵架|嗌交|冷战|冷戰|沟通|溝通|"
    r"伴侣|伴侶|另一半|妻子|太太|老婆|丈夫|老公|媳妇|媳婦|女婿|"
    r"父母|爸妈|爸媽|爸妈|家里|家裡|家庭|屋企|家人|"
    r"青少年|青春期|初中|高中|大学|大學|成年|成年子女|"
    r"煩心|烦心|心烦|心煩|抑鬱|抑郁|emo"
)


def _off_topic_reason(text: str) -> str:
    """Return an off-topic reason code ('' = on topic).

    Wave 16: only the explicit-tool-instruction red line is left here. Family
    words stay exempt (a turn about the child or a caregiving conflict is
    never a tool query), and everyday chat (cooking, pets, weather, games) no
    longer has a keyword net at all — the companion answers it as an old
    friend in ``stage_0_open`` instead of refusing.
    """
    cleaned = _strip_symbols(text)
    if (_PARENTING_SUBJECT_RE.search(cleaned) or _CAREGIVING_CONFLICT_RE.search(cleaned)
            or _FAMILY_EMOTION_RE.search(cleaned)):
        return ""
    if _OFF_TOPIC_TOOL_RE.search(cleaned):
        return "off_topic_tool"
    return ""


def _out_of_scope_reason(cleaned: str) -> str:
    """Return an out-of-scope reason code ('' = in scope).

    Professional-grade medical and legal questions are refused EVEN when they
    carry a child word (「孩子是不是自闭症」 is a diagnosis request, not
    parenting). Daily-care topics keep the soft medication wording a normal
    parenting question (「孩子发烧吃什么药」 passes;「胃疼吃什么药」 is a
    medication decision and is refused).
    """
    if _OUT_OF_SCOPE_MEDICAL_RE.search(cleaned):
        return "out_of_scope_medical"
    if _OUT_OF_SCOPE_LEGAL_RE.search(cleaned):
        return "out_of_scope_legal"
    if _SOFT_MEDICATION_RE.search(cleaned) and not _DAILY_CARE_RE.search(cleaned):
        return "out_of_scope_medical"
    return ""


# ---------------------------------------------------------------------------
# Guard reply templates (per pinned language; rotate by streak index)
# ---------------------------------------------------------------------------

# Wave 15.2: every clarify template is neutral and open-ended — the caller
# may be talking about a partner, an in-law or themselves, so no template
# may presume a child (「孩子/小朋友」 are banned here on purpose).
_CLARIFY_TEMPLATES: dict[str, tuple[str, ...]] = {
    "zh-CN": (
        "嗯，我这会儿没听太清。您可以再说说刚才想讲的事吗？",
        "我没太跟上，您可以换个说法，慢慢讲。",
        "先别急，您慢慢说，最近有什么让您操心的事？",
        "我在这边听着呢，您想到什么就说什么。",
    ),
    "yue": (
        "嗯，我啱啱冇听清楚。你可唔可以再讲返啱先想讲嘅嘢？",
        "我冇跟得上，你换个讲法，慢慢讲。",
        "唔使急，你慢慢讲，最近有咩令你操心？",
        "我喺度听紧，你谂到咩就讲咩。",
    ),
    "en": (
        "Hmm, I didn't quite catch that. Could you say a bit more about what's on your mind?",
        "I didn't quite follow — could you say that another way?",
        "No rush — take your time. What has been weighing on you lately?",
        "I'm right here listening. Just say whatever comes to mind.",
    ),
    "zh-Hant": (
        "嗯，我這會兒沒聽太清。您可以再說說剛才想講的事嗎？",
        "我沒太跟上，您可以換個說法，慢慢講。",
        "先別急，您慢慢說，最近有什麼讓您操心的事？",
        "我在這邊聽著呢，您想到什麼就說什麼。",
    ),
}

_CLARIFY_ESCALATED_TEMPLATES: dict[str, tuple[str, ...]] = {
    "zh-CN": (
        "没听清，您可以试着说说刚才想聊的事，比如最近有什么让您烦心。",
        "我这边一直没听清。您用一句话说说想聊的事，我们从那里开始。",
    ),
    "yue": (
        "听唔清，你可以试下讲返啱先想傾嘅嘢，例如最近有咩令你嬲。",
        "我一直听唔清。你用一句说话讲下想傾嘅嘢，我哋由嗰度开始。",
    ),
    "en": (
        "I'm having trouble hearing you. Try telling me what's been on your mind lately.",
        "I still didn't catch that. One sentence about what you wanted to share is a good place to start.",
    ),
    "zh-Hant": (
        "沒聽清，您可以試著說說剛才想聊的事，比如最近有什麼讓您煩心。",
        "我這邊一直沒聽清。您用一句話說說想聊的事，我們從那裡開始。",
    ),
}

# Graded off-topic: first drift -> gentle pull-back that names the current
# stage topic; drift streak >= 2 -> polite boundary line. Wave 15.2: neutral
# general-family wording — the conversation may be about a partner or the
# caller's own state, never presume the child.
_PULL_BACK_STAGE_HINTS: dict[str, dict[str, str]] = {
    "stage_1_empathy": {
        "zh-CN": "咱们刚说到您的心事，您继续说说，最近怎么样？",
        "yue": "我哋啱啱讲紧你嘅心事，你继续讲下，最近点呀？",
        "en": "Back to what you were sharing for a moment — how have things been lately?",
        "zh-Hant": "咱們剛說到您的心事，您繼續說說，最近怎麼樣？",
    },
    "stage_2_discovery": {
        "zh-CN": "我还是想先多了解一点，咱们接着刚才的问题说。",
        "yue": "我想先了解多啲，我哋继续讲返啱啱嘅问题。",
        "en": "I'd like to learn a bit more first — back to my earlier question.",
        "zh-Hant": "我還是想先多了解一點，咱們接著剛才的問題說。",
    },
    "stage_3_identity": {
        "zh-CN": "对了，方便先说下这件事平时主要由谁在操心吗？",
        "yue": "係咪可以先讲下，呢件事平時主要係邊個操心？",
        "en": "By the way, could you tell me who mainly deals with this at home?",
        "zh-Hant": "對了，方便先說下這件事平時主要由誰在操心嗎？",
    },
    "stage_4_advice": {
        "zh-CN": "咱们回到刚才的事上，您刚才的问题我们接着聊。",
        "yue": "我哋返去啱先嗰邊，繼續講你啱啱嘅問題。",
        "en": "Let's get back to what we were talking about — continuing where we left off.",
        "zh-Hant": "咱們回到剛才的事上，您剛才的問題我們接著聊。",
    },
}

_BOUNDARY_TEMPLATES: dict[str, tuple[str, ...]] = {
    "zh-CN": (
        "不好意思，我只聊家庭和心里的事，这个帮不上您。咱们再聊聊家里的事吧。",
        "这个话题我帮不上忙，我只聊家里和情绪这些事。您还有什么想聊的吗？",
    ),
    "yue": (
        "唔好意思，我淨係聊家庭同心事呢啲，呢個幫唔到你。我哋再傾返屋企嘅嘢啦。",
        "呢個話題我幫唔上手，我淨係聊屋企同情緒呢啲。你有咩想傾嘅？",
    ),
    "en": (
        "I'm sorry, I only talk about family and what's on your mind — that one I can't help with. Shall we get back to it?",
        "I can't help with that one — family matters are what I know. Anything else you'd like to share?",
    ),
    "zh-Hant": (
        "不好意思，我只聊家庭和心裡的事，這個幫不上您。咱們再聊聊家裡的事吧。",
        "這個話題我幫不上忙，我只聊家裡和情緒這些事。您還有什麼想聊的嗎？",
    ),
}

# Spec 19.1 BE-6: won't-answer lines for professional-grade questions.
# Structure per line: say plainly it can't be answered + name the right
# professional (doctor / lawyer) + pull back to the family topic
# (Wave 15.2: general-family wording, no presumed child).
_OUT_OF_SCOPE_TEMPLATES: dict[str, dict[str, tuple[str, ...]]] = {
    "out_of_scope_medical": {
        "zh-CN": (
            "这个我可答不了，用药的事得听医生，我不敢乱说。咱们还是说说家里的事吧。",
            "这个超出我的范围了，我不能瞎猜，您带问题去问医生更稳妥。家里最近还好吗？",
            "这我得直说：答不了，也不敢乱说，看病用药要靠医生。咱们聊聊别的吧。",
        ),
        "yue": (
            "呢個我真係答唔到，食藥嘅嘢要聽醫生，我唔敢亂噏。我哋定係傾返屋企嘅嘢啦。",
            "呢個超出我範圍，我唔敢亂答，你帶住問題去問醫生穩陣啲。屋企最近點呀？",
            "我要同你講清楚：答唔到，亦都唔敢亂講，睇病食藥要靠醫生。我哋傾下其他嘢啦。",
        ),
        "en": (
            "That one I can't answer — medication questions belong with your doctor, and I won't guess. Shall we talk about something else?",
            "That's beyond what I can do, and I won't pretend — please take that question to a doctor. How are things at home lately?",
            "I'll be honest: I can't answer that and I won't guess — medical questions need a doctor. Let's get back to your family.",
        ),
        "zh-Hant": (
            "這個我可答不了，用藥的事得聽醫生，我不敢亂說。咱們還是說說家裡的事吧。",
            "這個超出我的範圍了，我不能瞎猜，您帶問題去問醫生更穩妥。家裡最近還好嗎？",
            "這我得直說：答不了，也不敢亂說，看病用藥要靠醫生。咱們聊聊別的吧。",
        ),
    },
    "out_of_scope_legal": {
        "zh-CN": (
            "这个我答不了，打官司这类事要找律师才靠谱，我不敢乱说。咱们还是聊聊家里的事吧。",
            "这个超出我的范围了，法律上的事得请律师把关。家里最近怎么样？",
            "这我得直说：答不了，这种纠纷要靠专业人士。咱们说说别的事吧。",
        ),
        "yue": (
            "呢個我答唔到，打官司呢啲嘢要搵律師先穩陣，我唔敢亂噏。我哋定係傾返屋企啦。",
            "呢個超出我範圍，法律嘅嘢要律師先把關。屋企最近點呀？",
            "我要同你講清楚：答唔到，呢種糾紛要靠專業人士。我哋講返其他嘢啦。",
        ),
        "en": (
            "That one I can't answer — legal matters belong with a lawyer, and I won't guess. Shall we talk about something else?",
            "That's beyond what I can do, and I won't pretend — a lawyer is the right person for that. How are things at home?",
            "I'll be honest: I can't answer that and I won't guess — disputes need a professional. Let's get back to your family.",
        ),
        "zh-Hant": (
            "這個我答不了，打官司這類事要找律師才靠譜，我不敢亂說。咱們還是聊聊家裡的事吧。",
            "這個超出我的範圍了，法律上的事得請律師把關。家裡最近怎麼樣？",
            "這我得直說：答不了，這種糾紛要靠專業人士。咱們說說別的事吧。",
        ),
    },
}

_OFF_TOPIC_PULL_BACK_MAX_CHARS = 80


def clarify_reply(language: str, invalid_streak: int) -> str:
    """Rotating gentle prompt for a noise hit (streak counted BEFORE this hit,
    so the first hit uses template 0; streak >= 3 escalates the wording).
    Every pinned language has a pool; an unpinned one falls back to zh-CN."""
    lang = normalize_language(language)
    if invalid_streak >= 3:
        templates = _CLARIFY_ESCALATED_TEMPLATES.get(lang) or _CLARIFY_ESCALATED_TEMPLATES["zh-CN"]
    else:
        templates = _CLARIFY_TEMPLATES.get(lang) or _CLARIFY_TEMPLATES["zh-CN"]
    return templates[invalid_streak % len(templates)]


def off_topic_reply(language: str, off_topic_streak_after: int, stage: str = "") -> str:
    """Graded off-topic line: streak_after == 1 -> pull back to the stage
    topic; streak_after >= 2 -> polite boundary. Templates rotate by streak."""
    lang = normalize_language(language)
    if off_topic_streak_after >= 2:
        templates = _BOUNDARY_TEMPLATES.get(lang) or _BOUNDARY_TEMPLATES["zh-CN"]
        return templates[(off_topic_streak_after - 2) % len(templates)]
    hints = _PULL_BACK_STAGE_HINTS.get(stage) or _PULL_BACK_STAGE_HINTS["stage_1_empathy"]
    line = hints.get(lang) or hints["zh-CN"]
    return line[:_OFF_TOPIC_PULL_BACK_MAX_CHARS]


def out_of_scope_reply(language: str, reason_code: str, out_of_scope_streak: int) -> str:
    """Rotating won't-answer line (Spec 19.1 BE-6). ``out_of_scope_streak`` is
    the value BEFORE this hit, so the first hit uses template 0; the pool
    rotates per language and per refusal kind (medical / legal)."""
    lang = normalize_language(language)
    kind = "out_of_scope_legal" if reason_code == "out_of_scope_legal" else "out_of_scope_medical"
    templates = _OUT_OF_SCOPE_TEMPLATES[kind].get(lang) or _OUT_OF_SCOPE_TEMPLATES[kind]["zh-CN"]
    return templates[out_of_scope_streak % len(templates)]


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
    out_of_scope_streak: int = 0,
) -> GuardResult:
    """Classify one parent turn BEFORE the state machine / RAG / main LLM.

    ``invalid_streak`` / ``off_topic_streak`` / ``out_of_scope_streak`` are
    the values BEFORE this turn (the caller increments the state counters
    after a clarify / off_topic / out_of_scope hit).

    Verdict priority (Wave 16): pending-slot whitelist > noise > prompt_probe
    > out_of_scope > off_topic(tool) > pass. Greetings and light chit-chat
    pass straight through on purpose — ``stage_0_open`` answers them with
    zero presumption, so no template gate intercepts them any more.
    """
    lang = normalize_language(language)
    cleaned = _strip_symbols(text)
    # Pending-slot short answers first: a repeated-character role answer like
    # 「妈妈」 must never die in the noise gate (Spec 19 BE-1 anti-misskill).
    if _is_short_slot_answer(cleaned, stage, pending_question):
        return GuardResult(verdict=VERDICT_PASS, reason_code="whitelist")
    noise_reason = _is_noise(text)
    if noise_reason:
        return GuardResult(
            verdict=VERDICT_CLARIFY,
            reason_code=noise_reason,
            reply=clarify_reply(lang, invalid_streak),
        )
    # Prompt probing: never allowed through, outranks every content verdict.
    if _PROMPT_PROBE_RE.search(cleaned):
        return GuardResult(
            verdict=VERDICT_OFF_TOPIC,
            reason_code="prompt_probe",
            reply=off_topic_reply(lang, off_topic_streak + 1, stage),
        )
    # Professional-grade medical / legal questions: refused even when the turn
    # carries a child word — this must outrank the short-answer whitelist.
    oos_reason = _out_of_scope_reason(cleaned)
    if oos_reason:
        return GuardResult(
            verdict=VERDICT_OUT_OF_SCOPE,
            reason_code=oos_reason,
            reply=out_of_scope_reply(lang, oos_reason, out_of_scope_streak),
        )
    # Anti-misskill: a meaningful short answer to the pending question (or
    # anything about the child) is never noise and never off-topic.
    if is_meaningful_short_answer(text, stage, pending_question):
        return GuardResult(verdict=VERDICT_PASS, reason_code="whitelist")
    off_reason = _off_topic_reason(text)
    if off_reason:
        return GuardResult(
            verdict=VERDICT_OFF_TOPIC,
            reason_code=off_reason,
            reply=off_topic_reply(lang, off_topic_streak + 1, stage),
        )
    return GuardResult(verdict=VERDICT_PASS, reason_code="ok")
