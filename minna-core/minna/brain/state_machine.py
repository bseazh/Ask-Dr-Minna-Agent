"""Five-stage consultation state machine for the Dr Minna brain (Wave 16).

One ``SessionDialogueState`` per ``X-Minna-Session-ID``, kept in a process-local
dict with a 2-hour idle TTL (FR-021 / D-06: a parent who detours to the toolbox
— or across town — and comes back within 2 hours continues the same
conversation; the lazy sweep runs on every access). States are cache, not
records: the durable copy lives in the ``session_memory`` table through the
business API (``brain/app.py``), so a process restart restores stage + facts
from the database instead of losing the conversation.

Stages (strict order, one stage per turn — the turn is answered under the
CURRENT stage prompt, then advanced):

0. ``stage_0_open``      — the Wave 16 default: natural opening / light
   small talk. The reply is a warm old-friend chat turn with ZERO presumption
   (no invented child, no invented worry) and no push towards stage 1. The
   session leaves this lane only when the caller really states a concern or
   an emotion (rule cue in ``record_user_turn``), which promotes the machine
   to ``stage_1_empathy`` so the very same turn is answered empathically.
1. ``stage_1_empathy``   — exactly ONE valid empathy turn before probing
   (FR-024, the customer-confirmed pacing: 共情一句后即可提问). Even if the
   caller demands advice on turn 1, the reply stays empathic.
2. ``stage_2_discovery`` — soft-guidance discovery (Wave 16: no verbatim
   questionnaire template any more), at most one natural question per turn,
   DYNAMIC slot order picked from the detected ``topic_subject`` (Wave 15.2):
     child           -> child_age -> tried_methods -> parent_readiness
     family_relation -> relation_context -> tried_methods -> parent_readiness
     self_emotion    -> relation_context -> tried_methods -> parent_readiness
     ""(unclear)     -> topic_confirm (who is this about? how long?) first,
                        then re-routed by the answer.
   Slots silently filled on earlier turns are skipped; 3 slots filled or
   3 questions asked -> next stage.
3. ``stage_3_identity``  — gentle caregiver-role confirmation; skipped entirely
   when the role was already picked up from earlier turns, and skipped for the
   general-family paths (family_relation / self_emotion — asking who takes
   care of the child there would be jarring, Wave 15.2).
4. ``stage_4_advice``    — plain-language tailored advice; the stage persists
   so follow-up questions keep flowing.

Slot + topic-subject extraction is rule/regex only (zero extra LLM calls) and
stores slot values + counters only — never the caller's raw utterance. Wave 16
mounts a Layer-2 ``WorkingMemory`` on every state: rule facts are extracted in
the same zero-latency pass, and the background LLM refresh runs entirely
outside this module (``brain/memory.py``). Guards feed the ``invalid_streak``
/ ``off_topic_streak`` counters; guard-verdict turns never reach this module's
advance path.

Thread safety: brain turns may arrive concurrently; ``_states`` access is
guarded by a module lock and per-state counters are mutated only through the
module functions (``record_user_turn`` / ``advance`` / ``note_*``).
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field

from minna.brain.memory import (
    CORE_TOPIC_MAX_CHARS,
    SLOT_KEYS,
    WorkingMemory,
    observe_user_turn,
    sync_slots,
)

STAGE_0 = "stage_0_open"
STAGE_1 = "stage_1_empathy"
STAGE_2 = "stage_2_discovery"
STAGE_3 = "stage_3_identity"
STAGE_4 = "stage_4_advice"

STAGES: tuple[str, ...] = (STAGE_0, STAGE_1, STAGE_2, STAGE_3, STAGE_4)

SESSION_TTL_SECONDS = 2 * 60 * 60      # idle expiry (FR-021/D-06: 2 hours)
EMPATHY_TURNS_REQUIRED = 1             # FR-024: one empathy turn, then probing
DISCOVERY_MAX_QUESTIONS = 3            # 3 slots -> at most 3 questions
IDENTITY_TURNS_REQUIRED = 1            # one gentle confirmation when not skipped
MIN_CORE_ISSUE_CHARS = 2               # a theme fragment shorter than this is noise

# Default discovery order (Spec 19 BE-2, the child path). The LIVE order is
# dynamic per topic_subject — see ``slots_for``.
DISCOVERY_SLOTS: tuple[str, ...] = ("child_age", "tried_methods", "parent_readiness")

# Wave 15.2 topic subjects detected from the caller's own words (regex, zero LLM).
TOPIC_CHILD = "child"
TOPIC_FAMILY_RELATION = "family_relation"
TOPIC_SELF_EMOTION = "self_emotion"

READINESS_HAS_IDEAS = "有思路"
READINESS_HELPLESS = "束手无策"

# OV-P2 (Design 4.3) return-visit statuses. ``pending`` = a new session whose
# cold start stashed the parent's OLD issue from the committed facts; the
# pending turn asks the one confirm question (no retrieval). ``awaiting_
# confirm`` = the confirm question was asked, this turn reads the parent's
# answer. ``confirmed_old`` = same problem again, the stashed slots merged in
# and advice may start. ``new_issue`` = the parent came back with something
# else; the stash is dropped, the identity slots stay.
RETURN_VISIT_PENDING = "pending"
RETURN_VISIT_AWAITING_CONFIRM = "awaiting_confirm"
RETURN_VISIT_CONFIRMED_OLD = "confirmed_old"
RETURN_VISIT_NEW_ISSUE = "new_issue"

# OV-P2 (Design 3.2): the core issue is a short LITERAL fragment of the
# parent's own words (<= 24 chars, polite openings stripped) so the profile
# and the memory commit stay in human words — never the internal enum.
_CORE_ISSUE_MAX_CHARS = 24
_SLOT_VALUE_MAX_CHARS = 30

_ROLE_PATTERNS: tuple[tuple[str, str], ...] = (
    ("妈妈", "妈妈"), ("媽媽", "妈妈"), ("母亲", "母亲"), ("母親", "母亲"),
    ("全职妈妈", "妈妈"), ("全職媽媽", "妈妈"),
    ("爸爸", "爸爸"), ("父亲", "父亲"), ("父親", "父亲"),
    ("全职爸爸", "爸爸"), ("全職爸爸", "爸爸"),
    ("爷爷", "爷爷"), ("爺爺", "爷爷"),
    ("奶奶", "奶奶"), ("外婆", "外婆"), ("外公", "外公"),
    ("姥姥", "外婆"), ("姥爷", "姥爷"),
    ("阿姨", "阿姨"), ("保姆", "保姆"),
)
_AGE_RE = re.compile(
    r"(?:[0-9０-９]|[零一二两三四五六七八九十]{1,3})\s*(?:岁半|歲半|周岁|週歲|周歲|岁|歲)|"
    r"(?:[0-9０-９]+|[零一二两三四五六七八九十]{1,3})\s*(?:个月|個月)|"
    r"刚出生|剛出生|新生兒|新生儿|未满月|未滿月"
)
_I_AM_RE = re.compile(r"我是|我係|我是他|我是她|孩子是我|由我帶|由我带")
_METHOD_RE = re.compile(r"试过|試過|讲过道理|講過道理|讲道理|講道理|吼过|吼過|罚过|罰過|"
                        r"骂过|罵過|奖励|獎勵|绘本|繪本|冷处理|冷處理|讲绘本|講繪本|"
                        r"沟通过|溝通過|聊过|傾過|谈过|談過|倾诉|傾訴|调节|調節|深呼吸|运动|運動")
_HAS_IDEAS_RE = re.compile(r"有思路|有想法|有方向|有头绪|有頭緒|有点思路|有些想法")
_HELPLESS_RE = re.compile(r"束手无策|束手無策|没辙|沒轍|没头绪|沒頭緒|不知道怎么办|"
                          r"不知道怎麼辦|唔知點算|完全没办法|完全沒辦法|毫无办法")

# --- Wave 15.2 topic-subject detection (rule/regex, zero delay) -----------
# child wins over family_relation wins over self_emotion: an explicit child
# word always anchors the topic (「孩子他妈和我吵架」 is still about the kid).
_CHILD_SUBJECT_RE = re.compile(
    r"孩子|子女|儿子|兒子|女儿|女兒|個仔|个仔|阿仔|仔仔|個女|个女|阿女|女女|"
    r"娃|宝宝|寶寶|小孩|小朋友|細路|细路|闺女|閨女|"
    r"上学|上學|返學|返学|讀書|读书|幼儿园|幼兒園|学校|學校|作业|作業|功課|功课|"
    r"老师|老師|叛逆|青春期|青少年|中考|高考|辅食|輔食|发烧|發燒"
)
_FAMILY_RELATION_RE = re.compile(
    r"老公|老婆|妻子|太太|丈夫|伴侣|伴侶|另一半|夫妻|婆媳|婆婆|公公|"
    r"岳母|丈母娘|翁婿|妯娌|继父|繼父|继母|繼母|"
    r"父母|爸妈|爸媽|爸爸媽媽|家人|家里人|长辈|長輩|"
    r"和.{0,6}吵架|同.{0,6}嗌交|跟.{0,6}吵架|和.{0,6}冷战|跟.{0,6}冷战"
)
_SELF_EMOTION_RE = re.compile(
    r"压力|壓力|焦虑|焦慮|崩溃|崩潰|失眠|睡不着|睡不著|抑鬱|抑郁|emo|"
    r"烦|煩|心累|内耗|撐不住|撑不住|撑不下去|撐不下去|喘不过气|喘不過氣|"
    r"不开心|不開心|唔開心|难受|難受|情绪低落|情緒低落"
)
# relation_context slot answer: names a person, a duration or a life aspect.
_RELATION_CONTEXT_RE = re.compile(
    r"婆婆|公公|奶奶|外婆|姥姥|姥爷|爷爷|妈妈|媽媽|爸爸|老公|老婆|妻子|太太|"
    r"丈夫|伴侣|伴侶|另一半|上司|领导|領導|老板|老闆|同事|父母|爸妈|爸媽|家人|"
    r"工作|身体|身體|钱|錢|经济|經濟|感情|孩子|"
    r"[0-9０-９零一二两三四五六七八九十几幾]+\s*(?:年|个月|個月|月|日|天|礼拜|星期|週|周)"
    r"|好久|一直|最近才|刚开始|剛開始"
)


def detect_topic_subject(text: str) -> str:
    """Rule/regex topic-subject detection ('' = not yet clear), zero LLM.

    Priority child > family_relation > self_emotion keeps an explicit child
    word dominant; self_emotion additionally requires no family-relation word
    so 「最近工作和家里压力太大」 (家里 here is a place, not a person) still
    lands as the caller's own state via the aspect words (工作/压力/崩溃).
    """
    cleaned = (text or "").strip()
    if not cleaned:
        return ""
    if _CHILD_SUBJECT_RE.search(cleaned):
        return TOPIC_CHILD
    if _FAMILY_RELATION_RE.search(cleaned):
        return TOPIC_FAMILY_RELATION
    if _SELF_EMOTION_RE.search(cleaned):
        return TOPIC_SELF_EMOTION
    return ""

_states_lock = threading.Lock()
_states: dict[str, "SessionDialogueState"] = {}


@dataclass
class SessionDialogueState:
    """Per-session consultation state. Slots + counters only, no raw utterances."""

    session_id: str
    stage: str = STAGE_0          # Wave 16: sessions open in natural chat
    core_issue: str = ""          # short LITERAL parent fragment (<= 24 chars)
    # Wave 15.2: what the consultation is actually about, detected from the
    # caller's own words — child | family_relation | self_emotion | '' (not
    # clear yet). Drives the dynamic discovery slot order and the stage-3
    # identity skip; never presumed for the caller.
    topic_subject: str = ""
    relation_context: str = ""    # who/what aspect + how long (family/self paths)
    child_age: str = ""           # e.g. 「三岁」
    tried_methods: str = ""
    parent_readiness: str = ""    # READINESS_HAS_IDEAS | READINESS_HELPLESS | ''
    caregiver_role: str = ""      # 妈妈/爸爸/爷爷/奶奶/外公/外婆/...
    # Wave 16 Layer-2 working memory (rule facts + background LLM refresh).
    memory: WorkingMemory = field(default_factory=WorkingMemory)
    # Phase 2 (Spec D-7): the parent's own committed long-term memory — the
    # facts document fetched ONCE per session restore, the episodic recall per
    # turn (in parallel with the book retrieval). Both stay empty while the
    # MINNA_LONGTERM_MEMORY_ENABLED master switch is off (default); the prompt
    # renders them as background only.
    longterm_facts: dict = field(default_factory=dict)
    longterm_recalls: list = field(default_factory=list)
    # OV-P2 (Design 4): the return-visit closure. ``return_visit_status`` runs
    # the two-turn confirm state machine (pending -> awaiting_confirm ->
    # confirmed_old, or -> new_issue); ``prior_issue_snapshot`` holds the OLD
    # issue slots parsed from the committed facts at cold start — stashed, so
    # they can never pollute a brand-new problem, and only merged into the
    # live state when the parent confirms the same thing again (T-5).
    return_visit_status: str = ""
    prior_issue_snapshot: dict = field(default_factory=dict)
    empathy_turns: int = 0
    discovery_step: int = 0       # questions asked inside stage 2
    identity_turns: int = 0       # confirmation turns inside stage 3
    off_topic_streak: int = 0
    out_of_scope_streak: int = 0  # won't-answer refusals (Spec 19.1 BE-6)
    invalid_streak: int = 0
    updated_at: float = field(default_factory=time.time)

    def filled_slots(self) -> int:
        return sum(1 for slot in slots_for(self) if slot_filled(self, slot))


# ---------------------------------------------------------------------------
# Wave 15.2 dynamic discovery slots (per detected topic_subject)
# ---------------------------------------------------------------------------

def slots_for(state: SessionDialogueState) -> tuple[str, ...]:
    """The discovery slot order for THIS session's detected topic.

    child           -> age, methods, readiness (the Spec 19 fixed order)
    family_relation -> relation_context (which family member, how long),
                       methods (how they tried talking it through), readiness
    self_emotion    -> relation_context (which life aspect, how long),
                       methods (how they usually cope / vent), readiness
    '' (unclear)    -> a gentle who-is-this-about confirmation first, then the
    order re-routes the moment the answer names a subject.
    """
    if state.topic_subject == TOPIC_CHILD:
        return ("child_age", "tried_methods", "parent_readiness")
    if state.topic_subject in (TOPIC_FAMILY_RELATION, TOPIC_SELF_EMOTION):
        return ("relation_context", "tried_methods", "parent_readiness")
    return ("topic_confirm", "tried_methods", "parent_readiness")


def slot_filled(state: SessionDialogueState, slot: str) -> bool:
    """True when the slot already carries its answer. ``topic_confirm`` counts
    as filled the moment any subject was detected (the confirmation question
    did its job), so it is never asked twice."""
    if slot == "topic_confirm":
        return bool(state.topic_subject)
    if slot == "relation_context":
        return bool(state.relation_context)
    return bool(getattr(state, slot, ""))


# ---------------------------------------------------------------------------
# Store access (process-local, TTL'd, thread-safe)
# ---------------------------------------------------------------------------


def sweep_expired() -> int:
    """Drop states idle for more than SESSION_TTL_SECONDS. Returns the count."""
    now = time.time()
    dropped = 0
    with _states_lock:
        for key in [k for k, s in _states.items() if now - s.updated_at > SESSION_TTL_SECONDS]:
            _states.pop(key, None)
            dropped += 1
    return dropped


def get_or_create(session_id: str) -> SessionDialogueState:
    """Fetch (or lazily create) the state for one session key. Every access
    sweeps expired neighbours — TTL expiry never needs a background job."""
    sweep_expired()
    with _states_lock:
        state = _states.get(session_id)
        if state is None:
            state = SessionDialogueState(session_id=session_id)
            _states[session_id] = state
        return state


def known_session(session_id: str) -> bool:
    """True when this process already holds a live state for the key.

    ``brain/app.py`` consults this BEFORE ``get_or_create``: a cache miss on a
    keyed session means the durable copy may exist in ``session_memory`` (a
    brain restart or another worker), so the caller hydrates from the business
    API before the turn runs. Keyless/one-off sessions never hit the database.
    """
    sweep_expired()
    with _states_lock:
        return session_id in _states


def snapshot_memory(state: SessionDialogueState) -> dict:
    """The durable picture of one session: stage + distilled facts (never raw
    utterances). This is the JSON body persisted into ``session_memory`` via
    the business API's internal interface (D-21)."""
    snap = state.memory.snapshot()
    return {
        "stage": state.stage,
        "facts": {
            "core_topic": snap["core_topic"],
            "key_facts": snap["key_facts"],
            "running_summary": snap["running_summary"],
            "has_real_concern": snap["has_real_concern"],
            # OV-P2 (Design 3.2): the parent's own literal fragment travels
            # with the durable facts, so the memory commit can backfill a
            # human 「核心困扰」 line instead of the internal enum.
            "core_issue": state.core_issue[:_CORE_ISSUE_MAX_CHARS],
            "slots": snap["slots"],
        },
    }


def restore_memory(state: SessionDialogueState, payload: dict) -> bool:
    """Hydrate a freshly created state from a ``session_memory`` payload
    (``snapshot_memory`` shape, tolerating partial/absent fields).

    Only trusted stage names are applied; counters (empathy/discovery steps)
    restart from zero — the stage prompt's progress line recomputes from the
    restored slots, and a session continuing mid-stage re-derives its next
    question from what is already filled. Returns True when anything applied.
    """
    if not isinstance(payload, dict):
        return False
    applied = False
    stage = payload.get("stage")
    if stage in STAGES and state.stage != stage:
        state.stage = stage
        applied = True
    facts = payload.get("facts")
    if isinstance(facts, dict):
        memory = state.memory
        topic = str(facts.get("core_topic") or "").strip()
        if topic and not memory.core_topic:
            memory.core_topic = topic[:CORE_TOPIC_MAX_CHARS]
            applied = True
        key_facts = facts.get("key_facts")
        if isinstance(key_facts, list):
            for fact in key_facts:
                if isinstance(fact, str) and fact.strip() and memory.add_fact(fact.strip()):
                    applied = True
        summary = str(facts.get("running_summary") or "").strip()
        if summary and not memory.running_summary:
            memory.running_summary = summary
            applied = True
        if facts.get("has_real_concern") is True and not memory.has_real_concern:
            memory.has_real_concern = True
            applied = True
        # OV-P2 (Design 3.2): the durable core-issue fragment comes back too
        # (fill-empty-only — a live session never has its own line overwritten
        # by the durable copy).
        core_issue = str(facts.get("core_issue") or "").strip()
        if core_issue and not state.core_issue:
            state.core_issue = core_issue[:_CORE_ISSUE_MAX_CHARS]
            applied = True
        slots = facts.get("slots")
        if isinstance(slots, dict):
            for key, value in slots.items():
                if key in SLOT_KEYS and isinstance(value, str) and value.strip():
                    current = getattr(state, key, "")
                    if not current:
                        setattr(state, key, value.strip()[:_SLOT_VALUE_MAX_CHARS])
                        state.memory.slots[key] = value.strip()[:_SLOT_VALUE_MAX_CHARS]
                        applied = True
        # A restored concern keeps the empathy lane from re-asking stage 0.
        if memory.has_real_concern and state.stage == STAGE_0:
            state.stage = STAGE_1
            applied = True
    return applied


def stage_of(session_id: str) -> str:
    return get_or_create(session_id).stage


def reset_session(session_id: str) -> None:
    with _states_lock:
        _states.pop(session_id, None)


def reset_all() -> None:
    """Test hook: wipe every session state (the store is process-local)."""
    with _states_lock:
        _states.clear()


# ---------------------------------------------------------------------------
# Turn bookkeeping
# ---------------------------------------------------------------------------


def note_invalid_turn(state: SessionDialogueState) -> None:
    """A guard clarify hit: never advances the stage (Spec 19 BE-1)."""
    with _states_lock:
        state.invalid_streak += 1
        state.updated_at = time.time()


def note_off_topic_turn(state: SessionDialogueState) -> None:
    """A guard off-topic hit: streak grows, stage stays untouched."""
    with _states_lock:
        state.off_topic_streak += 1
        state.updated_at = time.time()


def note_out_of_scope_turn(state: SessionDialogueState) -> None:
    """A guard won't-answer hit (Spec 19.1 BE-6): the refusal streak grows so
    the template pool rotates, and the stage stays untouched."""
    with _states_lock:
        state.out_of_scope_streak += 1
        state.updated_at = time.time()


def record_user_turn(state: SessionDialogueState, text: str) -> None:
    """Silently extract slots + Layer-2 rule facts from a valid parent turn
    (regex only, no LLM).

    Runs BEFORE the turn is answered so already-filled slots are skipped when
    the stage prompt picks its next question. Slot values are short fragments
    (theme/method names), never a full utterance transcript. Wave 15.2 also
    detects the topic subject (child / family_relation / self_emotion) here,
    which re-routes the dynamic discovery order; once set, the subject is
    never re-detected (「孩子」 mentioned once anchors the whole session).

    Wave 16: the same pass feeds the Layer-2 working memory (rule facts +
    concern flag + slot mirror), and a real concern stated while the machine
    is still in the natural-opening lane promotes it to the empathy stage so
    THIS very turn is already answered empathically.
    """
    cleaned = (text or "").strip()
    if not cleaned:
        return
    with _states_lock:
        if not state.topic_subject:
            subject = detect_topic_subject(cleaned)
            if subject:
                state.topic_subject = subject
                # A rule-level main line anchors Layer 3 retrieval even when
                # the background LLM refresh never lands.
                if not state.memory.core_topic:
                    state.memory.core_topic = _TOPIC_CORE_LABELS.get(subject, "")
        # The child-age slot only exists on the child path. On the family /
        # self paths a bare 「N个月」 is a relationship duration (「冷战快两个
        # 月了」), not a child age — mining it there wrote 「孩子年龄:两个月」
        # into the profile and the advice invented a baby out of nowhere.
        child_context = state.topic_subject == TOPIC_CHILD
        observe_user_turn(state.memory, cleaned, child_context=child_context)
        # The core issue is the session's main line: only a turn that really
        # stated a concern may set it, so a light-chat opener (「你好？」) never
        # becomes the 「核心困扰」 the empathy stage anchors on. OV-P2 (Design
        # 3.2): the stored value is a clean LITERAL fragment of the parent's
        # own words — never the internal enum, never a fabricated phrase — so
        # the memory commit can evidence-check it against the parent lines.
        if (not state.core_issue and len(cleaned) >= MIN_CORE_ISSUE_CHARS
                and state.memory.has_real_concern):
            state.core_issue = _extract_core_issue_fragment(cleaned)
        # The relation_context slot only exists on the general-family paths;
        # extracting it there too would pollute a child-path profile with an
        # unrelated 「关系背景」 line.
        if (not state.relation_context
                and state.topic_subject in (TOPIC_FAMILY_RELATION, TOPIC_SELF_EMOTION)):
            hit = _RELATION_CONTEXT_RE.search(cleaned)
            if hit:
                state.relation_context = cleaned[hit.start():hit.start() + _SLOT_VALUE_MAX_CHARS].strip()
        if child_context and not state.child_age:
            hit = _AGE_RE.search(cleaned)
            if hit:
                state.child_age = hit.group(0).strip()[:_SLOT_VALUE_MAX_CHARS]
        if not state.caregiver_role:
            role = _match_role(cleaned)
            if role:
                state.caregiver_role = role
        if not state.tried_methods:
            hit = _METHOD_RE.search(cleaned)
            if hit:
                start = max(0, hit.start())
                state.tried_methods = cleaned[start:start + _SLOT_VALUE_MAX_CHARS].strip()
        if not state.parent_readiness:
            if _HELPLESS_RE.search(cleaned):
                state.parent_readiness = READINESS_HELPLESS
            elif _HAS_IDEAS_RE.search(cleaned):
                state.parent_readiness = READINESS_HAS_IDEAS
        sync_slots(state.memory, state)
        if state.stage == STAGE_0 and state.memory.has_real_concern:
            # Smooth lane switch: the concern is answered as an empathy turn
            # right away (the advance pass below counts it in that budget).
            state.stage = STAGE_1
        state.updated_at = time.time()


def _match_role(text: str) -> str:
    """Explicit self-identification wins (「我是奶奶」); bare role words only
    count when the sentence says the speaker takes care of the child."""
    for needle, role in _ROLE_PATTERNS:
        if needle in text:
            if _I_AM_RE.search(text) or needle in ("妈妈", "媽媽", "爸爸", "奶奶", "外婆", "爷爷", "外公"):
                return role
            break
    return ""


# Polite / opening fillers stripped from the head of the core-issue fragment
# (Design 3.2: 去掉礼貌开头，保持家长原话连续字面子串). Each entry is only
# stripped at the very START, repeatedly, so spoken content is never cut —
# and nothing with real content (timeframes like 最近, subjects like 老师)
# is on the list.
_CORE_ISSUE_OPENERS: tuple[str, ...] = (
    "我们家", "我家", "俺家", "我们", "就是说", "就是", "说起来", "说实话",
    "你好", "您好", "唉", "哎", "哎呀", "诶", "欸", "嗯", "哦", "噢",
)


def _extract_core_issue_fragment(cleaned: str) -> str:
    """A short LITERAL fragment of the parent's own words for ``core_issue``.

    Spoken punctuation splits the turn into clauses; the LAST clause of real
    substance wins — that is where a parent lands the actual worry
    (「…到了睡觉时间就是不肯自己睡」). A short emotion tail (「快愁死了」)
    is not the worry itself, so the fragment extends backwards over the
    separator until it carries enough words — always as ONE contiguous
    substring of the input, never fabricated, polite/opening fillers stripped
    from the head only, capped at _CORE_ISSUE_MAX_CHARS.
    """
    clauses = [
        part.strip()
        for part in re.split(r"[，。！？；、,\.!\?;~～\n]", cleaned)
        if part.strip()
    ]
    if not clauses:
        return ""
    # Extend backwards while the tail is a short emotion burst, never past
    # the first clause.
    count = 1
    while len("".join(clauses[-count:])) < _CORE_ISSUE_MIN_FRAGMENT_CHARS and count < len(clauses):
        count += 1
    selected = clauses[-count:]
    start = cleaned.find(selected[0])
    end = cleaned.find(selected[-1], start) + len(selected[-1])
    fragment = _strip_core_issue_openers(cleaned[start:end])
    if len(fragment) < MIN_CORE_ISSUE_CHARS or _is_core_issue_filler(fragment):
        return ""
    return fragment[:_CORE_ISSUE_MAX_CHARS].strip()


# A fragment whose han characters are ALL conversational fillers carries no
# worry (「哈哈哈」「嗯嗯」) — refused rather than stored.
_CORE_ISSUE_FILLER_CHARS = frozenset("嗯唔哦噢喔哎唉呀啦咯嘞喽哈嘿诶欸嗷呗嘛呃啊")

# The tail clause alone must carry at least this many chars before it counts
# as the worry instead of an emotion burst.
_CORE_ISSUE_MIN_FRAGMENT_CHARS = 8


def _is_core_issue_filler(fragment: str) -> bool:
    han = [ch for ch in fragment if re.match(r"[一-鿿]", ch)]
    return bool(han) and all(ch in _CORE_ISSUE_FILLER_CHARS for ch in han)


def _strip_core_issue_openers(text: str) -> str:
    """Repeatedly drop polite/opening fillers from the head only."""
    stripped = (text or "").strip()
    changed = True
    while changed:
        changed = False
        for opener in _CORE_ISSUE_OPENERS:
            if stripped.startswith(opener) and len(stripped) > len(opener) + MIN_CORE_ISSUE_CHARS:
                stripped = stripped[len(opener):].strip()
                changed = True
                break
    return stripped


def apply_prior_issue_snapshot(state: SessionDialogueState) -> int:
    """OV-P2 (Design 4.3, T-4): merge the stashed OLD-issue slots into the
    live state on the turn the parent CONFIRMED the same problem again.

    Fill-empty-only on the four issue slots (core_issue / topic_subject /
    tried_methods / parent_readiness); the identity slots are already live
    from the cold start and are never touched here. An internal enum that is
    not one of the three known subjects is refused, so a leaked value can
    never re-enter the state. Returns how many slots were applied.
    """
    snapshot = state.prior_issue_snapshot or {}
    if not snapshot:
        return 0
    known_subjects = (TOPIC_CHILD, TOPIC_FAMILY_RELATION, TOPIC_SELF_EMOTION)
    applied = 0
    with _states_lock:
        for key in ("core_issue", "topic_subject", "tried_methods", "parent_readiness"):
            value = str(snapshot.get(key) or "").strip()
            if not value:
                continue
            if key == "topic_subject" and value not in known_subjects:
                continue
            if str(getattr(state, key, "") or "").strip():
                continue
            setattr(state, key, value[:_SLOT_VALUE_MAX_CHARS])
            applied += 1
        if applied:
            state.updated_at = time.time()
            sync_slots(state.memory, state)
    return applied


def pending_question(state: SessionDialogueState) -> str:
    """The slot the current stage would ask about next ('' outside stage 2/3).

    Stage 2 walks the DYNAMIC slot order (Wave 15.2, per topic_subject)
    skipping filled slots; stage 3 pends the caregiver role only when it is
    still unknown AND the topic is the child path (general-family paths skip
    the stage whole).
    """
    if state.stage == STAGE_2:
        for slot in slots_for(state):
            if not slot_filled(state, slot):
                return slot
        return ""
    if state.stage == STAGE_3 and not state.caregiver_role and state.topic_subject != TOPIC_FAMILY_RELATION and state.topic_subject != TOPIC_SELF_EMOTION:
        return "caregiver_role"
    return ""


def advance(state: SessionDialogueState) -> str:
    """Advance the machine after the CURRENT-stage reply finished (Spec 19:
    the reply is generated under the current stage, then the state moves —
    so 「共情一句」 really means the probing starts on turn 2).

    Returns the stage the NEXT turn will be answered under.
    """
    with _states_lock:
        state.updated_at = time.time()
        if state.stage == STAGE_0:
            # Natural-opening turn with no stated concern: the session simply
            # stays in the light-chat lane. Nothing is consumed — a real
            # worry on a later turn still gets its full empathy turn
            # (the promotion itself happens in record_user_turn).
            return state.stage
        if state.stage == STAGE_1:
            state.empathy_turns += 1
            if state.empathy_turns >= EMPATHY_TURNS_REQUIRED:
                state.stage = STAGE_2
        elif state.stage == STAGE_2:
            state.discovery_step += 1
            slots = slots_for(state)
            if state.filled_slots() >= len(slots) or state.discovery_step >= DISCOVERY_MAX_QUESTIONS:
                # Wave 15.2: the general-family paths skip the caregiver
                # confirmation entirely (asking who takes care of the child
                # when the matter is a partner or one's own burnout would be
                # jarring); the child path confirms unless the role is known.
                if (state.caregiver_role
                        or state.topic_subject in (TOPIC_FAMILY_RELATION, TOPIC_SELF_EMOTION)):
                    state.stage = STAGE_4
                else:
                    state.stage = STAGE_3
        elif state.stage == STAGE_3:
            if (state.caregiver_role
                    or state.topic_subject in (TOPIC_FAMILY_RELATION, TOPIC_SELF_EMOTION)):
                # Role already known / non-child topic -> identity confirmation
                # is skipped whole.
                state.stage = STAGE_4
            else:
                state.identity_turns += 1
                if state.identity_turns >= IDENTITY_TURNS_REQUIRED:
                    state.stage = STAGE_4
        # STAGE_4 stays (follow-up questions keep flowing).
        return state.stage


# ---------------------------------------------------------------------------
# Profile rendering (structured picture for the system prompt — never logged)
# ---------------------------------------------------------------------------


def render_profile_block(state: SessionDialogueState) -> str:
    """Structured profile text injected into the system prompt. Slots the
    parent has not given yet are simply absent; stage line names what is still
    being collected so the model never re-asks a filled slot."""
    lines: list[str] = []
    if state.topic_subject:
        lines.append("话题对象:" + _TOPIC_SUBJECT_LABELS.get(state.topic_subject, state.topic_subject)
                     + "(只围绕这个对象回应,绝不引入对方没提过的人)")
    if state.core_issue:
        lines.append(f"核心困扰:{state.core_issue}")
    if state.child_age:
        lines.append(f"孩子年龄:{state.child_age}")
    if state.relation_context:
        lines.append(f"关系背景:{state.relation_context}")
    if state.tried_methods:
        lines.append(f"已试过的方法:{state.tried_methods}")
    if state.parent_readiness:
        lines.append(f"对方状态:{state.parent_readiness}")
    if state.caregiver_role:
        lines.append(f"照顾人身份:{state.caregiver_role}")
    if not lines:
        lines.append("核心困扰:(对方还没说到,先听对方讲,绝不猜测话题对象)")
    stage_line = _stage_progress_line(state)
    lines.append(stage_line)
    return "【家庭画像】\n" + "\n".join(lines)


_TOPIC_SUBJECT_LABELS = {
    TOPIC_CHILD: "孩子",
    TOPIC_FAMILY_RELATION: "家人关系(伴侣/长辈等)",
    TOPIC_SELF_EMOTION: "自身情绪压力",
}

# Human labels per slot; the relation_context wording follows the topic so a
# partner conflict asks「和哪位家人」, a burnout asks「哪方面带来的」.
_DISCOVERY_SLOT_LABELS: dict[str, str] = {
    "child_age": "孩子年龄",
    "tried_methods": "以前试过什么方法",
    "parent_readiness": "现在是有思路还是束手无策",
    "relation_context": "这件事主要和谁有关、大概持续多久",
    "topic_confirm": "这件事主要是关于谁、大概持续多久",
}


def _stage_progress_line(state: SessionDialogueState) -> str:
    if state.stage == STAGE_0:
        return ("当前阶段:自然开场(像老朋友一样轻松聊,顺着对方刚说的内容接话;"
                "对方没说困扰就绝不脑补问题、绝不预设孩子、绝不推进到心事咨询)")
    if state.stage == STAGE_1:
        return (f"当前阶段:情绪承接(第 {state.empathy_turns}/{EMPATHY_TURNS_REQUIRED} 轮,"
                "本轮只顺着对方已说出口的内容共情和引导倾诉,绝不猜测没提过的人和事,不给任何建议)")
    if state.stage == STAGE_2:
        remaining = [slot for slot in slots_for(state) if not slot_filled(state, slot)]
        asked = state.discovery_step
        if remaining and asked < DISCOVERY_MAX_QUESTIONS:
            # One source of truth: the stage line and the memory block carry
            # the same topic-aware direction label.
            label = pending_direction_label(state)
            return (f"当前阶段:信息摸底(已问 {asked}/{DISCOVERY_MAX_QUESTIONS} 轮;"
                    f"本轮先接住对方刚说的内容,再顺着自然了解这 1 个方向:{label};"
                    "已聊过的信息不要再问)")
        return "当前阶段:信息摸底收尾(信息够了就自然过渡,不再追问)"
    if state.stage == STAGE_3:
        if state.caregiver_role:
            return "当前阶段:身份已知(画像里已有照顾人身份,直接进入解答,不再确认身份)"
        return "当前阶段:身份确认(本轮先顺着对方的话接一句,再温和了解平时主要谁在操心、陪伴)"
    return "当前阶段:专业解答(结合画像给 1 个马上能做的小动作,结尾轻追问)"


# Per-stage fallback direction used when no discovery slot is pending (the
# memory-guidance block renders it as 「还想自然了解的方向」).
_STAGE_DIRECTION_DEFAULTS: dict[str, str] = {
    STAGE_0: "",
    STAGE_1: "对方更多的感受和细节",
    STAGE_4: "对方最新一次尝试之后的变化",
}

# Rule-level main line per detected topic subject (Layer-2/3 anchor before
# the background LLM ever runs).
_TOPIC_CORE_LABELS: dict[str, str] = {
    TOPIC_CHILD: "孩子的事",
    TOPIC_FAMILY_RELATION: "家人关系的事",
    TOPIC_SELF_EMOTION: "自己的情绪压力",
}


def pending_direction_label(state: SessionDialogueState) -> str:
    """The ONE direction the current stage would naturally explore ('' = none,
    pure listening). Soft-guidance only: the prompt presents it as a
    reference, never as a verbatim questionnaire line."""
    slot = pending_question(state)
    if slot == "caregiver_role":
        return "平时主要谁在操心、陪伴"
    if slot:
        # Topic-aware wording: the same slot reads differently on the child,
        # general-family and self-emotion paths (Wave 15.2 nuance kept under
        # the soft-guidance contract).
        if slot == "relation_context":
            if state.topic_subject == TOPIC_SELF_EMOTION:
                return "这种状态主要来自哪方面、大概持续多久"
            if state.topic_subject == TOPIC_FAMILY_RELATION:
                return "这件事主要和家里哪位有关、大概持续多久"
            return _DISCOVERY_SLOT_LABELS.get(slot, "")
        if slot == "tried_methods":
            if state.topic_subject == TOPIC_FAMILY_RELATION:
                return "你们之前是怎么沟通处理的"
            if state.topic_subject == TOPIC_SELF_EMOTION:
                return "这段时间你平时怎么调节、会跟谁倾诉"
            return _DISCOVERY_SLOT_LABELS.get(slot, "")
        return _DISCOVERY_SLOT_LABELS.get(slot, "")
    return _STAGE_DIRECTION_DEFAULTS.get(state.stage, "")
