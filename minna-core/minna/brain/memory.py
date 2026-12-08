"""Layer-2 session working memory for the Dr Minna brain (Wave 16).

Three-layer conversation memory (LangGraph / Mem0-style):

- Layer 1 — raw recent window: the sliding window in ``brain/app.py`` (last
  8 turns of verbatim dialogue). Not owned here.
- Layer 2 — THIS module: one ``WorkingMemory`` per session, mounted on the
  state-machine's ``SessionDialogueState``. It rolls forward two ways:
    * a synchronous rule pass (``observe_user_turn``) — regex/wordlist level,
      zero latency, so the very first turn already carries high-confidence
      facts (「6岁」「厌食」) and the real-concern flag;
    * a background LLM pass (``schedule_working_memory_update``) fired
      AFTER the answer is out (``asyncio.create_task`` fire-and-forget) with
      the light extraction model (``MEMORY_LLM_MODEL``, default
      ``qwen-turbo``), merging a JSON delta into the memory. Zero first-token
      latency: the reply never waits for it.
- Layer 3 — retrieval anchoring: ``knowledge.build_retrieval_query`` leads
  the search with ``core_topic`` + ``key_facts`` (the session's main line)
  and trails the current follow-up, so a bare 「我」/「束手无策」 turn can
  never again search the library on its own.

Hard redlines:
- The background update NEVER breaks the answer path: every failure is
  swallowed, nothing raises, nothing is awaited by the request handler.
- No parent utterance is ever logged anywhere in this module (it has no
  logging at all).
- ``MINNA_MEMORY_UPDATE=0|false`` is the ops kill switch for the background
  updater (and the deterministic test hook).
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Tunables
# ---------------------------------------------------------------------------

KEY_FACTS_MAX = 8          # atomic facts carried per session
FACT_MAX_CHARS = 40        # one atomic fact stays short
CORE_TOPIC_MAX_CHARS = 40
SUMMARY_MAX_CHARS = 180    # rolling summary budget (spec: <= 180 chars)
SLOT_VALUE_MAX_CHARS = 30

MEMORY_DEFAULT_MODEL = "qwen-turbo"
MEMORY_TEMPERATURE = 0.1
MEMORY_MAX_TOKENS = 220
MEMORY_LLM_TIMEOUT_S = 8.0

# Slot names tracked in the working memory (mirrors the state-machine slots).
SLOT_TOPIC_SUBJECT = "topic_subject"
SLOT_CHILD_AGE = "child_age"
SLOT_RELATION_CONTEXT = "relation_context"
SLOT_TRIED_METHODS = "tried_methods"
SLOT_PARENT_READINESS = "parent_readiness"
SLOT_CAREGIVER_ROLE = "caregiver_role"

SLOT_KEYS: tuple[str, ...] = (
    SLOT_TOPIC_SUBJECT,
    SLOT_CHILD_AGE,
    SLOT_RELATION_CONTEXT,
    SLOT_TRIED_METHODS,
    SLOT_PARENT_READINESS,
    SLOT_CAREGIVER_ROLE,
)

# The background updater is enabled by default; MINNA_MEMORY_UPDATE=0|false
# turns it off (ops kill switch + deterministic tests).
def memory_update_enabled() -> bool:
    return os.environ.get("MINNA_MEMORY_UPDATE", "1").strip().lower() not in ("0", "false", "off", "no")


def memory_model_name() -> str:
    """Light extraction model: MEMORY_LLM_MODEL wins, then LLM_MODEL, then qwen-turbo."""
    return os.environ.get("MEMORY_LLM_MODEL") or os.environ.get("LLM_MODEL") or MEMORY_DEFAULT_MODEL


# ---------------------------------------------------------------------------
# Synchronous rule extraction (zero latency, cold-start / first-turn fill)
# ---------------------------------------------------------------------------

_AGE_RE = re.compile(
    r"(?:[0-9０-９]|[零一二两三四五六七八九十]{1,3})\s*(?:岁半|歲半|周岁|週歲|周歲|岁|歲)|"
    r"(?:[0-9０-９]+|[零一二两三四五六七八九十]{1,3})\s*(?:个月|個月)|"
    r"刚出生|剛出生|新生儿|新生兒"
)
_EATING_RE = re.compile(
    r"厌食|厭食|挑食|偏食|不爱吃饭|不愛吃飯|唔肯食飯|不肯吃饭|不肯食飯|追着喂|追著餵|"
    r"只吃|只肯吃|爱吃|愛吃|零食|肯德基|炸鸡|炸雞|薯条|薯條|汉堡|漢堡|快餐|"
    r"胃口|飯量|饭量"
)
_METHOD_RE = re.compile(
    r"讲道理|講道理|冷处理|冷處理|吼过|吼過|骂过|罵過|罚过|罰過|打过|打過|"
    r"奖励|獎勵|绘本|繪本|谈条件|談條件|讲条件|講條件|协商|協商|"
    r"沟通|溝通|倾诉|傾訴|调节|調節"
)
_READINESS_RE = re.compile(
    r"束手无策|束手無策|没辙|沒轍|没头绪|沒頭緒|唔知點算|"
    r"不知道怎么办|不知道怎麼辦|毫无办法|毫無辦法"
)

# Distress / real-concern cues: hitting one means the session leaves the
# natural-opening lane and moves to empathy (the promotion itself lives in
# the state machine's record_user_turn).
CONCERN_SIGNAL_RE = re.compile(
    r"孩子|子女|儿子|兒子|女儿|女兒|娃|宝宝|寶寶|小孩|小朋友|細路|细路|"
    r"上学|上學|返學|作业|作業|功課|幼儿园|幼兒園|叛逆|青春期|"
    r"老公|老婆|妻子|太太|丈夫|婆婆|公公|奶奶|外婆|爷爷|外公|家人|吵架|嗌交|冷战|冷戰|"
    r"焦虑|焦慮|压力|壓力|崩溃|崩潰|失眠|抑郁|抑鬱|烦|煩|心累|内耗|难受|難受|委屈|难过|難過|"
    r"厌食|厭食|挑食|不爱吃饭|不愛吃飯|发脾气|發脾氣|哭闹|哭鬧|不听话|不聽話|"
    r"沉迷|撒谎|說謊|打架|厌学|厭學|拒学|拒學|"
    r"怎么办|怎麼辦|點算|心事|愁|困扰|困擾|撑不住|撐不住"
)


# Fact prefix for the child age. Facts starting with this are refused on the
# non-child paths (see ``WorkingMemory.add_fact``) so a relationship duration
# can never masquerade as a child.
CHILD_AGE_FACT_PREFIX = "孩子年龄:"

# Topic subjects (mirrors the state machine constants without importing it,
# so ``memory`` stays the lower layer of the two).
SUBJECT_CHILD = "child"


def extract_rule_facts(text: str, child_context: bool = True) -> list[str]:
    """High-confidence atomic facts from one utterance (regex only, no LLM).

    Each fact is a short spoken fragment (「孩子年龄:6岁」/「饮食:只吃肯德基炸鸡薯条」),
    never the raw full sentence. Anything uncertain is simply skipped — the
    background LLM pass refines the picture later.

    ``child_context=False`` marks the general-family / self-emotion paths,
    where a bare 「N个月」 is a relationship duration (「冷战快两个月了」) and
    never a child age: mining it as 「孩子年龄」 planted an invented baby into
    the profile and pulled the advice onto a child the caller never had.
    """
    cleaned = (text or "").strip()
    facts: list[str] = []
    if not cleaned:
        return facts
    if child_context:
        age = _AGE_RE.search(cleaned)
        if age:
            facts.append(CHILD_AGE_FACT_PREFIX + age.group(0).strip()[:20])
    eating = _EATING_RE.search(cleaned)
    if eating:
        start = max(0, eating.start() - 6)
        facts.append("饮食:" + cleaned[start:eating.end() + 12].strip()[:FACT_MAX_CHARS])
    method = _METHOD_RE.search(cleaned)
    if method:
        start = max(0, method.start() - 4)
        facts.append("试过:" + cleaned[start:method.end() + 12].strip()[:FACT_MAX_CHARS])
    if _READINESS_RE.search(cleaned):
        facts.append("家长状态:觉得束手无策")
    return facts


# ---------------------------------------------------------------------------
# WorkingMemory
# ---------------------------------------------------------------------------


@dataclass
class WorkingMemory:
    """Layer-2 rolling picture of one session (facts only, no raw transcripts).

    ``core_topic`` is the session's main line (「孩子厌食，只肯吃炸鸡」),
    ``key_facts`` are atomic facts the reply and the retrieval anchor lean on,
    ``running_summary`` is the <= 180-char rolling digest, and ``slots``
    mirrors the state-machine slot values so the memory block and the stage
    prompt never disagree.
    """

    core_topic: str = ""
    key_facts: list[str] = field(default_factory=list)
    running_summary: str = ""
    has_real_concern: bool = False
    slots: dict[str, str] = field(default_factory=dict)
    # Guards concurrent background merges (the merges themselves are tiny).
    # Reentrant on purpose: merge_llm holds it while delegating to add_fact,
    # so a plain Lock would self-deadlock the refresh task.
    lock: threading.RLock = field(default_factory=threading.RLock, repr=False, compare=False)

    def add_fact(self, fact: str) -> bool:
        """Append one atomic fact (dedupe, cap length, cap count). Returns
        True when the fact was new."""
        fact = (fact or "").strip()[:FACT_MAX_CHARS]
        if not fact:
            return False
        with self.lock:
            subject = str(self.slots.get(SLOT_TOPIC_SUBJECT, "") or "").strip()
            if (fact.startswith(CHILD_AGE_FACT_PREFIX)
                    and subject and subject != SUBJECT_CHILD):
                # Containment for the background LLM delta too: a couple- or
                # self-focused session never grows a child-age fact, even when
                # the extractor invents one from a relationship duration.
                return False
            if fact in self.key_facts:
                return False
            if len(self.key_facts) >= KEY_FACTS_MAX:
                # Drop the oldest fact: the newest picture wins.
                self.key_facts.pop(0)
            self.key_facts.append(fact)
            return True

    def missing_slots(self) -> list[str]:
        """Slot names still unknown, in the canonical tracking order."""
        with self.lock:
            return [key for key in SLOT_KEYS if not self.slots.get(key)]

    def anchor_text(self, max_chars: int = 120) -> str:
        """Retrieval anchor: main line first, then the strongest facts."""
        with self.lock:
            parts = [self.core_topic.strip()] + [f.strip() for f in self.key_facts]
        text = " ".join(p for p in parts if p)
        return text[:max_chars]

    def merge_llm(self, payload: object) -> bool:
        """Merge one JSON delta from the background extraction LLM.

        Conservative by design: unknown fields are ignored, ``has_real_concern``
        can only flip to True (the session never forgets a stated concern),
        and every value is length-capped. Returns True when anything merged.
        """
        if not isinstance(payload, dict):
            return False
        merged = False
        with self.lock:
            topic = str(payload.get("core_topic") or "").strip()
            if topic:
                self.core_topic = topic[:CORE_TOPIC_MAX_CHARS]
                merged = True
            facts = payload.get("key_facts")
            if isinstance(facts, list):
                for fact in facts:
                    if isinstance(fact, str) and fact.strip():
                        merged = self.add_fact(fact.strip()) or merged
            summary = str(payload.get("running_summary") or "").strip()
            if summary:
                self.running_summary = summary[:SUMMARY_MAX_CHARS]
                merged = True
            if payload.get("has_real_concern") is True and not self.has_real_concern:
                self.has_real_concern = True
                merged = True
            slots = payload.get("slots")
            if isinstance(slots, dict):
                for key, value in slots.items():
                    if key in SLOT_KEYS and isinstance(value, str) and value.strip():
                        self.slots[key] = value.strip()[:SLOT_VALUE_MAX_CHARS]
                        merged = True
        return merged

    def snapshot(self) -> dict:
        """JSON-safe copy fed back to the extraction LLM as prior context."""
        with self.lock:
            return {
                "core_topic": self.core_topic,
                "key_facts": list(self.key_facts),
                "running_summary": self.running_summary,
                "has_real_concern": self.has_real_concern,
                "slots": dict(self.slots),
            }


def observe_user_turn(
    memory: WorkingMemory | None, text: str, child_context: bool = True
) -> bool:
    """Synchronous zero-latency pass over one parent turn.

    High-confidence signals enter ``key_facts`` immediately (the background
    LLM refines them later); a distress/concern cue raises the real-concern
    flag. ``child_context=False`` (general-family / self-emotion sessions)
    skips the child-age fact. Returns the flag value after the turn.
    """
    if memory is None:
        return False
    cleaned = (text or "").strip()
    if not cleaned:
        return memory.has_real_concern
    for fact in extract_rule_facts(cleaned, child_context=child_context):
        memory.add_fact(fact)
    if CONCERN_SIGNAL_RE.search(cleaned):
        memory.has_real_concern = True
    return memory.has_real_concern


def sync_slots(memory: WorkingMemory | None, state: object) -> None:
    """Mirror the state machine's slot values into the working memory so the
    memory block can never disagree with the stage prompt. Read-only on the
    state (``getattr``), so this module never imports the state machine."""
    if memory is None:
        return
    with memory.lock:
        for key in SLOT_KEYS:
            value = str(getattr(state, key, "") or "").strip()
            if value:
                memory.slots[key] = value[:SLOT_VALUE_MAX_CHARS]


def to_prompt_lines(memory: WorkingMemory | None) -> list[str]:
    """The memory lines injected under 【会话记忆与软引导准则】(empty = nothing yet)."""
    if memory is None:
        return []
    snap = memory.snapshot()
    lines: list[str] = []
    if snap["core_topic"]:
        lines.append("核心主线:" + snap["core_topic"])
    if snap["key_facts"]:
        lines.append("关键事实:" + "；".join(snap["key_facts"]))
    if snap["running_summary"]:
        lines.append("最近小结:" + snap["running_summary"])
    return lines


# ---------------------------------------------------------------------------
# Background LLM refresh (fire-and-forget, zero first-token latency)
# ---------------------------------------------------------------------------

# Strong references keep the fire-and-forget tasks alive until they finish
# (a bare create_task result can be garbage-collected mid-flight).
_BACKGROUND_TASKS: set = set()

_MEMORY_SYSTEM_PROMPT = (
    "你是家庭陪伴通话的会话记忆更新器。你会看到当前记忆(JSON)、家长的最新一句话和助手刚回复的一句话。"
    "只从家长实际说出口的内容里提取，绝不猜测、绝不编造。输出一个 JSON 对象，字段："
    '{"core_topic":"本次通话的核心主线(<=40字,没变化就沿用原值)",'
    '"key_facts":["<=20字的原子事实",...最多6条,只写新确认的事实,已存在的不要重复],'
    '"running_summary":"<=180字的滚动小结(在原小结基础上更新)",'
    '"has_real_concern":true或false(家长是否已说出实质困扰),'
    '"slots":{"topic_subject":"child|family_relation|self_emotion","child_age":"",'
    '"relation_context":"","tried_methods":"","parent_readiness":"","caregiver_role":""}}'
    "只输出 JSON，不要输出任何其他文字。没把握的字段输出空字符串或省略，绝不填编造值。"
)


def _extract_json_object(raw: str) -> dict | None:
    """Best-effort JSON object recovery (code fences / prose tolerated)."""
    text = (raw or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        payload = json.loads(text[start:end + 1])
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


async def _ask_memory_llm(state: object, user_text: str, assistant_reply: str) -> dict | None:
    """One light extraction call. Returns the parsed JSON delta (None on any
    failure). Reads the DashScope env vars at call time so tests can patch."""
    base = os.environ.get("DASHSCOPE_BASE_URL", "")
    key = os.environ.get("DASHSCOPE_API_KEY", "")
    if not base or not key:
        return None
    import httpx

    memory = getattr(state, "memory", None)
    prior = json.dumps(memory.snapshot(), ensure_ascii=False) if memory is not None else "{}"
    payload = {
        "model": memory_model_name(),
        "messages": [
            {"role": "system", "content": _MEMORY_SYSTEM_PROMPT},
            {"role": "user", "content": (
                "当前记忆:" + prior
                + "\n家长最新一句:" + user_text[:400]
                + "\n助手刚回复:" + assistant_reply[:200]
                + "\n请输出更新后的 JSON。"
            )},
        ],
        "max_tokens": MEMORY_MAX_TOKENS,
        "temperature": MEMORY_TEMPERATURE,
    }
    async with httpx.AsyncClient(timeout=MEMORY_LLM_TIMEOUT_S, trust_env=False) as client:
        r = await client.post(
            base.rstrip("/") + "/chat/completions",
            headers={"Authorization": "Bearer " + key},
            json=payload,
        )
        r.raise_for_status()
        return _extract_json_object(r.json()["choices"][0]["message"]["content"])


async def _update_working_memory(state: object, user_text: str, assistant_reply: str) -> None:
    """Background body: merge the LLM delta into the memory. Every failure is
    swallowed — this task must never surface anywhere in the answer path."""
    try:
        payload = await _ask_memory_llm(state, user_text, assistant_reply)
        if payload is not None:
            memory = getattr(state, "memory", None)
            if memory is not None and memory.merge_llm(payload):
                # The session stays alive in the TTL sweep while memory flows.
                try:
                    state.updated_at = time.time()
                except Exception:
                    pass
    except Exception:
        # Never break the conversation because a background refresh failed.
        return


def schedule_working_memory_update(
    state: object, user_text: str, assistant_reply: str
) -> None:
    """Fire-and-forget Layer-2 refresh AFTER the answer is already out.

    Silently no-ops when the kill switch is set, when no loop is running
    (sync contexts), or when the memory LLM env is missing — the reply the
    parent hears never depends on this completing (or even starting).
    """
    if not memory_update_enabled():
        return
    if state is None or not (user_text or "").strip():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(_update_working_memory(state, user_text, assistant_reply))
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)
