"""Four-stage consultation state machine for the Dr Minna brain (Spec 19 / Wave 15 BE-2).

One ``SessionDialogueState`` per ``X-Minna-Session-ID``, kept in a process-local
dict with a 30-minute idle TTL (lazy sweep on every access — states are cache,
not records; a process restart losing them is acceptable by design).

Stages (strict order, one stage per turn — the turn is answered under the
CURRENT stage prompt, then advanced):

1. ``stage_1_empathy``   — exactly 3 valid empathy turns before any probing.
   Even if the parent demands advice on turn 1, the reply stays empathic.
2. ``stage_2_discovery`` — at most one question per turn, fixed slot order
   (child_age -> tried_methods -> parent_readiness), slots silently filled on
   earlier turns are skipped; 3 slots filled or 3 questions asked -> next stage.
3. ``stage_3_identity``  — gentle caregiver-role confirmation; skipped entirely
   when the role was already picked up from earlier turns.
4. ``stage_4_advice``    — plain-language tailored advice; the stage persists
   so follow-up questions keep flowing.

Slot extraction is rule/regex only (zero extra LMM calls) and stores slot
values + counters only — never the parent's raw utterance. Guards feed the
``invalid_streak`` / ``off_topic_streak`` counters; guard-verdict turns never
reach this module's advance path.

Thread safety: brain turns may arrive concurrently; ``_states`` access is
guarded by a module lock and per-state counters are mutated only through the
module functions (``record_user_turn`` / ``advance`` / ``note_*``).
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field

STAGE_1 = "stage_1_empathy"
STAGE_2 = "stage_2_discovery"
STAGE_3 = "stage_3_identity"
STAGE_4 = "stage_4_advice"

STAGES: tuple[str, ...] = (STAGE_1, STAGE_2, STAGE_3, STAGE_4)

SESSION_TTL_SECONDS = 30 * 60          # idle expiry (lazy sweep)
EMPATHY_TURNS_REQUIRED = 3             # strict: 3 empathy turns before probing
DISCOVERY_MAX_QUESTIONS = 3            # 3 slots -> at most 3 questions
IDENTITY_TURNS_REQUIRED = 1            # one gentle confirmation when not skipped
MIN_CORE_ISSUE_CHARS = 2               # a theme fragment shorter than this is noise

# Fixed discovery order (Spec 19 BE-2).
DISCOVERY_SLOTS: tuple[str, ...] = ("child_age", "tried_methods", "parent_readiness")

READINESS_HAS_IDEAS = "有思路"
READINESS_HELPLESS = "束手无策"

_CORE_ISSUE_MAX_CHARS = 20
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
                        r"骂过|罵過|奖励|獎勵|绘本|繪本|冷处理|冷處理|讲绘本|講繪本")
_HAS_IDEAS_RE = re.compile(r"有思路|有想法|有方向|有头绪|有頭緒|有点思路|有些想法")
_HELPLESS_RE = re.compile(r"束手无策|束手無策|没辙|沒轍|没头绪|沒頭緒|不知道怎么办|"
                          r"不知道怎麼辦|唔知點算|完全没办法|完全沒辦法|毫无办法")

_states_lock = threading.Lock()
_states: dict[str, "SessionDialogueState"] = {}


@dataclass
class SessionDialogueState:
    """Per-session consultation state. Slots + counters only, no raw utterances."""

    session_id: str
    stage: str = STAGE_1
    core_issue: str = ""          # short topic fragment (<= 20 chars)
    child_age: str = ""           # e.g. 「三岁」
    tried_methods: str = ""
    parent_readiness: str = ""    # READINESS_HAS_IDEAS | READINESS_HELPLESS | ''
    caregiver_role: str = ""      # 妈妈/爸爸/爷爷/奶奶/外公/外婆/...
    empathy_turns: int = 0
    discovery_step: int = 0       # questions asked inside stage 2
    identity_turns: int = 0       # confirmation turns inside stage 3
    off_topic_streak: int = 0
    out_of_scope_streak: int = 0  # won't-answer refusals (Spec 19.1 BE-6)
    invalid_streak: int = 0
    updated_at: float = field(default_factory=time.time)

    def filled_slots(self) -> int:
        return sum(1 for slot in DISCOVERY_SLOTS if getattr(self, slot))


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
    """Silently extract slots from a valid parent turn (regex only, no LLM).

    Runs BEFORE the turn is answered so already-filled slots are skipped when
    the stage prompt picks its next question. Slot values are short fragments
    (theme/method names), never a full utterance transcript.
    """
    cleaned = (text or "").strip()
    if not cleaned:
        return
    with _states_lock:
        if not state.core_issue and len(cleaned) >= MIN_CORE_ISSUE_CHARS:
            state.core_issue = cleaned[:_CORE_ISSUE_MAX_CHARS]
        if not state.child_age:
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


def pending_question(state: SessionDialogueState) -> str:
    """The slot the current stage would ask about next ('' outside stage 2/3).

    Stage 2 walks the fixed slot order skipping filled slots; stage 3 pends the
    caregiver role only when it is still unknown (otherwise it is skipped).
    """
    if state.stage == STAGE_2:
        for slot in DISCOVERY_SLOTS:
            if not getattr(state, slot):
                return slot
        return ""
    if state.stage == STAGE_3 and not state.caregiver_role:
        return "caregiver_role"
    return ""


def advance(state: SessionDialogueState) -> str:
    """Advance the machine after the CURRENT-stage reply finished (Spec 19:
    the reply is generated under the current stage, then the state moves —
    so 「3 empathy turns」 really means the probing starts on turn 4).

    Returns the stage the NEXT turn will be answered under.
    """
    with _states_lock:
        state.updated_at = time.time()
        if state.stage == STAGE_1:
            state.empathy_turns += 1
            if state.empathy_turns >= EMPATHY_TURNS_REQUIRED:
                state.stage = STAGE_2
        elif state.stage == STAGE_2:
            state.discovery_step += 1
            if state.filled_slots() >= len(DISCOVERY_SLOTS) or state.discovery_step >= DISCOVERY_MAX_QUESTIONS:
                state.stage = STAGE_4 if state.caregiver_role else STAGE_3
        elif state.stage == STAGE_3:
            if state.caregiver_role:
                # Role already known -> identity confirmation is skipped whole.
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
    if state.core_issue:
        lines.append(f"核心困扰:{state.core_issue}")
    if state.child_age:
        lines.append(f"孩子年龄:{state.child_age}")
    if state.tried_methods:
        lines.append(f"已试过的方法:{state.tried_methods}")
    if state.parent_readiness:
        lines.append(f"家长状态:{state.parent_readiness}")
    if state.caregiver_role:
        lines.append(f"照顾人身份:{state.caregiver_role}")
    if not lines:
        lines.append("核心困扰:(家长还没说到,先听家长讲)")
    stage_line = _stage_progress_line(state)
    lines.append(stage_line)
    return "【家庭画像】\n" + "\n".join(lines)


def _stage_progress_line(state: SessionDialogueState) -> str:
    if state.stage == STAGE_1:
        return (f"当前阶段:情绪承接(第 {state.empathy_turns}/{EMPATHY_TURNS_REQUIRED} 轮,"
                "本轮只共情和引导倾诉,不给任何建议)")
    if state.stage == STAGE_2:
        remaining = [slot for slot in DISCOVERY_SLOTS if not getattr(state, slot)]
        asked = state.discovery_step
        if remaining and asked < DISCOVERY_MAX_QUESTIONS:
            labels = {
                "child_age": "孩子年龄",
                "tried_methods": "以前试过什么方法",
                "parent_readiness": "现在是有思路还是束手无策",
            }
            return (f"当前阶段:信息摸底(已问 {asked}/{DISCOVERY_MAX_QUESTIONS} 轮;"
                    f"本轮只问 1 个问题:{labels[remaining[0]]};"
                    "已填过的信息不要再问)")
        return "当前阶段:信息摸底收尾(信息够了就自然过渡,不再追问)"
    if state.stage == STAGE_3:
        if state.caregiver_role:
            return "当前阶段:身份已知(画像里已有照顾人身份,直接进入解答,不再确认身份)"
        return "当前阶段:身份确认(本轮温和确认平时主要谁在带孩子,只问这 1 个问题)"
    return "当前阶段:专业解答(结合画像给 1 个马上能做的小动作,结尾轻追问)"
