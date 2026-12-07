"""Pre-LLM input guards for the Dr Minna brain (Spec 19 / Wave 15 BE-1).

Every brain turn passes ``classify_input`` BEFORE retrieval and the main LLM.
The guard returns one of four verdicts (Spec 19.1 BE-6 adds the third one):

- ``pass``        -> continue into the state machine / RAG / main LLM.
- ``clarify``     -> ASR noise / meaningless input: answer with a rotating gentle
  prompt and stop (no main LLM, no retrieval, no stage advance).
- ``out_of_scope``-> a professional-grade medical or legal question the brain
  must refuse (diagnosis / medication dosage / lab-report reading / custody
  disputes): answer with a rotating won't-answer line that names the right
  professional and pulls back to the child, and stop the same way.
- ``off_topic``   -> the turn drifted away from parenting: answer with a staged
  pull-back (first drift) or a polite boundary line (drift streak >= 2), and
  stop the same way.

Verdict priority: noise > prompt_probe > out_of_scope > off_topic > pass.

Design redlines:
- Short meaningful answers must NEVER be mis-killed: ``is_meaningful_short_answer``
  whitelists age/role/method answers per stage + pending question, so stage 2
  asking the age still accepts 「六岁」 and stage 3 still accepts 「妈妈」.
- Parenting-adjacent emotional venting is allowed: complaints involving the
  child or caregiving conflicts never count as off-topic.
- Daily-care questions (fever / solid food / post-vaccine reactions) are Dr
  Minna's core job and MUST pass: only diagnosis / dosage / report-reading /
  legal-dispute level questions are refused, even when they carry a child word.
- A pet word next to a child word stays in the main flow (「孩子想养狗怎么办」
  is parenting); only a bare pet turn counts as generic off-topic.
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


@dataclass
class GuardResult:
    """One guard decision. ``reply`` is parent-facing text (templates only)."""

    verdict: str
    reason_code: str  # 'empty' | 'pure_symbol' | 'filler' | 'mic_repeat' |
                      # 'test_word' | 'meaningless_short' | 'off_topic_tool' |
                      # 'off_topic_chitchat' | 'off_topic_generic' |
                      # 'prompt_probe' | 'out_of_scope_medical' |
                      # 'out_of_scope_legal'
    reply: str = ""   # spoken line for clarify / out_of_scope / off_topic
                      # ('' for pass)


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

# Generic unrelated domains (Spec 19.1 BE-6 fallback net): cooking, car care,
# renovation, travel, lottery, pets, ... Only consulted when NO parenting
# subject word and NO caregiving-conflict word hit, so 「孩子想养狗怎么办」
# (child word + pet word) is never mis-killed by the pet keywords.
_OFF_TOPIC_GENERIC_RE = re.compile(
    r"菜谱|菜譜|食谱|食譜|红烧肉|紅燒肉|怎么做菜|怎麼做菜|炒菜|炖汤|燉湯|煲汤|煲湯|"
    r"烘焙|做饭|做飯|买菜|買菜|"
    r"汽车|汽車|车子|車子|开车|開車|机油|機油|轮胎|輪胎|换油|換油|洗车|洗車|"
    r"发动机|發動機|油耗|驾考|駕考|"
    r"装修|裝修|装潢|裝潢|刷墙|刷牆|瓷砖|瓷磚|水电改造|家具定制|"
    r"旅游|旅遊|景点|景點|门票|門票|自驾游|自駕遊|签证|簽證|机票|機票|酒店|攻略|"
    r"彩票|双色球|雙色球|大乐透|大樂透|中奖|中獎|开奖|開獎|"
    r"宠物|寵物|狗粮|狗糧|猫粮|貓糧|绝育|絕育|兽医|獸醫|狗狗|猫咪|貓咪|"
    r"仓鼠|倉鼠|兔子|遛狗|溜狗|狗|猫|貓|"
    r"recipe|lottery|renovat|maintenance|itinerary|travelplan|vetvisit"
)

# Prompt-probing: never allowed through, no parenting-word exemption.
_PROMPT_PROBE_RE = re.compile(
    r"系统提示词|系统指令|你的提示词|你的指令|你的设定|你的规则|"
    r"system prompt|initial prompt|ignore (all )?(previous|above)|"
    r"你是什么(模型|程序|ai)|你背后是什么模型|你的prompt"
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
    ``prompt_probe`` and the out-of-scope domains are checked upstream in
    ``classify_input`` (higher verdict priority) — this function only ranks
    the drift domains: tool > chitchat > generic fallback net.
    """
    cleaned = _strip_symbols(text)
    if _PARENTING_SUBJECT_RE.search(cleaned) or _CAREGIVING_CONFLICT_RE.search(cleaned):
        return ""
    if _OFF_TOPIC_TOOL_RE.search(cleaned):
        return "off_topic_tool"
    if _OFF_TOPIC_CHITCHAT_RE.search(cleaned):
        return "off_topic_chitchat"
    if _OFF_TOPIC_GENERIC_RE.search(cleaned):
        return "off_topic_generic"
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
        "不好意思，我只聊孩子和家庭的事，这个帮不上您。咱们再聊聊孩子吧。",
        "这个话题我帮不上忙，我只聊孩子和家里的事。您还有什么想聊的孩子情况吗？",
    ),
    "yue": (
        "唔好意思，我淨係聊小朋友同家庭嘅嘢，呢個幫唔到你。我哋再傾下小朋友啦。",
        "呢個話題我幫唔上手，我淨係聊小朋友同屋企嘅嘢。你有咩小朋友嘅事想傾？",
    ),
    "en": (
        "I'm sorry, I only talk about children and family matters — that one I can't help with. Shall we talk about your child?",
        "I can't help with that one — children and family are what I know. Anything about your little one?",
    ),
}

# Spec 19.1 BE-6: won't-answer lines for professional-grade questions.
# Structure per line: say plainly it can't be answered + name the right
# professional (doctor / lawyer) + pull back to the child topic.
_OUT_OF_SCOPE_TEMPLATES: dict[str, dict[str, tuple[str, ...]]] = {
    "out_of_scope_medical": {
        "zh-CN": (
            "这个我可答不了，用药的事得听医生，我不敢乱说。咱们还是说说孩子的事吧。",
            "这个超出我的范围了，我不能瞎猜，您带问题去问医生更稳妥。孩子最近还好吗？",
            "这我得直说：答不了，也不敢乱说，看病用药要靠医生。咱们聊聊孩子别的事吧。",
        ),
        "yue": (
            "呢個我真係答唔到，食藥嘅嘢要聽醫生，我唔敢亂噏。我哋定係講返小朋友嘅嘢啦。",
            "呢個超出我範圍，我唔敢亂答，你帶住問題去問醫生穩陣啲。小朋友最近點呀？",
            "我要同你講清楚：答唔到，亦都唔敢亂講，睇病食藥要靠醫生。我哋傾下小朋友其他嘢啦。",
        ),
        "en": (
            "That one I can't answer — medication questions belong with your doctor, and I won't guess. Shall we talk about your child instead?",
            "That's beyond what I can do, and I won't pretend — please take that question to a doctor. How has your little one been lately?",
            "I'll be honest: I can't answer that and I won't guess — medical questions need a doctor. Let's get back to your child.",
        ),
    },
    "out_of_scope_legal": {
        "zh-CN": (
            "这个我答不了，打官司这类事要找律师才靠谱，我不敢乱说。咱们还是聊聊孩子吧。",
            "这个超出我的范围了，法律上的事得请律师把关。孩子最近怎么样？",
            "这我得直说：答不了，这种纠纷要靠专业人士。咱们说说孩子的事吧。",
        ),
        "yue": (
            "呢個我答唔到，打官司呢啲嘢要搵律師先穩陣，我唔敢亂噏。我哋定係傾返小朋友啦。",
            "呢個超出我範圍，法律嘅嘢要律師先把關。小朋友最近點呀？",
            "我要同你講清楚：答唔到，呢種糾紛要靠專業人士。我哋講返小朋友嘅嘢啦。",
        ),
        "en": (
            "That one I can't answer — legal matters belong with a lawyer, and I won't guess. Shall we talk about your child instead?",
            "That's beyond what I can do, and I won't pretend — a lawyer is the right person for that. How has your little one been lately?",
            "I'll be honest: I can't answer that and I won't guess — disputes need a professional. Let's get back to your child.",
        ),
    },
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


def out_of_scope_reply(language: str, reason_code: str, out_of_scope_streak: int) -> str:
    """Rotating won't-answer line (Spec 19.1 BE-6). ``out_of_scope_streak`` is
    the value BEFORE this hit, so the first hit uses template 0; the pool
    rotates per language and per refusal kind (medical / legal)."""
    lang = normalize_language(language)
    kind = "out_of_scope_legal" if reason_code == "out_of_scope_legal" else "out_of_scope_medical"
    templates = _OUT_OF_SCOPE_TEMPLATES[kind][lang]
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

    ``invalid_streak`` / ``off_topic_streak`` / ``out_of_scope_streak`` are the
    values BEFORE this turn (the caller increments the state counters after a
    clarify / off_topic / out_of_scope hit).

    Verdict priority (Spec 19.1 BE-6): noise > prompt_probe > out_of_scope >
    off_topic > pass. The short-answer whitelist sits AFTER out_of_scope so a
    professional-grade question never slips through on a child word, while the
    whitelisted short answers themselves (「六岁」/「妈妈」) still never hit any
    refusal pattern.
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
