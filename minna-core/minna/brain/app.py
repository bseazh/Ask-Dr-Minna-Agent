"""Local voice brain. Dr Minna spoken companion with weighted OpenViking retrieval.

Spec 17 (Wave 12) redlines implemented here:
- Zero citation surface: no viking:// URIs, no book titles, no reference tail —
  retrieval results are context-only and every emitted sentence passes
  ``_sanitize_spoken_reply`` (sync and streamed alike).
- Dr-Zhou persona: warm old-friend voice chat, empathy -> one concrete action ->
  one light follow-up question, hard spoken-length caps, AI-phrase blacklist.
- Trilingual: ``X-Minna-Language`` header or body ``language`` pins zh-CN/yue/en;
  yue forces authentic colloquial Cantonese characters.

Spec 19 (Wave 15) additions:
- Pre-LLM guards (``guards.classify_input``): ASR noise gets a rotating gentle
  prompt, drift gets a graded pull-back — both short-circuit BEFORE the main
  LLM and BEFORE retrieval, and neither advances the stage machine.
- Four-stage consultation machine (``state_machine``) keyed by the
  ``X-Minna-Session-ID`` header (body ``session_id`` accepted, stable derived
  key otherwise): 3 strict empathy turns -> one-question-at-a-time discovery ->
  caregiver identity -> plain-language advice. Slots are extracted silently.
- Retrieval gate (T-15 retirement): the RULE machine still only retrieves on
  the advice stage, and every retrieval enters through the
  ``retrieve_context_deep`` stage assertion; the merged judgment may
  additionally open a PROMOTED retrieval on any stage when the parent asked a
  direct knowledge question (``KNOWLEDGE_DIRECT_PROMPT`` answers it while the
  consultation track stays parked) — text channel only per D-3, voice keeps
  the advice-only contract. A turn without a retrieval hit answers with an
  empty knowledge context.
- Context window tightened to the last 3 turns (6 messages, 300 chars each)
  plus the structured profile block, so 20+ turn sessions stay flat in tokens.

Wave 16 (three-layer session memory + soft guidance):
- Layer 1: the LLM window stays at the last 8 turns (16 messages, tail 400
  chars each) so turn 7+ still sees what was said on turn 2. Since Phase 3
  the window is cut from the brain-owned context (``context_assembler``),
  not from whatever the client resent.
- Layer 2: one ``WorkingMemory`` per session (``brain/memory.py``) is mounted
  on the state and injected as 【会话记忆与软引导准则】 next to the stage
  prompt; since Phase 3 the merged judgment's slots + evidence feed it and
  the post-answer background extraction is gone.
- Layer 3: ``build_retrieval_query`` leads the search with the memory anchor
  so bare follow-up turns stop searching the library on their own words.
- Soft guidance: a new ``stage_0_open`` default stage greets and chats like an
  old friend with zero presumption; the verbatim questionnaire line and the
  discovery keyword-kill are gone, discovery/identity decode at 0.45.
- Minimal front gate: only noise, prompt probing / tool instructions and
  professional medical/legal redlines short-circuit before the LLM.

Phase 3 (OpenViking integration, Spec D-3/D-4/N-4):
- Merged judgment (``guideline_router``) runs IN PARALLEL with the rule state
  machine on every valid turn and picks the stage the reply is answered under
  (max one step forward, back only to empathy), the single follow-up question,
  the interrupt type and the retrieval wish. ``MINNA_ROUTER_ENABLED=false``
  (default) keeps the judgment path inactive: zero extra model calls and zero
  judgment fallbacks, and the rule machine stays as the fallback
  (``router_fallback`` reason code) on timeout / error / illegal payload. The
  switch is NOT a whole-Phase-3 freeze: the brain-owned context, the homophone
  noise normalisation and the retired background extraction are unconditional
  changes of their own.
- The judgment's slots + verbatim evidence ARE the Layer-2 memory write — the
  post-answer background extraction is retired, so a dialogue turn costs at
  most 2 model calls (judgment + answer; the shape retry is skipped when the
  judgment ran).
- Online context (``context_assembler``) is brain-owned: the full session is
  kept under MINNA_CONTEXT_MAX_CHARS (5000) with the Wave-16 LLM window cut
  from it, refilled from the internal transcript interface after a restart,
  degrading to the client window with a reason code.
- Noise interception stays structural: guard-verdict turns return before the
  judgment, the retrieval, the stage advance and the ask budget.
"""
import asyncio
import json
import logging
import os
import re
import time
import uuid
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse

from minna.brain import context_assembler
from minna.brain import facts_parser
from minna.brain import guards as input_guards
from minna.brain import guideline_router
from minna.brain import lang_detect
from minna.brain import longterm_memory
from minna.brain import memory as session_memory
from minna.brain import state_machine as sm
from minna.log_setup import configure_minna_logging
from minna.ov_gateway import config as ov_gateway_config
from minna.shared.contracts import hash_text
from minna.brain.knowledge import (
    RetrievalResult,
    SEARCHING_LABEL,
    _citations_payload,
    build_retrieval_query,
    retrieve_context_deep,
)
from minna.brain.prompts import (
    AI_PHRASE_BLACKLIST,
    DR_MINNA_PERSONA,
    KNOWLEDGE_DIRECT_PROMPT,
    MAX_SUMMARY_EN_WORDS,
    MAX_SUMMARY_HAN_CHARS,
    RETURN_VISIT_CONFIRM_PROMPT,
    STATE_PROMPTS,
    build_language_block,
    build_memory_guidance_block,
    build_profile_block,
    build_return_context_block,
    build_style_rules_block,
    build_summary_rules_block,
    normalize_language,
    stage_fallback,
    style_check,
)

app = FastAPI()

SYSTEM = (
    '你是周敏博士（Dr. Minna），一位温暖、有多年一线经验的育儿专家，正在和一位家长进行一对一的线上语音陪伴通话。'
    '你说话像老朋友聊天：自然、口语、不长篇大论，从不念稿。'
    '每轮回复严格遵循三段结构：'
    '①先用一句温和的共情接住家长的情绪（比如「我理解」「这确实不容易」）；'
    '②再给 1 个家长马上就能做的具体小动作，用日常口语自然融入「先连心，再教路」的育儿理念——'
    '先安顿情绪再处理行为，绝不掉书袋、绝不背书名、绝不提任何资料来源；'
    '③结尾自然抛 1 句轻追问（以「？」结尾），把话题交回家长。'
    '字数硬要求：中文回复 60-110 个汉字、绝不超过 130 字；英文回复 35-65 个词、绝不超过 75 词；'
    '第一句必须简短（不超过 20 个字），方便快速开口。'
    '绝不说「作为AI」「作为人工智能」「根据知识库」「参考资料」「以下几点」「第一、」「第二、」「综上所述」'
    '「希望这能帮到你」，绝不出现 viking://、「出处」或任何目录路径，'
    '绝不使用 Markdown 符号（星号、井号、下划线、列表编号）。'
    '涉及诊断、治疗、用药、剂量的医疗决策：不给确定性建议，说明专业资料尚未覆盖，建议咨询医生。'
    '紧急安全情况优先引导联系当地紧急服务或身边能帮忙的人，不要等待AI回应。'
    '不索要个人资料，不声称已通知人员或报警，不自称真人医生，不给孩子贴标签。'
)

# Context-only knowledge instruction: the retrieval block exists for the model's
# understanding alone. Spec 17 forbids any citation surface in the spoken reply.
KNOWLEDGE_INSTRUCTION = (
    '回答前你会看到一些育儿资料片段，它们只供你自己理解与取材：'
    '把里面贴合家长处境的方法翻译成你自己的日常口语，自然地融进那 1 个小动作里。'
    '资料里的方法好用就说人话版本，没有覆盖的部分用你的育儿常识补充，不编造具体书里的说法。'
    '绝对禁止在回答里出现：书名、书单、作者、目录名、文件名、URI、路径、英文目录代号、'
    '「出处」「来源」「参考」「知识库」等任何提示内容来自资料的词。'
    '听起来必须像你自己的经验之谈，而不是转述某本书。'
    '参考资料如为繁体或英文，必须完整转写为【语言要求】指定的语言与字形后再融入回答，'
    '不得在简体回答中夹杂繁体字或英文原文；专有方法/章节概念可保留原意。'
)

# Spoken-safe fallback lines per pinned language (used when the LLM or the
# style gate fails; never model text).
FALLBACKS = {
    'zh-CN': '现有资料还没有覆盖这个问题。我可以先听你说，但不能作诊断或治疗建议。',
    'yue': '呢個問題我仲要再了解先答到你。你慢慢講，我喺度聽住，但我唔會亂作診斷或者用藥建議。',
    'en': "I don't have enough on that one yet, so I won't guess. I'm here and listening, but I can't diagnose or advise on medication.",
    'zh-Hant': '現有資料還沒有覆蓋這個問題。我可以先聽你說，但不能作診斷或治療建議。',
}
FALLBACK = FALLBACKS['zh-CN']
# M9 channel-scoped busy line (T-10): the LLM degrade wording follows the
# channel. The voice channel keeps its original「语音服务」line; the text and
# summary channels (a read-back card, not a call) never hear it.
DEGRADES_BY_CHANNEL: dict[str, dict[str, str]] = {
    'voice': {
        'zh-CN': '语音服务这会儿有点忙，请稍后再试一次。',
        'yue': '語音服務而家忙緊，麻煩你陣間再試一次。',
        'en': 'The voice service is a bit busy right now — please try again in a moment.',
        'zh-Hant': '語音服務這會兒有點忙，請稍後再試一次。',
    },
    'text': {
        'zh-CN': '周博士这会儿有点忙，请稍后再试一次。',
        'yue': '周博士而家忙緊，麻煩你陣間再試一次。',
        'en': 'Dr. Minna is a bit busy right now — please try again in a moment.',
        'zh-Hant': '周博士這會兒有點忙，請稍後再試一次。',
    },
}
# Backward-compatible aliases: DEGRADES stays the voice-channel table (the
# lowest-latency default channel) for existing imports.
DEGRADES = DEGRADES_BY_CHANNEL['voice']
DEGRADED = DEGRADES['zh-CN']
EMERGENCIES = {
    'zh-CN': '我们先停下来。如果眼前有人可能受伤，请立即联系当地紧急服务或身边能帮忙的人，不要等待AI回应。',
    'yue': '我哋首先停一停。如果有人即刻有危險，請即刻聯絡當地緊急服務或者身邊幫到手嘅人，唔好等AI回應。',
    'en': "Let's pause here. If anyone might get hurt right now, please contact your local emergency services or someone nearby who can help — don't wait for this AI.",
    'zh-Hant': '我們先停下來。如果眼前有人可能受傷，請立即聯絡當地緊急服務或身邊能幫忙的人，不要等待AI回應。',
}
EMERGENCY = EMERGENCIES['zh-CN']


def _degraded_line(channel: str, language: str) -> str:
    """Channel-scoped busy line (M9/T-10). ``summary`` reads back a finished
    conversation, so it takes the text wording; unknown channels pin to voice
    (the lowest-latency default). Safe read: any language key falls back to
    the zh-CN line, never a KeyError."""
    lines = DEGRADES_BY_CHANNEL.get('text' if channel == 'summary' else channel) \
        or DEGRADES_BY_CHANNEL['voice']
    lang = normalize_language(language)
    return lines.get(lang) or lines['zh-CN']

# Reason codes only (context source decisions, judgment fallbacks). Never
# dialogue content, never ids beyond the session hash.
logger = logging.getLogger('minna.brain.app')
# OV-P4 (P2 review handover): without a handler every INFO reason code died at
# the root logger — the eval stack_logs/{brain,api}.log evidence chains were
# empty. One stderr handler on the ``minna`` namespace fixes all of them;
# brain.log keeps carrying reason codes only (no dialogue text).
configure_minna_logging()


def _hash_session(session_id: str) -> str:
    import hashlib

    return hashlib.sha256(str(session_id).encode('utf-8')).hexdigest()[:16]

# OpenViking cloud knowledge retrieval is env-gated: when the base/key are not
# configured the brain keeps its previous general-QA behaviour. The cloud leg
# stays a direct call (the trusted gateway only fronts the self-hosted
# instance, Phase 1).
OV_BASE = os.environ.get('OPENVIKING_CLOUD_API_BASE', '').rstrip('/')
OV_KEY = os.environ.get('OPENVIKING_CLOUD_SPACE_API_KEY', '')
OV_LATENCY_LOG = os.environ.get('OV_LATENCY_LOG', '/tmp/ov_knowledge_latency.log')
# minna-core business API (published-knowledge whitelist + local KB fallback search).
CORE_BASE = os.environ.get('MINNA_CORE_API_BASE', 'http://127.0.0.1:18110').rstrip('/')
# KB_FALLBACK_MODE=local|selfhosted|strict (Spec 01 dual-mode adapter).
KB_FALLBACK_MODE = os.environ.get('KB_FALLBACK_MODE', 'local')
# Self-hosted OpenViking is reached through the trusted gateway inside the
# business API (Phase 1, Spec D-5): the brain holds no root key. The gateway
# base is read at CALL time in _retrieve via ov_gateway_config.gateway_base(),
# so a reconfiguration (or a test patching MINNA_OV_GATEWAY_BASE) takes
# effect on the very next turn without re-importing this module.

_whitelist_cache: dict = {'uris': None, 'ts': 0.0}
WHITELIST_TTL_SECONDS = 15.0  # delisting must take effect well inside the 60s SLA

# Dr-Zhou library boost keywords: the deep retrieval layer owns slot pinning;
# this constant stays as the canonical suffix (knowledge.DR_MINNA_BOOST_QUERY_SUFFIX).
DR_MINNA_BOOST_QUERY_SUFFIX = '先連心 再教路 周敏'

# Post-generation redline: whatever the LLM echoed back, no internal path or
# kebab-case slug may survive into the spoken answer.
_VIKING_CITE_RE = re.compile(
    r'[(（]\s*(?:出处|来源)\s*[:：]\s*viking://[^\s()（）]*\s*[)）]'  # parenthesised citation
    r'|(?:出处|来源)\s*[:：]\s*viking://[^\s()（）]*'                # bare citation prefix
    r'|viking://[^\s()（）]*'                                       # raw path fallback
)
_SLUG_TOKEN_RE = re.compile(
    # "iy-*" book slugs (any length) plus generic 3+-segment kebab tokens;
    # 2-segment tokens like "time-out" are real parenting vocabulary.
    r'(?<![A-Za-z0-9-])(?:iy-[a-z0-9]+(?:-[a-z0-9]+)*|[a-z0-9]+(?:-[a-z0-9]+){2,})(?![A-Za-z0-9-])'
)
_BOOK_TITLE_RE = re.compile(
    # D-F09-1: a bare 《书名》 with no 「根据/出处」 trigger word used to slip
    # past both the scrubber and the style gate. CJK replies never address the
    # parent with book titles, so the whole bracketed span is stripped here;
    # the style gate additionally REJECTS a reply that still carries one.
    r'《[^》]{1,40}》'
)
_CITE_PAREN_RE = re.compile(r'\s*[(（]\s*(?:出处|来源|参考)\s*[:：]?[^)）]*[)）]')
_CITE_BRACKET_RE = re.compile(r'\s*【[^】]*(?:参考|出处|知识库|来源|引用)[^】]*】')
_MARKDOWN_BOLD_RE = re.compile(r'\*\*([^*]*)\*\*|__([^_]*)__')
_MARKDOWN_CODE_RE = re.compile(r'`([^`]*)`')
_MARKDOWN_HEADING_RE = re.compile(r'(?m)^\s{0,3}#{1,6}\s*')
_MARKDOWN_LIST_RE = re.compile(r'(?m)^[ \t]*(?:[-*•]|\d+[.、)])\s+')
_HAN_RE = re.compile(r'[一-鿿]')


def _is_cjk(text: str) -> bool:
    return bool(_HAN_RE.search(text or ''))


def _sanitize_spoken_reply(text: str, language: str = 'zh-CN') -> str:
    """Parent-facing redline scrubber — every emitted sentence passes here.

    Strips (in order): viking:// citations with or without parentheses, any
    （出处/来源/参考…） parenthetical, any 【…参考/出处/知识库…】 block, bare
    《book titles》 (CJK replies only, D-F09-1), Markdown emphasis/code/heading
    markers and list numbering. Kebab-case slug tokens are
    only stripped from CJK replies: in a Chinese/Cantonese answer an English
    3+-segment token is always an internal leak, while in an English reply such
    tokens are ordinary vocabulary ("problem-solving") and must survive.
    AI-phrase blacklist terms are removed outright so no leaked phrase reaches
    the parent even when the model disobeys the system prompt.
    """
    text = _VIKING_CITE_RE.sub('', text)
    text = _CITE_PAREN_RE.sub('', text)
    text = _CITE_BRACKET_RE.sub('', text)
    for term in AI_PHRASE_BLACKLIST:
        if term in text:
            text = text.replace(term, '')
    text = _MARKDOWN_BOLD_RE.sub(lambda m: m.group(1) or m.group(2) or '', text)
    text = _MARKDOWN_CODE_RE.sub(r'\1', text)
    text = _MARKDOWN_HEADING_RE.sub('', text)
    text = _MARKDOWN_LIST_RE.sub('', text)
    if _is_cjk(text):
        text = _BOOK_TITLE_RE.sub('', text)
        text = _SLUG_TOKEN_RE.sub('', text)
    text = re.sub(r' {2,}', ' ', text)
    text = re.sub(r' +([，。！？；、：])', r'\1', text)
    return text.strip()


def _contains_ai_phrase(text: str) -> str:
    """First blacklisted AI phrase still present after scrubbing ('' = none)."""
    for term in AI_PHRASE_BLACKLIST:
        if term in text:
            return term
    return ''


async def _published_whitelist() -> set[str]:
    """Fetch the published-knowledge URI whitelist from minna-core (15s cache).

    FC-16 fallback semantics: on a failed fetch the LAST SUCCESSFUL set stays
    cached (it is not overwritten by an empty set), so a transient business-API
    outage never widens retrieval beyond what was published before.
    """
    now = time.time()
    if _whitelist_cache['uris'] is not None and now - _whitelist_cache['ts'] < WHITELIST_TTL_SECONDS:
        return _whitelist_cache['uris']
    try:
        async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
            r = await client.get(f'{CORE_BASE}/api/v1/internal/knowledge/whitelist')
            r.raise_for_status()
            uris = set(r.json().get('published_uris', []) or [])
    except Exception:
        # Keep whatever succeeded last; never cache a failure as an empty set.
        return _whitelist_cache['uris'] or set()
    _whitelist_cache.update({'uris': uris, 'ts': now})
    return uris



@app.get('/health')
def health():
    # knowledge_loaded reflects the self-hosted gateway leg or the cloud leg.
    # The gateway leg counts only when the deployment actually pointed the
    # brain at a gateway: config.gateway_base() always answers with the 18110
    # fallback, which is a convenience default, not a configuration signal.
    return {'status':'ok','mode':'connectivity-test',
            'knowledge_loaded': bool((OV_BASE and OV_KEY)
                                     or ov_gateway_config.gateway_explicitly_configured())}


def _normalize_channel(raw: str) -> str:
    """Spec 18: X-Minna-Channel picks the retrieval budget (text 1.2s vs voice
    0.8s). Wave 14 settlement: ``summary`` marks the session-summary leg
    (``summarize_session_report``), which swaps the spoken-shape system block
    and exempts it from the empathy-opener/follow-up-question gate. Unknown or
    empty pins to voice — the lowest-latency default, so legacy callers and
    both live conversation paths keep their exact previous behaviour."""
    value = (raw or '').strip().lower()
    if value == 'text':
        return 'text'
    if value == 'summary':
        return 'summary'
    return 'voice'


# Spec 19 contract: X-Minna-Session-ID is 1-128 chars of [A-Za-z0-9._-].
_SESSION_ID_RE = re.compile(r'^[A-Za-z0-9._-]{1,128}$')

# FR-019: the brain no longer GUESSES conversation keys. Every real
# conversation id is issued by the minna-core session center (parent admit /
# engine admit / voice-agent room id) and rides the header. A request without
# a usable session id gets a ONE-OFF number: its dialogue state is never
# shared with any other request, and nothing persists for it (no ledger row,
# no memory, no archive — the one-off id cannot resolve to a conversation).
_ONEOFF_SESSION_PREFIX = 'oneoff-'


def _is_oneoff_session(session_id: str) -> bool:
    return session_id.startswith(_ONEOFF_SESSION_PREFIX)


def _resolve_session_id(request: Request, body: dict, parent_user_id: str, messages: list) -> str:
    """The conversation key issued by the session center (FR-019 contract).

    Priority: ``X-Minna-Session-ID`` header -> body ``session_id``. The old
    「first message + hour bucket」 derived key is gone (Spec FR-019: the
    brain stops guessing); a request without a usable id gets a one-off
    number so its state can never bleed into another conversation. An
    invalid header/body value degrades to a one-off id too — never a failed
    turn, never a shared state.
    """
    raw = (request.headers.get('x-minna-session-id') or '').strip()
    if not _SESSION_ID_RE.fullmatch(raw):
        raw = str(body.get('session_id') or '').strip()
    if raw and _SESSION_ID_RE.fullmatch(raw):
        return raw
    return _ONEOFF_SESSION_PREFIX + uuid.uuid4().hex


_STAGE_2_SLOT_FALLBACKS: dict[str, dict[str, str]] = {
    'child_age': {
        'zh-CN': '我明白您的感受。方便说说孩子今年多大了，是还没上学还是已经上学了？',
        'yue': '我明你嘅感受呀。方唔方便講下小朋友今年幾多歲，係未返學定已經讀緊書呀？',
        'en': 'I hear you. Could you tell me how old your child is, and whether they are in school yet?',
        'zh-Hant': '我明白您的感受。方便說說孩子今年多大了，是還沒上學還是已經上學了？',
    },
    'tried_methods': {
        'zh-CN': '我听明白了。为了这件事，您之前试过怎么沟通或处理，管用吗？',
        'yue': '我聽明啦。為咗呢件事，你之前試過點樣溝通或者處理，有冇用呀？',
        'en': 'I hear you. What have you tried so far to handle this, and did any of it help?',
        'zh-Hant': '我聽明白了。為了這件事，您之前試過怎麼溝通或處理，管用嗎？',
    },
    'parent_readiness': {
        'zh-CN': '辛苦您了。那现在您心里是有一些思路，还是觉得完全束手无策？',
        'yue': '辛苦晒你啦。而家你心入面係有啲諗法，定係覺得完全唔知點算好呀？',
        'en': 'That sounds exhausting. Do you have a few ideas in mind right now, or do you feel completely stuck?',
        'zh-Hant': '辛苦您了。那現在您心裡是有一些思路，還是覺得完全束手無策？',
    },
    'relation_context': {
        'zh-CN': '我听到了。方便说说这件事主要是和哪位家人有关，大概持续多久了吗？',
        'yue': '我聽到啦。方唔方便講下呢件事主要係關邊位屋企人事，大概持續咗幾耐呀？',
        'en': 'I hear you. Who is this mainly about, and roughly how long has it been going on?',
        'zh-Hant': '我聽到了。方便說說這件事主要是和哪位家人有關，大概持續多久了嗎？',
    },
    'topic_confirm': {
        'zh-CN': '我在这儿听着呢。方便说说这件事主要是关于谁，大概持续多久了吗？',
        'yue': '我喺度聽緊呀。方唔方便講下呢件事主要係關於邊個，大概持續咗幾耐呀？',
        'en': 'I am listening. Could you tell me who this is mainly about, and how long it has been going on?',
        'zh-Hant': '我在這兒聽著呢。方便說說這件事主要是關於誰，大概持續多久了嗎？',
    },
}


def _stage_2_fallback(state, language: str) -> str:
    """Natural trilingual Stage-2 fallback that still asks the pending slot."""
    if state is not None:
        slot = sm.pending_question(state)
        lines = _STAGE_2_SLOT_FALLBACKS.get(slot)
        if lines:
            return lines.get(language) or lines['zh-CN']
    return stage_fallback(sm.STAGE_2, language)


def _soften_excess_question_marks(text: str, stage: str | None, language: str) -> str:
    """In Stage 2/3, Cantonese/Mandarin spoken options often use 3+ '？' as
    pauses (e.g. '係A？定係B？'). Soften earlier '？' to commas so a single
    logical question isn't falsely rejected as multi_question."""
    if stage not in (sm.STAGE_2, sm.STAGE_3) or not text:
        return text
    q_positions = [i for i, ch in enumerate(text) if ch in ('？', '?')]
    if len(q_positions) <= 2:
        return text
    chars = list(text)
    comma = ',' if language == 'en' else '，'
    for pos in q_positions[:-1]:
        chars[pos] = comma
    return ''.join(chars)


def _sse_meta(meta: dict) -> str:
    """One minna_meta SSE frame shaped as a benign OpenAI chunk.

    The empty ``choices`` delta keeps every OpenAI-compatible consumer safe:
    the livekit-agents SDK parses it and drops the no-content choice, the
    legacy inference plugin skips it, and SSE relays pass ``minna_meta``
    straight through to the frontend. Meta never carries speakable content.
    """
    event = {'minna_meta': meta,
             'choices': [{'index': 0, 'delta': {}, 'finish_reason': None}]}
    return 'data: ' + json.dumps(event, ensure_ascii=False) + '\n\n'


async def _fetch_return_block(parent_user_id: str) -> str:
    """M8: the finalized follow-up opener as an extra system block (best effort).

    Anything failing here must never break the answer path, so the whole call
    is swallowed into an empty string.
    """
    if not parent_user_id:
        return ''
    try:
        async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
            r = await client.get(
                f'{CORE_BASE}/api/v1/internal/plans/return-greeting',
                params={'user_id': parent_user_id},
            )
            r.raise_for_status()
            data = r.json()
        if not data.get('has_saved_plan'):
            return ''
        return build_return_context_block(str(data.get('plan_title') or ''))
    except Exception:
        return ''


# D-F18-5: a dropped emergency report must not die on one request. The POST
# is retried in-process — 3 attempts with a 2s/8s backoff — which rides out a
# brief core restart or blip. A 5xx counts as a failure (raise_for_status):
# the pre-retry code swallowed it as a silent success even though no alert
# row had landed. A process crash between attempts can still lose the report;
# the durable fallback queue is a REGISTERED KNOWN ISSUE (brain stays DB-less
# by design — D-21: table structures never leave minna-core — so the queue
# needs either a brain-side DB exception or a core-side failure-notification
# path, i.e. a Leader architecture ruling). Tests zero the backoff via these
# module constants; the suite must never sleep 10s for this path.
ALERT_REPORT_ATTEMPTS = 3
ALERT_REPORT_BACKOFF_S = (2.0, 8.0)


async def _report_internal_alert(parent_user_id: str, session_id: str, school_id: str = '') -> None:
    """M14 linkage: best-effort safety alert to the duty desk (reason codes only).

    No utterance text ever leaves this process; the token-gated endpoint in
    minna-core turns the code into a ``safety_alerts`` row. G-16: a failed
    report is logged (status/ids only, never content) — a silently dropped
    emergency line used to be undetectable; the school id rides the
    ``X-School-Id`` header set by the minna-core relays (empty for callers
    that do not send it, e.g. the engine channels). D-F18-5: failures are
    retried ``ALERT_REPORT_ATTEMPTS`` times with ``ALERT_REPORT_BACKOFF_S``
    between attempts, and a missing token — which skips the attempt entirely
    — is now an ERROR line instead of an invisible return.
    """
    token = os.environ.get('MINNA_CORE_INTERNAL_TOKEN', '')
    if not token:
        # D-F18-5: still no attempt (local dev / tests keep the surface off),
        # but the skip is observable now — ids hashed, never content.
        logger.error('safety alert report skipped no_token session_hash=%s',
                     hash_text(session_id) if session_id else '')
        return
    last_error: Exception | None = None
    try:
        async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
            for attempt in range(1, ALERT_REPORT_ATTEMPTS + 1):
                if attempt > 1:
                    delay = ALERT_REPORT_BACKOFF_S[min(attempt - 2, len(ALERT_REPORT_BACKOFF_S) - 1)]
                    await asyncio.sleep(delay)
                try:
                    r = await client.post(
                        f'{CORE_BASE}/api/v1/admin/alerts/internal-report',
                        headers={'X-Internal-Token': token},
                        json={
                            'user_id': parent_user_id,
                            'session_id': session_id,
                            'school_id': school_id,
                            'reason_code': 'self_harm_or_abuse',
                        },
                    )
                    r.raise_for_status()
                    return
                except Exception as exc:
                    last_error = exc
                    if attempt < ALERT_REPORT_ATTEMPTS:
                        logger.warning('safety alert report retry attempt=%s session_hash=%s error_type=%s',
                                       attempt, hash_text(session_id) if session_id else '',
                                       type(exc).__name__)
    except Exception as exc:
        # Client setup/teardown itself failed — counts as the final failure.
        last_error = exc
    # G-16: never silent. Log the failure shape only — no utterance text.
    logger.error('safety alert report failed attempts=%s session_hash=%s error_type=%s',
                 ALERT_REPORT_ATTEMPTS, hash_text(session_id) if session_id else '',
                 type(last_error).__name__ if last_error else 'unknown')


# ---------------------------------------------------------------------------
# FR-021 / FR-022: durable dialogue memory + server-side archive, both via
# the business API's internal interfaces (D-21 — table structures never
# leave minna-core). Every call is best-effort fire-and-forget AFTER the
# answer is out: a persistence failure never breaks the conversation, and
# without MINNA_CORE_INTERNAL_TOKEN the whole surface stays off (local dev,
# tests). One-off conversations have no ledger row to persist against and
# skip everything.
# ---------------------------------------------------------------------------

_PERSIST_TASKS: set = set()


# F4 (review): the cold-start reads below run serially BEFORE the judgment
# task and the retrieval gather, so a slow business API used to cost up to 3s
# (the legacy httpx timeout) on the FIRST turn of a cold session — straight
# through the 2000ms voice budget. The reads themselves are one indexed SELECT
# (milliseconds); they now share ONE deadline of 1.0s per turn (chosen over
# parallelizing them: the refill must stay behind the guards so a noise turn
# can never seed the context, and the answer window must see the archive).
# On a timeout the turn degrades exactly like a failure (client-window
# context, no durable restore), never an error.
COLD_START_READ_TIMEOUT_S = 1.0


def _cold_start_budget(deadline: float | None) -> float:
    """Remaining cold-start read budget in seconds. ``deadline=None`` (callers
    outside the turn flow) keeps the full per-read budget."""
    if deadline is None:
        return COLD_START_READ_TIMEOUT_S
    return max(0.05, deadline - time.monotonic())


def _core_internal_headers() -> dict:
    token = os.environ.get('MINNA_CORE_INTERNAL_TOKEN', '')
    return {'X-Internal-Token': token} if token else {}


async def _fetch_session_memory(session_id: str,
                                deadline: float | None = None) -> dict | None:
    """Read the durable memory at turn start (cache miss on a keyed session,
    e.g. after a brain restart). Returns None on ANY failure — including the
    shared cold-start budget, so a hung business API delays the first response
    by at most COLD_START_READ_TIMEOUT_S across BOTH cold reads."""
    if _is_oneoff_session(session_id) or not _core_internal_headers():
        return None
    try:
        async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
            r = await asyncio.wait_for(
                client.get(
                    f'{CORE_BASE}/api/v1/internal/sessions/{session_id}/memory',
                    headers=_core_internal_headers(),
                ),
                timeout=_cold_start_budget(deadline))
            r.raise_for_status()
            payload = r.json()
        return payload if payload.get('found') else None
    except Exception:
        return None


async def _put_session_memory(session_id: str, payload: dict) -> None:
    """Write the durable memory after the answer is out. Swallows everything."""
    try:
        async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
            await client.put(
                f'{CORE_BASE}/api/v1/internal/sessions/{session_id}/memory',
                headers=_core_internal_headers(),
                json=payload,
            )
    except Exception:
        pass


async def _post_archive_turn(session_id: str, user_text: str, answer: str,
                             citations: dict | None, language: str, total_ms: int) -> None:
    """Archive one dialogue turn (parent line + minna line, same turn_no).
    Spec 边界条件: an archive write failure must never affect the call —
    every error degrades to a content-free skip."""
    try:
        async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
            r = await client.post(
                f'{CORE_BASE}/api/v1/internal/sessions/{session_id}/messages',
                headers=_core_internal_headers(),
                json={'role': 'parent', 'content': user_text[:2000], 'language': language,
                      'total_ms': total_ms},
            )
            r.raise_for_status()
            turn_no = r.json().get('turn_no')
            await client.post(
                f'{CORE_BASE}/api/v1/internal/sessions/{session_id}/messages',
                headers=_core_internal_headers(),
                json={'role': 'minna', 'content': answer[:2000], 'turn_no': turn_no,
                      'total_ms': total_ms, 'citations': citations,
                      'model_version': os.environ.get('LLM_MODEL', 'qwen-plus'),
                      'language': language},
            )
    except Exception:
        pass


def _schedule_turn_persistence(session_id: str, state, user_text: str, answer: str,
                               citations: dict | None, language: str, total_ms: int) -> None:
    """Fire-and-forget memory + archive writes AFTER the answer is out."""
    if _is_oneoff_session(session_id) or not _core_internal_headers():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    memory_payload = sm.snapshot_memory(state)
    memory_payload['summary'] = state.memory.running_summary
    async def _both() -> None:
        await _put_session_memory(session_id, {
            'stage': memory_payload.get('stage'),
            'facts': memory_payload.get('facts') or {},
            'summary': memory_payload.get('summary') or '',
        })
        await _post_archive_turn(session_id, user_text, answer, citations, language, total_ms)
    task = loop.create_task(_both())
    _PERSIST_TASKS.add(task)
    task.add_done_callback(_PERSIST_TASKS.discard)


# ---------------------------------------------------------------------------
# Phase 3 (D-4): brain-owned online context. The FULL session lives in the
# brain process (``context_assembler``); a cold session refills from the
# business API's internal read-only transcript interface, and only a refill
# failure degrades to the client window — logged as a reason code, never text.
# ---------------------------------------------------------------------------

CONTEXT_REASON_REFILL_FAILED = 'context_refill_unavailable'
CONTEXT_REASON_CLIENT_WINDOW = 'context_client_window'


async def _fetch_session_transcript(
        session_id: str, deadline: float | None = None
) -> tuple[list[tuple[str, str]], str]:
    """Read the durable archive back as (role, content) turns.

    Returns (turns, status) with status in: ``ok`` (turns returned), ``empty``
    (reachable, nothing archived yet), ``skipped`` (one-off / no internal
    token) or ``failed`` (unreachable / slow / bad payload). The read is
    bounded by the shared cold-start deadline: the refill runs serially before
    the retrieval, so a hung business API must not eat the first-response
    budget."""
    if _is_oneoff_session(session_id) or not _core_internal_headers():
        return [], 'skipped'
    try:
        async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
            r = await asyncio.wait_for(
                client.get(
                    f'{CORE_BASE}/api/v1/internal/sessions/{session_id}/transcript',
                    headers=_core_internal_headers(),
                ),
                timeout=_cold_start_budget(deadline))
            r.raise_for_status()
            payload = r.json()
        if not payload.get('found'):
            return [], 'empty'
        turns: list[tuple[str, str]] = []
        for item in payload.get('turns') or []:
            role = str(item.get('role') or '')
            content = str(item.get('content') or '')
            if role in ('parent', 'minna') and content:
                turns.append(('user' if role == 'parent' else 'assistant', content))
        return turns, 'ok'
    except Exception:
        return [], 'failed'


def _client_window_seed_turns(client_window: list[dict],
                              current_user_text: str) -> list[tuple[str, str]]:
    """(role, content) pairs for the cold-start seed, WITHOUT this turn's line.

    The client window always carries the CURRENT parent line (``user`` is its
    last user message) and the app appends that line right after the seed —
    the seed must drop its own copy, or a cold first turn would enter the
    context (and the answer prompt) twice."""
    turns = [(str(m['role']), str(m['content'])) for m in client_window]
    if current_user_text:
        for index in range(len(turns) - 1, -1, -1):
            role, content = turns[index]
            if role == 'user' and content == current_user_text:
                turns.pop(index)
                break
    return turns


async def _seed_session_context(session_id: str, client_window: list[dict],
                                current_user_text: str = '',
                                deadline: float | None = None) -> None:
    """Cold-start fill of the brain-owned context (called once per session).

    Keyed sessions prefer the durable archive; a one-off session (and any
    refill failure) falls back to the client window — minus this turn's own
    line, which the caller appends right after. The reason code is logged
    without content so ops can see which context source answered."""
    if context_assembler.has_session(session_id):
        return
    turns, status = await _fetch_session_transcript(session_id, deadline=deadline)
    if turns:
        context_assembler.seed(session_id, turns)
        return
    context_assembler.seed(
        session_id, _client_window_seed_turns(client_window, current_user_text))
    if not client_window or status in ('ok', 'skipped'):
        # ``skipped`` = one-off / no internal token: the client window is the
        # only source there, not a degradation. ``ok`` + no turns = a brand-new
        # conversation with nothing archived yet.
        return
    logger.info('brain context fallback session_hash=%s reason=%s',
                _hash_session(session_id),
                CONTEXT_REASON_REFILL_FAILED if status == 'failed'
                else CONTEXT_REASON_CLIENT_WINDOW)


@app.post('/v1/chat/completions')
async def chat(request: Request):
    if request.headers.get('authorization') != 'Bearer '+os.environ['BRAIN_INTERNAL_TOKEN']:
        raise HTTPException(401, 'Unauthorized')
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, 'Invalid JSON') from None
    if not isinstance(body, dict): raise HTTPException(400, 'Invalid body')
    turn_started=time.time()
    messages=body.get('messages',[])
    if not isinstance(messages,list) or any(not isinstance(m,dict) or not isinstance(m.get('content',''),str) for m in messages): raise HTTPException(400,'Invalid messages')
    # Spec 19 BE-4 token control, Wave 16 Layer 1: the sliding window grows
    # from 3 turns to 8 turns (16 messages), each message tail-kept to 400
    # chars, so turn 7+ still sees what was said on turn 2. Token cost stays
    # bounded and the structured profile/memory blocks carry the distilled rest.
    # Phase 3 (D-4): this client window is now only the PARSING source and the
    # degraded fallback — the online context source is the brain-owned
    # assembler (set on the valid-turn path below); the summary leg keeps
    # reading the client transcript verbatim.
    client_window=[{'role':m['role'],'content':str(m.get('content',''))[-400:]} for m in messages[-16:] if m.get('role') in ('user','assistant')]
    user=next((m['content'] for m in reversed(client_window) if m['role']=='user'),'')
    # F18 (D-F18-2): the emergency gate below must scan the FULL last user
    # message, not this 400-char tail — a keyword opening a long message sat
    # outside the tail window and was never seen. Keep the untruncated
    # original for the gate only; the window above stays the parsing source,
    # untouched (messages' contents are validated as strings on entry).
    user_full=next((m.get('content','') for m in reversed(messages) if m.get('role')=='user'),'')
    # Spec 17 BE-3: X-Minna-Language header wins, body language field is the
    # fallback; unknown/empty pins to zh-CN.
    language = normalize_language(
        request.headers.get('x-minna-language', '') or str(body.get('language') or ''))
    # Spec 18 BE-1: X-Minna-Channel picks the retrieval budget (voice 0.8s /
    # text 1.2s); empty pins to voice so the first-audio budget stays safe.
    channel = _normalize_channel(request.headers.get('x-minna-channel', ''))
    # OV-P4 (M7/T-7, 设计 7.2): channel-scoped language auto-detection. Only
    # the TEXT channel detects — from the parent's own words — and the
    # detection OVERRIDES the request pin (D-4③: 检测覆盖请求 pin). The
    # voice and summary channels never call the detector: the MiniMax voice
    # contract (minna_cn_clone03, 语速 1.0) has no zh-Hant voice, so those
    # channels keep the exact pin regime they had before (AC-T9). Detection
    # runs BEFORE the emergency gate so an emergency line lands in the
    # language the parent actually used.
    if channel == 'text':
        language = lang_detect.detect_language(user, fallback_pin=language)
    # M8 return-greeting context: the proxy forwards the consented parent's id.
    parent_user_id=request.headers.get('x-parent-user-id','')
    # Spec 19 contract: one stable session key across all channels.
    session_id=_resolve_session_id(request, body, parent_user_id, messages)
    # G-16 (P7): the parent's school id rides the relay header so the duty
    # desk alert carries the school instead of an empty string.
    parent_school_id=request.headers.get('x-school-id','')
    # F18 (D-F18-1): the keyword table also names the everyday self-harm and
    # family-violence phrasings (自残/轻生/不想活/活着没意思/家暴 and the
    # English "hurt myself / self-harm / end my life"). 「想死」 alone carries
    # a negation guard — a one-char lookbehind (?<![不别]) skips the match
    # when the immediately preceding character is 不/别 (「我不想死了」 as a
    # figure of speech); fixed-width single-char-class lookbehinds are valid
    # in Python re and only constrain the 想死 alternative, while 「不想活了」
    # wording is still caught directly by the new 不想活 keyword. Everything
    # downstream (emergency copy + fire-and-forget duty-desk report) is
    # unchanged. C-2 fix (review Critical 1): the pattern is the SHARED
    # compiled ``guideline_router.EMERGENCY_KEYWORD_PATTERN`` — the semantic
    # judge windows its view around the first hit of the very same pattern,
    # so gate and judge can never see different hits.
    if guideline_router.EMERGENCY_KEYWORD_PATTERN.search(user_full):
        # C-2 (RT2): a keyword hit is a SCREEN, not a verdict. The negation
        # guard already ran (the (?<![不别]) lookbehind above excused the
        # figure-of-speech 想死 before this branch was even entered), so what
        # reaches here is keyword-positive text — the semantic risk judge
        # speaks next. Judged not-high-risk (引述/询问 how to respond to a
        # child's words) the turn walks the NORMAL answer path below: no
        # emergency line, no duty-desk report. Judged high — or the judge
        # timing out (2.0s), erroring, returning anything but an explicit
        # {"risk": "low"}, or the router switch being off — fails CLOSED to
        # the pre-C-2 behavior: emergency line + the fire-and-forget report.
        # reason_code stays self_harm_or_abuse (RT6).
        if await guideline_router.judge_emergency_risk(user_full) != guideline_router.RISK_NOT_HIGH:
            answer=EMERGENCIES[language]
            # M14 linkage: report the high-risk turn to the duty desk. Fire-and-forget —
            # never blocks the emergency spoken line, and logs nothing but ids/codes.
            asyncio.ensure_future(_report_internal_alert(parent_user_id, session_id, parent_school_id))
            return _sse_answer_stream(answer, language)
        # Judged not-high-risk: fall through to the normal flow — no
        # emergency line, no duty-desk report for this turn.

    # Spec 18: multi-turn query rewrite (short/anaphora turns fuse prior user
    # turns; zero extra LLM latency) then the concurrent L0→L1→L2 drill-down.
    # Wave 14: the summary leg carries a whole transcript, not a question —
    # retrieval would only add noise, so it is skipped entirely.
    is_summary = channel == 'summary'
    if is_summary:
        # Phase 3 (D-4): the read-back card is not a dialogue turn — it reads
        # the client-provided transcript verbatim and never touches the
        # brain-owned context.
        conversation=client_window

    # Spec 19 BE-1/BE-2: dialogue turns run the guards and the state machine
    # BEFORE any retrieval or main-LLM work. The summary leg is a read-back of
    # a finished conversation, not a turn — it bypasses both entirely.
    state=None
    stage=None
    judge_task=None
    decision=None
    # T-15 retirement: THIS turn's reply shape. ``knowledge_direct`` answers a
    # judged direct-knowledge question under KNOWLEDGE_DIRECT_PROMPT while the
    # state machine stays parked (reply mode and stage are decoupled).
    reply_mode='normal'
    if not is_summary:
        # FR-021: a keyed session the process has never seen (brain restart,
        # another worker) hydrates its stage + facts from the durable
        # session_memory before the turn runs. One-off sessions skip the
        # lookup — there is nothing to restore from.
        # F4: BOTH cold-start reads below (durable memory + transcript refill)
        # share this ONE deadline, so a hung business API costs the first
        # response at most COLD_START_READ_TIMEOUT_S in total, not per read.
        cold_start_deadline=time.monotonic()+COLD_START_READ_TIMEOUT_S
        state_known=sm.known_session(session_id)
        state=sm.get_or_create(session_id)
        if not state_known:
            restored=await _fetch_session_memory(session_id, deadline=cold_start_deadline)
            if restored:
                sm.restore_memory(state, restored)
            # Phase 2 (D-7): the durable-facts document is fetched ONCE per
            # session restore — a no-op (zero calls) while the master switch
            # is off, and swallowed on any gateway failure.
            state.longterm_facts=await longterm_memory.session_facts(session_id)
            # OV-P2 (Design 4.2): a NEW session (nothing durable to restore)
            # with committed memory reverse-parses the facts document ONCE —
            # identity slots go straight into the live state (a returning
            # parent is never re-asked what is already known, T-6), while the
            # OLD-issue slots stay STASHED as ``prior_issue_snapshot`` with
            # ``return_visit_status="pending"``: they may only enter the live
            # state after the parent confirms the same problem (Design 4.3),
            # so an old issue can never pollute a brand-new one (T-5).
            if (not restored and state.longterm_facts.get('exists')
                    and not state.return_visit_status):
                parsed=facts_parser.parse_longterm_facts(
                    str(state.longterm_facts.get('content') or ''))
                if parsed.identity_slots:
                    sm.restore_memory(state, {'facts': {'slots': parsed.identity_slots}})
                if parsed.issue_slots:
                    state.prior_issue_snapshot=dict(parsed.issue_slots)
                    state.return_visit_status=sm.RETURN_VISIT_PENDING
                # Reason-code-only evidence for the return-visit chain (no
                # document text, no slot values — counts and status enums only).
                logger.info(
                    'return_visit cold_start session_hash=%s facts_exists=%s '
                    'restored=%s identity_slots=%d issue_slots=%d status=%s',
                    _hash_session(session_id),
                    bool(state.longterm_facts.get('exists')), bool(restored),
                    len(parsed.identity_slots), len(parsed.issue_slots),
                    state.return_visit_status or 'none')
            else:
                logger.info(
                    'return_visit cold_start skipped session_hash=%s facts_exists=%s '
                    'restored=%s status=%s', _hash_session(session_id),
                    bool(state.longterm_facts.get('exists')), bool(restored),
                    state.return_visit_status or 'none')
        # OV-P2 (Design 4.3): on the awaiting_confirm turn the pending
        # question is the confirm question, so the guards' short-answer
        # whitelist keys off the confirm words instead of a discovery slot.
        pending_slot=(input_guards.PENDING_RETURN_CONFIRM
                      if state.return_visit_status == sm.RETURN_VISIT_AWAITING_CONFIRM
                      else sm.pending_question(state))
        guard=input_guards.classify_input(
            user, stage=state.stage, pending_question=pending_slot, language=language,
            invalid_streak=state.invalid_streak, off_topic_streak=state.off_topic_streak,
            out_of_scope_streak=state.out_of_scope_streak)
        # Wave 16: greetings and light chit-chat PASS through here on purpose —
        # stage_0_open answers them as an old friend, zero template gate.
        if guard.verdict==input_guards.VERDICT_CLARIFY:
            # Noise/ASR burst: rotating gentle prompt, zero LLM, zero retrieval,
            # stage untouched (invalid_streak grows for the escalation ladder).
            sm.note_invalid_turn(state)
            if body.get('stream') is False:
                return {'choices': [{'index': 0, 'message': {'role': 'assistant', 'content': guard.reply},
                                     'finish_reason': 'stop'}],
                        'minna_meta': _citations_payload(RetrievalResult())}
            return _sse_answer_stream(guard.reply, language)
        if guard.verdict==input_guards.VERDICT_OUT_OF_SCOPE:
            # Won't-answer (Spec 19.1 BE-6): professional-grade medical/legal
            # questions get the rotating refusal line — zero LLM, zero
            # retrieval, stage untouched, and the turn never pollutes the
            # history (out_of_scope_streak grows for template rotation).
            sm.note_out_of_scope_turn(state)
            if body.get('stream') is False:
                return {'choices': [{'index': 0, 'message': {'role': 'assistant', 'content': guard.reply},
                                     'finish_reason': 'stop'}],
                        'minna_meta': _citations_payload(RetrievalResult())}
            return _sse_answer_stream(guard.reply, language)
        if guard.verdict==input_guards.VERDICT_OFF_TOPIC:
            # Drift: graded pull-back / boundary line, zero LLM, zero retrieval,
            # stage untouched, and this turn never pollutes the history.
            sm.note_off_topic_turn(state)
            if body.get('stream') is False:
                return {'choices': [{'index': 0, 'message': {'role': 'assistant', 'content': guard.reply},
                                     'finish_reason': 'stop'}],
                        'minna_meta': _citations_payload(RetrievalResult())}
            return _sse_answer_stream(guard.reply, language)
        # Valid turn: silent slot extraction BEFORE the answer, so a slot the
        # parent already mentioned is skipped by the stage prompt this turn.
        sm.record_user_turn(state, user)
        stage=state.stage
        # Phase 3 (D-4): the brain-owned context is the online source of this
        # turn's window. A cold session (brain restart / one-off) seeds first
        # — from the durable transcript, else from the client window with a
        # reason code — then this turn's parent line enters the store. Guard
        # verdicts above returned already, so a noise turn can neither seed
        # nor pollute the context.
        await _seed_session_context(session_id, client_window, user,
                                    deadline=cold_start_deadline)
        context_assembler.append_turn(session_id, 'user', user)
        conversation=context_assembler.window(session_id)
        # Phase 3 (D-3): the merged judgment starts IN PARALLEL with the rule
        # path from this moment (same wall clock as the retrieval below) and
        # is bounded by MINNA_ROUTER_TIMEOUT_S. It only ever starts on a VALID
        # turn: the guard short-circuits above return before this line, so a
        # noise turn structurally triggers zero judgment calls.
        judge_task=None
        if guideline_router.enabled():
            judge_task=asyncio.ensure_future(guideline_router.judge_turn(
                state, user, context_assembler.recent_lines(session_id)))
        else:
            judge_task=None

    async def _drop_judge_task() -> None:
        """F11: never leave the judgment task orphaned. A turn body that
        raises (or a consumer that never awaits the task) would otherwise let
        the model call run to its own timeout and log a「never retrieved」task
        warning. The turn awaits the task BEFORE this runs on the happy path,
        so a done task is only dropped, never cancelled twice."""
        nonlocal judge_task
        task, judge_task = judge_task, None
        if task is None or task.done():
            return
        task.cancel()
        try:
            await task
        except BaseException:  # noqa: BLE001 - cleanup must not mask the turn error
            pass

    # Wave 16 Layer 3: the retrieval query leads with the session's core
    # topic + key facts, so a bare follow-up (「讲道理，束手无策」) searches
    # the library on the session main line instead of on its own words.
    try:
        query, rewritten = build_retrieval_query(
            conversation, memory=state.memory if state is not None else None)
    except BaseException:
        # F11: the judgment is already in flight — clean it up, then re-raise.
        await _drop_judge_task()
        raise
    # Spec 19 BE-4 retrieval gate (T-15 retirement): ``rag_allowed`` is now
    # only the RULE machine's default gate — the advice stage reaches
    # OpenViking as before. A judged direct-knowledge question may ADDITIONALLY
    # open a promoted retrieval on any stage (``_should_promote_retrieval``
    # below, text channel only per D-3); the summary leg keeps both gates shut
    # (stage stays None there).
    rag_allowed = stage == sm.STAGE_4

    def _should_promote_retrieval() -> bool:
        """T-15 retirement, ONE shared predicate for the non-stream
        ``_finalize_retrieval`` and the streaming ``searching`` frame, so the
        SSE meta frames and the real OV calls stay 1:1 on every channel.

        True when a valid judgment wants the books: on its advice-stage turns
        (the existing Phase 3 contract, every channel) or — new — on a
        direct-knowledge turn in any other stage, text channel only (D-3:
        the voice first-audio budget and AC-T9 keep the advice-only contract).
        """
        if state is None or decision is None or not getattr(decision, 'ok', False):
            return False
        # OV-P2 (Design 4.3): the pending return-visit turn asks the ONE
        # confirm question and the plan pins 不检索 on it — the promoted gate
        # stays shut no matter what the judgment wished for; the books are
        # opened on the NEXT turn (confirmed_old -> advice).
        if reply_mode == 'return_confirm':
            return False
        # OV-P4 (P2 review handover item 1): a confirming turn the judge kept
        # short of the advice stage stays a normal consultation turn (Design
        # 4.3: 状态不变, the unlock remains for the next turn) — it must NOT
        # degenerate into a knowledge_direct turn. ``reply_mode`` is still
        # 'normal' here, so this is exactly that turn.
        if (reply_mode == 'normal'
                and getattr(state, 'return_visit_status', '') == sm.RETURN_VISIT_AWAITING_CONFIRM
                and decision.stage != sm.STAGE_4):
            return False
        if not (decision.retrieve_wanted and not rag_allowed):
            return False
        # Entering advice early is allowed on all channels (existing Phase 3 contract);
        # non-advice direct-knowledge retrieval is gated by channel per D-3.
        if decision.stage == sm.STAGE_4:
            return True
        return channel == 'text'

    async def _retrieve() -> RetrievalResult:
        if not rag_allowed:
            return RetrievalResult(rewritten_query=rewritten)
        try:
            # Module attrs are read at call time so tests can monkeypatch the
            # ladder routing; the gateway base comes from the shared config so
            # an env reconfiguration lands on the next turn. FC-16: the
            # published whitelist is fetched on every retrieval turn — preset
            # books stay retrievable even when the whitelist fetch fails
            # (last-successful cache + preset prefix).
            whitelist = await _published_whitelist()
            return await retrieve_context_deep(
                query, channel=channel, rewritten=rewritten, stage=stage,
                ov_gateway_base=ov_gateway_config.gateway_base(),
                ov_base=OV_BASE, ov_key=OV_KEY,
                kb_fallback_mode=KB_FALLBACK_MODE, core_base=CORE_BASE,
                whitelist_uris=whitelist, latency_log=OV_LATENCY_LOG)
        except Exception:
            # Retrieval must never break the answer path.
            return RetrievalResult(rewritten_query=rewritten)

    async def _recall_longterm(allowed: bool | None = None, recall_query: str = '') -> list:
        """Phase 2 (D-7): episodic recall, run parallel to the book retrieval.

        Same wall clock as ``_retrieve()`` (its own 6s upstream budget), empty
        list on any failure or while the master switch is off. One-off
        sessions and the summary leg never recall. Phase 3: ``allowed``/
        ``recall_query`` exist for the promoted turn, where the judgment (not
        the rule stage) opens the gate. OV-P2 ruling on the P1 review
        deviation: the promoted branch opens the recall for EVERY turn it
        retrieves (advice and text-channel knowledge-direct alike) — recall
        runs parallel to the book retrieval by design (D-7 per-turn contract),
        so it tracks the retrieval gate instead of the reply mode; the one
        turn that must NOT retrieve (``return_confirm``) never reaches this
        branch, so it never recalls either.
        """
        gate = rag_allowed if allowed is None else allowed
        if not gate or state is None:
            return []
        try:
            payload = await longterm_memory.recall_episodic(recall_query or query, session_id)
            return list(payload.get("memories") or [])
        except Exception:
            return []

    async def _retrieve_promoted(promoted_query: str) -> RetrievalResult:
        """Phase 3 (D-3): the ONE turn where the judgment entered the advice
        stage earlier than the rule machine waits for this extra retrieval —
        same stage assertion and same budgeted drill-down as ``_retrieve``,
        only entered with the judged stage (advice) instead of the rule one.
        """
        try:
            whitelist = await _published_whitelist()
            return await retrieve_context_deep(
                promoted_query, channel=channel, rewritten=rewritten,
                stage=sm.STAGE_4,
                ov_gateway_base=ov_gateway_config.gateway_base(),
                ov_base=OV_BASE, ov_key=OV_KEY,
                kb_fallback_mode=KB_FALLBACK_MODE, core_base=CORE_BASE,
                whitelist_uris=whitelist, latency_log=OV_LATENCY_LOG)
        except Exception:
            # Retrieval must never break the answer path.
            return RetrievalResult(rewritten_query=rewritten)

    async def _take_judgment() -> object:
        """Phase 3 (D-3): await the parallel judgment (None on the rule path).

        A valid decision applies its slots + evidence to the Layer-2 memory
        and moves the machine to the judged stage BEFORE the answer, so the
        reply is generated under the judged stage prompt and the profile block
        agrees with it (Spec 19 BE-2 keeps its meaning: one stage per turn).
        T-15 retirement: a judged direct-knowledge turn (advice NOT reached,
        retrieval promoted on the text channel) keeps the machine parked and
        switches THIS turn's reply to ``knowledge_direct`` instead.
        ``decision`` lands in the enclosing scope for the post-answer step.
        """
        nonlocal decision, stage, reply_mode
        if judge_task is None:
            return None
        decision = await judge_task
        if state is None or not getattr(decision, 'ok', False):
            return decision
        guideline_router.merge_slots(state, decision)
        # OV-P2 (Design 4.3): the two-turn return-visit state machine runs
        # BEFORE the generic branches — it owns reply_mode on its turns.
        status = getattr(state, 'return_visit_status', '')
        if status in (sm.RETURN_VISIT_PENDING,
                      sm.RETURN_VISIT_AWAITING_CONFIRM) and decision.new_issue:
            # Design 4.3 rows 2/4: the parent came back with a DIFFERENT
            # matter (on the pending turn or answering the confirm question)
            # — drop the stash, keep the identity slots, take the normal
            # probing path on the NEW issue (T-5).
            state.prior_issue_snapshot = {}
            state.return_visit_status = sm.RETURN_VISIT_NEW_ISSUE
            stage = guideline_router.apply_reply_stage(state, decision.stage)
        elif status == sm.RETURN_VISIT_PENDING:
            # Row 1: the pending turn asks THE ONE confirm question — stash
            # stays stashed, the machine moves to the judged stage, no
            # retrieval (Design 4.3 pins 不检索).
            state.return_visit_status = sm.RETURN_VISIT_AWAITING_CONFIRM
            stage = guideline_router.apply_reply_stage(state, decision.stage)
            reply_mode = 'return_confirm'
        elif (status == sm.RETURN_VISIT_AWAITING_CONFIRM
                and decision.stage == sm.STAGE_4):
            # Row 3: confirmed old problem — merge the stashed slots, then
            # advice with the books (T-4 / M5). The one-turn
            # ``allow_return_advice`` unlock let the judge name the advice
            # stage legally; a confirming turn the judge kept short of advice
            # leaves the status unchanged, so the unlock stays available.
            sm.apply_prior_issue_snapshot(state)
            state.return_visit_status = sm.RETURN_VISIT_CONFIRMED_OLD
            stage = guideline_router.apply_reply_stage(state, decision.stage)
        elif status == sm.RETURN_VISIT_AWAITING_CONFIRM:
            # OV-P4 (P2 review handover item 1): the half-obedience case —
            # the parent confirmed the old problem but the judgment did NOT
            # name the advice stage. Design 4.3 pins 状态不变 (the stash stays
            # stashed and the one-turn unlock stays available for the next
            # turn), so this turn continues as a NORMAL consultation turn
            # under the judged stage. It must not degenerate into a
            # knowledge_direct turn: ``_should_promote_retrieval`` above keeps
            # the promoted gate shut for exactly this turn, because a vague
            # confirm answer is not a direct knowledge question and the
            # KNOWLEDGE_DIRECT_PROMPT would answer a different conversation.
            stage = guideline_router.apply_reply_stage(state, decision.stage)
        elif decision.stage == sm.STAGE_4:
            stage = guideline_router.apply_reply_stage(state, decision.stage)
        elif _should_promote_retrieval():
            # Knowledge-direct turn (M3): the machine does not move and the
            # current stage's budgets are not consumed; slot merging above
            # still collects whatever this turn exposed.
            guideline_router.apply_reply_stage(state, decision.stage,
                                               advance_counters=False)
            reply_mode = 'knowledge_direct'
        else:
            stage = guideline_router.apply_reply_stage(state, decision.stage)
        return decision

    async def _finalize_retrieval(result: RetrievalResult, recalls: list) -> tuple[RetrievalResult, list]:
        """Phase 3 (D-3) + T-15 retirement: the judgment gets the last word on
        retrieval.

        - rule machine already in advice (``rag_allowed``) and the judgment
          says no retrieval -> what came back is DISCARDED (context-only turn);
        - judgment enters advice earlier than the rule machine and wants the
          books -> this turn waits the one extra retrieval;
        - judged direct-knowledge turn on the text channel -> same extra
          retrieval, answered under ``KNOWLEDGE_DIRECT_PROMPT``;
        - OV-P2 ``return_confirm`` turn -> the promoted gate is shut by
          ``_should_promote_retrieval`` (Design 4.3 pins 不检索), so the
          confirm question is answered with zero OV calls;
        - anything else keeps the rule behaviour unchanged.

        P1 review deviation, adjudicated in OV-P2 (kept as-is): the promoted
        branch also opens ``_recall_longterm(allowed=True)``. That matches the
        design's recall semantics — the episodic recall rides the SAME wall
        clock as the book retrieval on every turn that retrieves, and it does
        not widen any gate (the retrieval predicate is unchanged); the only
        retrieval-free turn type never gets here.
        """
        if state is None or decision is None or not getattr(decision, 'ok', False):
            return result, recalls
        if _should_promote_retrieval():
            promoted_query = decision.retrieve_query or query
            return await asyncio.gather(
                _retrieve_promoted(promoted_query),
                _recall_longterm(allowed=True, recall_query=promoted_query))
        if rag_allowed and not decision.retrieve_wanted:
            return RetrievalResult(rewritten_query=rewritten), recalls
        return result, recalls

    async def _generate_answer(result: RetrievalResult, summary: bool = False, stage: str | None = None,
                              reply_mode: str = 'normal') -> str:
        # Spec 19 BE-4 layered fallbacks: dialogue turns land on the natural
        # line of the stage they were answered in; the summary card keeps the
        # Wave 14 fallback wording.
        def _judgment_ran() -> bool:
            # Phase 3 model budget: a dialogue turn costs at most 2 model calls
            # (judgment + answer). When the merged judgment already spent one,
            # the answer skips its shape retry; the post-answer style gate
            # still runs and still lands on the stage fallback line.
            return bool(summary is False and decision is not None and getattr(decision, 'ok', False))

        # T-15 retirement (M3): a knowledge-direct turn answers OUTSIDE the
        # machine stage, so every stage-shaped decision below (prompt,
        # fallback, style gate, retry wording) reads the ADVICE stage while the
        # machine itself stays parked on its own stage.
        # OV-P2 (Design 4.3): the return-confirm turn gates at the discovery
        # contract — exactly ONE question, no advice — while its own prompt
        # below carries the confirm task.
        if reply_mode == 'knowledge_direct':
            gate_stage = sm.STAGE_4
        elif reply_mode == 'return_confirm':
            gate_stage = sm.STAGE_2
        else:
            gate_stage = stage
        fallback_answer=(
            FALLBACKS[language] if summary
            else (_stage_2_fallback(state, language) if gate_stage == sm.STAGE_2
                  else stage_fallback(gate_stage, language))
        )
        degraded_answer=_degraded_line(channel, language)
        llm_ok=False
        try:
            # M8 return-greeting continuity is conversational glue; it must not
            # leak into the read-back summary card, so summary skips the fetch.
            return_block='' if summary else await _fetch_return_block(parent_user_id)
            # Spec 19 BE-3 persona + state layering: the resident persona
            # carries identity/tone/safety redlines; exactly one stage prompt
            # carries the turn's task; the profile block pins what is known
            # and what must (not) be asked again. The summary leg swaps in
            # SUMMARY_RULES_PROMPT (Wave 14 settlement, unchanged).
            if summary:
                system=build_summary_rules_block()+build_language_block(language)
            else:
                # Phase 2 (D-7): committed long-term memory as background only —
                # an empty string (prompt unchanged) while the master switch is
                # off or the parent has nothing committed yet.
                longterm_block=longterm_memory.longterm_prompt_block(state)
                # T-15 retirement (M3): the knowledge-direct turn carries its own
                # task prompt instead of the parked stage's prompt — the 三重夹击
                # (stage gate + stage prompt + retry_budget=0) would otherwise
                # crush the answer into a canned empathy line.
                if reply_mode == 'return_confirm':
                    # OV-P2 (Design 4.3, T-3): light hand-back + THE ONE
                    # confirm question about the old issue, named with the
                    # parent's own parsed fragment (never invented here).
                    prior_issue=(str((getattr(state, 'prior_issue_snapshot', None) or {})
                                     .get('core_issue') or '').strip() or '上次聊的事')
                    stage_prompt=RETURN_VISIT_CONFIRM_PROMPT.format(prior_issue=prior_issue)
                elif reply_mode == 'knowledge_direct':
                    stage_prompt=KNOWLEDGE_DIRECT_PROMPT
                else:
                    stage_prompt=STATE_PROMPTS[gate_stage]
                system=(DR_MINNA_PERSONA+build_language_block(language)+return_block
                        +'\n\n'+build_profile_block(state)
                        +'\n\n'+stage_prompt
                        +'\n\n'+build_memory_guidance_block(state)
                        +('\n\n'+longterm_block if longterm_block else ''))
            if result.context_text: system+='\n\n'+KNOWLEDGE_INSTRUCTION+'\n\n'+result.context_text

            async def _ask_llm(prompt_system: str, temperature: float = 0.3) -> str:
                async with httpx.AsyncClient(timeout=20) as client:
                    response=await client.post(os.environ['DASHSCOPE_BASE_URL']+'/chat/completions',
                        headers={'Authorization':'Bearer '+os.environ['DASHSCOPE_API_KEY']},
                        json={'model':os.environ.get('LLM_MODEL','qwen-plus'),'messages':[{'role':'system','content':prompt_system}]+conversation,
                              'max_tokens':320,'temperature':temperature})
                    response.raise_for_status()
                    return response.json()['choices'][0]['message']['content']

            # Wave 16 soft guidance: discovery/identity turns no longer read a
            # verbatim questionnaire template, so the near-greedy 0.15 would
            # only re-freeze the robotic shape — 0.45 keeps the question on the
            # pending slot while letting the model answer like a person.
            turn_temperature=0.45 if gate_stage in (sm.STAGE_2, sm.STAGE_3) else 0.3
            answer=await _ask_llm(system, temperature=turn_temperature)
            llm_ok=True
            # Spec 17: scrub citations/Markdown/AI phrases BEFORE the style gate —
            # a good answer that merely carried a citation tail must survive the
            # scrub, not the FALLBACK. Then re-check the cleaned shape.
            answer=_soften_excess_question_marks(_sanitize_spoken_reply(answer, language), gate_stage, language)
            # Shaped retry before giving up to the stage fallback. Wave 14
            # summary keeps its two retries restating the three-line card;
            # dialogue turns get ONE stage-shaped rewrite (Spec 19: a gated
            # good reply must never die on the canned refusal line) that
            # restates the stage contract in the pinned reply language.
            if summary:
                retry_system=system+'\n【小结格式（必须严格遵守）】严格输出三行，每行以「核心困扰：」「建议：」「沟通话术：」开头；'\
                                         '陈述式收尾：不要反问、不要向家长提问、不要说需要更多信息；'\
                                         '不说机器腔（「作为AI」「根据知识库」等），不提书名和任何出处，不用 Markdown 符号；'\
                                         '回复正文语言跟随上面的语言要求。'
            elif gate_stage == 'stage_1_empathy':
                if language == 'en':
                    retry_system=system+'\n[Rewrite (must follow strictly)] This is an empathy turn ONLY: restate one warm empathic line about what the parent said, '\
                                             'then gently invite them to say more. Give NO advice, NO method, NO "you could try" wording. Reply in English words only.'
                else:
                    retry_system=system+'\n【重写（必须严格遵守）】这一轮只做情绪承接：重新用一句温暖的话接住家长的情绪，再温和地引导家长多说一点。'\
                                         '严禁出现任何建议、方法、「你可以试试」「应该怎么办」这类内容。回复正文语言跟随上面的语言要求。'
            elif gate_stage in ('stage_2_discovery', 'stage_3_identity'):
                if language == 'en':
                    retry_system=system+'\n[Rewrite (must follow strictly)] First respond warmly to what the parent just said, then ask exactly ONE gentle question (the direction named in the memory block) and stop. '\
                                             'No extra questions, no advice. Reply in English words only.'
                else:
                    retry_system=system+'\n【重写（必须严格遵守）】先真诚接住对方刚说出口的内容，再顺势带出记忆块里「还想自然了解的方向」那 1 个关心的问题，全句只保留 1 个问号结尾（选项用逗号隔开），问完就收尾；'\
                                         '严禁盘问、严禁给任何建议。回复正文语言跟随上面的语言要求。'
            elif language == 'en':
                retry_system=system+'\n[Reply shape (must follow strictly)] Start with a short empathic line such as "I hear you" or "That sounds really hard"; '\
                                         'then give the everyday spoken version of one concrete action in your own words (no book titles, no sources, nothing like "according to"); '\
                                         'end with one gentle follow-up question (finish with "?"). Reply in English words only.'
            else:
                retry_system=system+'\n【回答句式（必须严格遵守）】第一句先共情接住情绪；中间只给 1 个马上能做的小动作，全程用你自己的大白话'\
                                         '（绝不说「根据」「书」「资料」「知识库」这类词，不提书名）；最后必须以一个问句结尾（用"？"）。'
            retry_budget = 2 if summary else (0 if _judgment_ran() else 1)
            for _ in range(retry_budget):
                gate_passed=style_check(answer, language, summary=summary,
                                        stage=None if summary else gate_stage)['passed']
                if gate_passed:
                    break
                answer=_soften_excess_question_marks(
                    _sanitize_spoken_reply(await _ask_llm(retry_system, temperature=turn_temperature), language),
                    gate_stage, language)
        except Exception:
            # Keep the voice turn alive with a spoken line instead of failing the pipeline.
            answer=degraded_answer
        if not isinstance(answer,str) or re.search(r'已报警|已经通知|保证治|一定有效|服用.{0,12}(毫克|mg)|我是周博士',answer): answer=fallback_answer
        elif llm_ok:
            # Dr-Zhou style gate (Spec 06/17/19): safety rules always; the
            # shape rules are stage-aware on dialogue turns (stage gate) and
            # exempt on the summary card (Wave 14 settlement). Only gates
            # fresh LLM output.
            # Wave 16: the discovery keyword-kill (_pending_slot_asked) is
            # gone — the style_check advice/question底线 still holds, and a
            # naturally worded question that misses a keyword list reaches the
            # parent instead of being replaced by a canned line.
            if not style_check(answer, language, summary=summary, stage=None if summary else gate_stage)['passed']: answer=fallback_answer
            if _contains_ai_phrase(answer):
                answer=fallback_answer
        if answer not in (fallback_answer, degraded_answer):
            # Spec 17 hard caps: zh/yue <=130 han chars, en <=75 words.
            # Wave 14: summary cards read the wider summary budget instead.
            if summary:
                if language == 'en':
                    if len(re.findall(r"[A-Za-z']+", answer)) > MAX_SUMMARY_EN_WORDS:
                        answer = fallback_answer
                elif len(_HAN_RE.findall(answer)) > MAX_SUMMARY_HAN_CHARS:
                    answer = fallback_answer
            elif language == 'en':
                words = len(re.findall(r"[A-Za-z']+", answer))
                if words > 75:
                    answer = fallback_answer
            elif len(_HAN_RE.findall(answer)) > 130:
                answer = fallback_answer
        return answer

    # Spec 18: non-stream JSON responses carry the same minna_meta block.
    if body.get('stream') is False:
        try:
            # Phase 2 (D-7): episodic recall rides the same wall clock as the book
            # retrieval; the master switch off means _recall_longterm is a no-op.
            # Phase 3 (D-3): the merged judgment runs on the same wall clock —
            # retrieval, recall and judgment are all in flight together.
            result, _recalls = await asyncio.gather(_retrieve(), _recall_longterm())
            await _take_judgment()
            result, _recalls = await _finalize_retrieval(result, _recalls)
            if state is not None:
                state.longterm_recalls=_recalls
            answer = await _generate_answer(result, summary=is_summary, stage=stage,
                                            reply_mode=reply_mode)
            if not is_summary:
                context_assembler.append_turn(session_id, 'assistant', answer)
            if state is not None:
                if decision is not None and getattr(decision, 'ok', False):
                    # Phase 3: the judged stage was applied before the answer, so
                    # the machine is already where the judgment put it — no rule
                    # advance on top of it.
                    pass
                else:
                    sm.advance(state)
                # FR-021/FR-022: durable memory + archive, same fire-and-forget contract.
                _schedule_turn_persistence(session_id, state, user, answer,
                                           _citations_payload(result), language,
                                           int((time.time()-turn_started)*1000))
            return {
                'choices': [{'index': 0, 'message': {'role': 'assistant', 'content': answer},
                             'finish_reason': 'stop'}],
                'minna_meta': _citations_payload(result),
            }
        finally:
            # F11: the turn body raised or finished — either way the judgment
            # task must not outlive it.
            await _drop_judge_task()

    async def events():
        try:
            # Real-time knowledge channel: the frontend shows the searching state
            # while :1933 is queried, then receives the structured citations before
            # any LLM sentence. Meta frames carry no speakable content; the answer
            # below still passes the Spec 17 scrub + style gates unchanged.
            # Spec 19: only the advice stage actually retrieves, so the searching
            # frame is emitted ONLY there — a missing searching frame plus an
            # empty citations frame is the observable zero-RAG signal. Summary
            # legs keep the Wave 14 two-empty-frames shape.
            if rag_allowed:
                yield _sse_meta({'stage': 'searching', 'label': SEARCHING_LABEL})
            # Phase 2 (D-7): same parallel recall as the non-stream path.
            # Phase 3 (D-3): and the merged judgment on the same wall clock.
            result, _recalls = await asyncio.gather(_retrieve(), _recall_longterm())
            await _take_judgment()
            # T-15 retirement: the SAME predicate as ``_finalize_retrieval`` keeps
            # the searching frame and the real OV calls 1:1 on every channel —
            # including a text-channel knowledge-direct turn (the machine stays
            # parked, the answer still carries the books).
            promoted = _should_promote_retrieval()
            if promoted:
                # The judgment promoted the retrieval (advice entered early, or a
                # text-channel knowledge-direct turn): the searching frame goes
                # out now, before the one extra retrieval.
                yield _sse_meta({'stage': 'searching', 'label': SEARCHING_LABEL})
            result, _recalls = await _finalize_retrieval(result, _recalls)
            if state is not None:
                state.longterm_recalls=_recalls
            yield _sse_meta(_citations_payload(result))
            answer = await _generate_answer(result, summary=is_summary, stage=stage,
                                            reply_mode=reply_mode)
            if not is_summary:
                # Phase 3 (D-4): the minna line joins the brain-owned context, so
                # the next turn (and the judgment prompt) sees it even if the
                # client never resends it.
                context_assembler.append_turn(session_id, 'assistant', answer)
            # Spec 19 BE-2: the reply is fully generated and gated under the
            # CURRENT stage — only now does the rule machine advance (and only on
            # the rule path; a valid judgment already placed the machine before
            # the answer).
            if state is not None:
                if decision is None or not getattr(decision, 'ok', False):
                    sm.advance(state)
                # FR-021/FR-022: durable memory + archive on the streamed path too.
                _schedule_turn_persistence(session_id, state, user, answer,
                                           _citations_payload(result), language,
                                           int((time.time()-turn_started)*1000))
            # Buffer and check before any audio downstream can be generated. Every
            # streamed sentence passes the same scrubber (Spec 17: sync + streamed).
            if is_summary:
                # Wave 14: the summary card is read back as text, never streamed
                # into TTS, and its three-line layout is part of the contract —
                # the per-sentence loop would strip the newlines between lines.
                spoken=_sanitize_spoken_reply(answer, language)
                if spoken:
                    event={'choices':[{'index':0,'delta':{'content':spoken},'finish_reason':None}]}
                    yield 'data: '+json.dumps(event,ensure_ascii=False)+'\n\n'
            else:
                for sentence in re.findall(r'[^。！？!?]+[。！？!?]?|[。！？!?]',answer):
                    spoken=_sanitize_spoken_reply(sentence, language)
                    if not spoken:
                        continue
                    event={'choices':[{'index':0,'delta':{'content':spoken},'finish_reason':None}]}
                    yield 'data: '+json.dumps(event,ensure_ascii=False)+'\n\n'
            yield 'data: '+json.dumps({'choices':[{'index':0,'delta':{},'finish_reason':'stop'}]})+'\n\n'
            yield 'data: [DONE]\n\n'
        finally:
            # F11: covers the happy path (task already consumed and done) and
            # an aborted stream alike — no orphaned judgment call either way.
            await _drop_judge_task()
    return StreamingResponse(events(),media_type='text/event-stream')


def _sse_answer_stream(answer: str, language: str) -> StreamingResponse:
    """Emergency short-circuit stream: speakable line only, zero meta frames."""
    async def events():
        for sentence in re.findall(r'[^。！？!?]+[。！？!?]?|[。！？!?]',answer):
            spoken=_sanitize_spoken_reply(sentence, language)
            if not spoken:
                continue
            event={'choices':[{'index':0,'delta':{'content':spoken},'finish_reason':None}]}
            yield 'data: '+json.dumps(event,ensure_ascii=False)+'\n\n'
        yield 'data: '+json.dumps({'choices':[{'index':0,'delta':{},'finish_reason':'stop'}]})+'\n\n'
        yield 'data: [DONE]\n\n'
    return StreamingResponse(events(),media_type='text/event-stream')
