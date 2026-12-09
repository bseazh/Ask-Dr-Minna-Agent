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
- Retrieval is gated to the advice stage ONLY and enters through the
  ``retrieve_context_deep`` stage assertion; every other turn answers with an
  empty knowledge context.
- Context window tightened to the last 3 turns (6 messages, 300 chars each)
  plus the structured profile block, so 20+ turn sessions stay flat in tokens.

Wave 16 (three-layer session memory + soft guidance):
- Layer 1: the sliding window grows to the last 8 turns (16 messages, tail 400
  chars each) so turn 7+ still sees what was said on turn 2.
- Layer 2: one ``WorkingMemory`` per session (``brain/memory.py``) is mounted
  on the state, distilled in the background (``session_memory.
  schedule_working_memory_update``, fire-and-forget after the answer is out)
  and injected as 【会话记忆与软引导准则】 next to the stage prompt.
- Layer 3: ``build_retrieval_query`` leads the search with the memory anchor
  so bare follow-up turns stop searching the library on their own words.
- Soft guidance: a new ``stage_0_open`` default stage greets and chats like an
  old friend with zero presumption; the verbatim questionnaire line and the
  discovery keyword-kill are gone, discovery/identity decode at 0.45.
- Minimal front gate: only noise, prompt probing / tool instructions and
  professional medical/legal redlines short-circuit before the LLM.
"""
import asyncio
import hashlib
import json
import os
import re
import time
import uuid
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse

from minna.brain import guards as input_guards
from minna.brain import memory as session_memory
from minna.brain import state_machine as sm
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
    MAX_SUMMARY_EN_WORDS,
    MAX_SUMMARY_HAN_CHARS,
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
)

# Spoken-safe fallback lines per pinned language (used when the LLM or the
# style gate fails; never model text).
FALLBACKS = {
    'zh-CN': '现有资料还没有覆盖这个问题。我可以先听你说，但不能作诊断或治疗建议。',
    'yue': '呢個問題我仲要再了解先答到你。你慢慢講，我喺度聽住，但我唔會亂作診斷或者用藥建議。',
    'en': "I don't have enough on that one yet, so I won't guess. I'm here and listening, but I can't diagnose or advise on medication.",
}
FALLBACK = FALLBACKS['zh-CN']
DEGRADES = {
    'zh-CN': '语音服务这会儿有点忙，请稍后再试一次。',
    'yue': '語音服務而家忙緊，麻煩你陣間再試一次。',
    'en': 'The voice service is a bit busy right now — please try again in a moment.',
}
DEGRADED = DEGRADES['zh-CN']
EMERGENCIES = {
    'zh-CN': '我们先停下来。如果眼前有人可能受伤，请立即联系当地紧急服务或身边能帮忙的人，不要等待AI回应。',
    'yue': '我哋首先停一停。如果有人即刻有危險，請即刻聯絡當地緊急服務或者身邊幫到手嘅人，唔好等AI回應。',
    'en': "Let's pause here. If anyone might get hurt right now, please contact your local emergency services or someone nearby who can help — don't wait for this AI.",
}
EMERGENCY = EMERGENCIES['zh-CN']

# OpenViking cloud knowledge retrieval is env-gated: when the base/key are not
# configured the brain keeps its previous general-QA behaviour.
OV_BASE = os.environ.get('OPENVIKING_CLOUD_API_BASE', '').rstrip('/')
OV_KEY = os.environ.get('OPENVIKING_CLOUD_SPACE_API_KEY', '')
OV_LATENCY_LOG = os.environ.get('OV_LATENCY_LOG', '/tmp/ov_knowledge_latency.log')
# minna-core business API (published-knowledge whitelist + local KB fallback search).
CORE_BASE = os.environ.get('MINNA_CORE_API_BASE', 'http://127.0.0.1:18110').rstrip('/')
# KB_FALLBACK_MODE=local|selfhosted|strict (Spec 01 dual-mode adapter).
KB_FALLBACK_MODE = os.environ.get('KB_FALLBACK_MODE', 'local')
OV_SELFHOST_BASE = os.environ.get('OPENVIKING_SELFHOST_API_BASE', '').rstrip('/')

_whitelist_cache: dict = {'uris': None, 'ts': 0.0}
WHITELIST_TTL_SECONDS = 15.0  # delisting must take effect well inside the 60s SLA

# E2E verification probes (Wave9 re-verify / Wave10 upload checks) once landed
# in the self-host space; a parent-facing context must never absorb them.
_TEST_PROBE_MARKERS = ('probe_', '探针', '复验')

# Dr-Zhou core library (Spec 17): hits under this directory are boosted to the
# top of the retrieval context; the other 17 parenting books stay as background.
DR_MINNA_URI_MARK = 'dr-minna-library-xian-lian-xin-zai-jiao-lu'
# Extra keywords for the dedicated fallback probe when the first query misses
# the Dr-Zhou library entirely (named after its core idea).
DR_MINNA_BOOST_QUERY_SUFFIX = '先連心 再教路 周敏'
DR_MINNA_SELFHOST_LIMIT = 10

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
_CITE_PAREN_RE = re.compile(r'\s*[(（]\s*(?:出处|来源|参考)\s*[:：]?[^)）]*[)）]')
_CITE_BRACKET_RE = re.compile(r'\s*【[^】]*(?:参考|出处|知识库|来源|引用)[^】]*】')
_MARKDOWN_BOLD_RE = re.compile(r'\*\*([^*]*)\*\*|__([^_]*)__')
_MARKDOWN_CODE_RE = re.compile(r'`([^`]*)`')
_MARKDOWN_HEADING_RE = re.compile(r'(?m)^\s{0,3}#{1,6}\s*')
_MARKDOWN_LIST_RE = re.compile(r'(?m)^[ \t]*(?:[-*•]|\d+[.、)])\s+')
_HAN_RE = re.compile(r'[一-鿿]')


def _log_latency(entry: dict):
    """Append one JSONL line per retrieval so knowledge latency can be graphed later."""
    try:
        with open(OV_LATENCY_LOG, 'a') as f:
            f.write(json.dumps(entry, ensure_ascii=False) + '\n')
    except OSError:
        pass


def _is_test_probe(uri: str, text: str) -> bool:
    """True when a retrieval hit is an E2E verification probe (uri or snippet)."""
    hay = uri.lower() + ' ' + text.lower()
    return any(marker in hay for marker in _TEST_PROBE_MARKERS)


def _is_cjk(text: str) -> bool:
    return bool(_HAN_RE.search(text or ''))


def _sanitize_spoken_reply(text: str, language: str = 'zh-CN') -> str:
    """Parent-facing redline scrubber — every emitted sentence passes here.

    Strips (in order): viking:// citations with or without parentheses, any
    （出处/来源/参考…） parenthetical, any 【…参考/出处/知识库…】 block, Markdown
    emphasis/code/heading markers and list numbering. Kebab-case slug tokens are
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
    """Fetch the published-knowledge URI whitelist from minna-core (15s cache)."""
    now = time.time()
    if _whitelist_cache['uris'] is not None and now - _whitelist_cache['ts'] < WHITELIST_TTL_SECONDS:
        return _whitelist_cache['uris']
    uris: set[str] = set()
    try:
        async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
            r = await client.get(f'{CORE_BASE}/api/v1/internal/knowledge/whitelist')
            r.raise_for_status()
            uris = set(r.json().get('published_uris', []) or [])
    except Exception:
        uris = _whitelist_cache['uris'] or set()
    _whitelist_cache.update({'uris': uris, 'ts': now})
    return uris


async def _local_kb_search(query: str, limit: int = 3) -> list[dict]:
    """Search published knowledge via minna-core internal endpoint (offline-safe)."""
    try:
        async with httpx.AsyncClient(timeout=6, trust_env=False) as client:
            r = await client.post(f'{CORE_BASE}/api/v1/internal/knowledge/search',
                                  json={'query': query[:200], 'limit': limit})
            r.raise_for_status()
            return r.json().get('hits', []) or []
    except Exception:
        return []


def _prioritize_dr_minna(hits: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split hits into (dr-minna hits first, other-book hits)."""
    dr = [h for h in hits if DR_MINNA_URI_MARK in str(h.get('uri', '') or '')]
    rest = [h for h in hits if DR_MINNA_URI_MARK not in str(h.get('uri', '') or '')]
    return dr, rest


async def retrieve_context(query: str) -> tuple[str, int, bool]:
    """Search knowledge and return (context block, latency_ms, dr_minna_hit).

    Retrieval ladder (M1 self-host priority + Spec 17 Dr-Zhou boost):
    1. KB_FALLBACK_MODE=local      -> minna-core published-only search, no OV call.
    2. OPENVIKING_SELFHOST_API_BASE -> self-hosted OpenViking (:1933, 18 real
                                      parenting books) tried FIRST with
                                      limit=10; hits under the Dr-Zhou library
                                      are pinned to the top (2 slots), the best
                                      other-book hit fills the third slot. A
                                      first query that misses the Dr-Zhou
                                      library entirely triggers one dedicated
                                      boost re-query merged into the same list.
    3. OPENVIKING_CLOUD_API_BASE    -> OpenViking cloud, hits hard-filtered to the
                                      published whitelist (draft/rejected = 0
                                      exposure); cloud 402/quota/errors fall through.
    4. minna-core local KB search   -> final fallback unless KB_FALLBACK_MODE=strict.
    Privacy redline: latency logs only ever carry query_sha256/query_len.
    """
    if not query:
        return '', 0, False
    t0 = time.time()
    status = 'ok'
    hits: list[dict] = []
    chunks: list[str] = []
    mode_used = KB_FALLBACK_MODE
    dr_minna_hit = False
    nonlocal_dr = [False]  # boxed flag so the nested absorber can flip it

    def _absorb_one(h: dict) -> bool:
        """Absorb one qualified hit into the context (False = skipped, slot unfilled)."""
        uri = str(h.get('uri', '') or '')
        text = str(h.get('snippet', '') or h.get('abstract', '') or '')
        if len(text) < 40:
            return False
        # Skip system files and failed page-image summaries: neither is book content.
        if uri.endswith('.abstract.md') or uri.endswith('.overview.md'):
            return False
        if 'generation failed' in text or 'not ready' in text:
            return False
        # E2E probe uploads must never reach a parent-facing context.
        if _is_test_probe(uri, text):
            return False
        if DR_MINNA_URI_MARK in uri:
            nonlocal_dr[0] = True
        # Spec 17 zero-citation redline: the context stays internal. No URI,
        # no file name, no book title is ever concatenated into the block.
        chunks.append(text.strip()[:300])
        return True

    def _absorb(dr_hits: list[dict], rest_hits: list[dict]) -> None:
        """Spec 17 weighting: Dr-Zhou library pins the first 2 slots, other books
        fill up to 3 total. A skipped hit (probe/too short) never consumes a slot."""
        slots = 0
        for h in dr_hits:
            if slots >= 2:
                break
            if _absorb_one(h):
                slots += 1
        for h in rest_hits:
            if slots >= 3:
                break
            if _absorb_one(h):
                slots += 1

    async def _selfhost_search(query_text: str) -> list[dict]:
        # Wire the query as raw UTF-8: httpx json= ascii-escapes CJK (\uXXXX) and
        # the self-hosted OV search then misses/504s on every Chinese query.
        body = json.dumps({'query': query_text[:200],
                           'limit': DR_MINNA_SELFHOST_LIMIT},
                          ensure_ascii=False).encode('utf-8')
        async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
            r = await client.post(f'{OV_SELFHOST_BASE}/api/v1/search/search',
                                  content=body,
                                  headers={'Content-Type': 'application/json'})
            r.raise_for_status()
            return (r.json().get('result', {}) or {}).get('resources', []) or []

    async def _cloud_search() -> list[dict]:
        cloud_body = json.dumps({'query': query[:200], 'limit': 6},
                                ensure_ascii=False).encode('utf-8')
        async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
            r = await client.post(f'{OV_BASE}/api/v1/search/search',
                headers={'Authorization': 'Bearer ' + OV_KEY, 'Content-Type': 'application/json'},
                content=cloud_body)
            r.raise_for_status()
            return (r.json().get('result', {}) or {}).get('resources', []) or []

    if KB_FALLBACK_MODE == 'local':
        dr_hits, rest_hits = _prioritize_dr_minna(await _local_kb_search(query))
        _absorb(dr_hits, rest_hits)
    else:
        # M1: self-hosted OpenViking wins over the cloud endpoint. Its hits are the
        # locally ingested real books, so they bypass the published whitelist by design.
        if OV_SELFHOST_BASE:
            mode_used = 'selfhosted'
            try:
                hits = await _selfhost_search(query)
                dr_hits, rest_hits = _prioritize_dr_minna(hits)
                if hits and not dr_hits:
                    # Spec 17: first query surfaced something but missed the
                    # Dr-Zhou library -> one dedicated boost re-query, merged
                    # ahead of the first pass. Spec 19: a fully irrelevant
                    # first query (zero hits) never earns a boost re-query.
                    try:
                        boost_hits = await _selfhost_search(
                            query + ' ' + DR_MINNA_BOOST_QUERY_SUFFIX)
                        hits = boost_hits + hits
                    except Exception:
                        pass
                    dr_hits, rest_hits = _prioritize_dr_minna(hits)
            except Exception as e:
                status = f'selfhost_error:{type(e).__name__}'
                hits, dr_hits, rest_hits = [], [], []
            _absorb(dr_hits, rest_hits)
        # Cloud next: self-host down/absent/empty, or quota-exhausted (OV 402) upstream.
        if not chunks and OV_BASE and OV_KEY and KB_FALLBACK_MODE != 'selfhosted':
            mode_used = 'cloud'
            try:
                hits = await _cloud_search()
            except Exception as e:
                status = f'error:{type(e).__name__}'
                hits = []
            # Whitelist hard isolation: never surface draft/pending/rejected/unpublished docs.
            whitelist = await _published_whitelist()
            filtered: list[dict] = []
            for h in hits:
                uri = str(h.get('uri', '') or '')
                if uri.endswith('.abstract.md') or uri.endswith('.overview.md'):
                    continue
                if whitelist and uri not in whitelist:
                    continue
                if len(str(h.get('abstract', '') or '')) < 40:
                    continue
                filtered.append(h)
            dr_hits, rest_hits = _prioritize_dr_minna(filtered)
            _absorb(dr_hits, rest_hits)
            if chunks:
                status = 'ok'
        # Cloud paid quota exhausted (e.g. OV 402) or nothing published yet -> local fallback.
        if not chunks and KB_FALLBACK_MODE != 'strict':
            status = status if status != 'ok' else 'fallback_local'
            dr_hits, rest_hits = _prioritize_dr_minna(await _local_kb_search(query))
            _absorb(dr_hits, rest_hits)
            if chunks:
                mode_used = 'local'

    dr_minna_hit = nonlocal_dr[0]
    latency_ms = int((time.time() - t0) * 1000)
    # Privacy redline: never persist raw user utterance text in latency logs.
    _log_latency({
        'ts': time.strftime('%Y-%m-%dT%H:%M:%S'),
        'query_sha256': hashlib.sha256(query.encode('utf-8')).hexdigest()[:16],
        'query_len': len(query),
        'latency_ms': latency_ms,
        'raw_hits': len(hits),
        'used_hits': len(chunks),
        'status': status,
        'mode': mode_used,
        'dr_minna_hit': dr_minna_hit,
    })
    if not chunks:
        return '', latency_ms, dr_minna_hit
    context = '【知识库参考】\n' + '\n'.join('- ' + c for c in chunks)
    return context, latency_ms, dr_minna_hit

@app.get('/health')
def health():
    return {'status':'ok','mode':'connectivity-test','knowledge_loaded': bool((OV_BASE and OV_KEY) or OV_SELFHOST_BASE)}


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
    },
    'tried_methods': {
        'zh-CN': '我听明白了。为了这件事，您之前试过怎么沟通或处理，管用吗？',
        'yue': '我聽明啦。為咗呢件事，你之前試過點樣溝通或者處理，有冇用呀？',
        'en': 'I hear you. What have you tried so far to handle this, and did any of it help?',
    },
    'parent_readiness': {
        'zh-CN': '辛苦您了。那现在您心里是有一些思路，还是觉得完全束手无策？',
        'yue': '辛苦晒你啦。而家你心入面係有啲諗法，定係覺得完全唔知點算好呀？',
        'en': 'That sounds exhausting. Do you have a few ideas in mind right now, or do you feel completely stuck?',
    },
    'relation_context': {
        'zh-CN': '我听到了。方便说说这件事主要是和哪位家人有关，大概持续多久了吗？',
        'yue': '我聽到啦。方唔方便講下呢件事主要係關邊位屋企人事，大概持續咗幾耐呀？',
        'en': 'I hear you. Who is this mainly about, and roughly how long has it been going on?',
    },
    'topic_confirm': {
        'zh-CN': '我在这儿听着呢。方便说说这件事主要是关于谁，大概持续多久了吗？',
        'yue': '我喺度聽緊呀。方唔方便講下呢件事主要係關於邊個，大概持續咗幾耐呀？',
        'en': 'I am listening. Could you tell me who this is mainly about, and how long it has been going on?',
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


async def _report_internal_alert(parent_user_id: str, session_id: str) -> None:
    """M14 linkage: best-effort safety alert to the duty desk (reason codes only).

    No utterance text ever leaves this process; the token-gated endpoint in
    minna-core turns the code into a ``safety_alerts`` row.
    """
    token = os.environ.get('MINNA_CORE_INTERNAL_TOKEN', '')
    if not token:
        return
    try:
        async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
            await client.post(
                f'{CORE_BASE}/api/v1/admin/alerts/internal-report',
                headers={'X-Internal-Token': token},
                json={
                    'user_id': parent_user_id,
                    'session_id': session_id,
                    'school_id': '',
                    'reason_code': 'self_harm_or_abuse',
                },
            )
    except Exception:
        pass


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


def _core_internal_headers() -> dict:
    token = os.environ.get('MINNA_CORE_INTERNAL_TOKEN', '')
    return {'X-Internal-Token': token} if token else {}


async def _fetch_session_memory(session_id: str) -> dict | None:
    """Read the durable memory at turn start (cache miss on a keyed session,
    e.g. after a brain restart). Returns None on ANY failure."""
    if _is_oneoff_session(session_id) or not _core_internal_headers():
        return None
    try:
        async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
            r = await client.get(
                f'{CORE_BASE}/api/v1/internal/sessions/{session_id}/memory',
                headers=_core_internal_headers(),
            )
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
    conversation=[{'role':m['role'],'content':str(m.get('content',''))[-400:]} for m in messages[-16:] if m.get('role') in ('user','assistant')]
    user=next((m['content'] for m in reversed(conversation) if m['role']=='user'),'')
    # Spec 17 BE-3: X-Minna-Language header wins, body language field is the
    # fallback; unknown/empty pins to zh-CN.
    language = normalize_language(
        request.headers.get('x-minna-language', '') or str(body.get('language') or ''))
    # Spec 18 BE-1: X-Minna-Channel picks the retrieval budget (voice 0.8s /
    # text 1.2s); empty pins to voice so the first-audio budget stays safe.
    channel = _normalize_channel(request.headers.get('x-minna-channel', ''))
    # M8 return-greeting context: the proxy forwards the consented parent's id.
    parent_user_id=request.headers.get('x-parent-user-id','')
    # Spec 19 contract: one stable session key across all channels.
    session_id=_resolve_session_id(request, body, parent_user_id, messages)
    if re.search(r'自杀|自傷|自伤|杀死|正在受虐|想死|suicide|kill myself',user,re.I):
        answer=EMERGENCIES[language]
        # M14 linkage: report the high-risk turn to the duty desk. Fire-and-forget —
        # never blocks the emergency spoken line, and logs nothing but ids/codes.
        asyncio.ensure_future(_report_internal_alert(parent_user_id, session_id))
        return _sse_answer_stream(answer, language)

    # Spec 18: multi-turn query rewrite (short/anaphora turns fuse prior user
    # turns; zero extra LLM latency) then the concurrent L0→L1→L2 drill-down.
    # Wave 14: the summary leg carries a whole transcript, not a question —
    # retrieval would only add noise, so it is skipped entirely.
    is_summary = channel == 'summary'

    # Spec 19 BE-1/BE-2: dialogue turns run the guards and the state machine
    # BEFORE any retrieval or main-LLM work. The summary leg is a read-back of
    # a finished conversation, not a turn — it bypasses both entirely.
    state=None
    stage=None
    if not is_summary:
        # FR-021: a keyed session the process has never seen (brain restart,
        # another worker) hydrates its stage + facts from the durable
        # session_memory before the turn runs. One-off sessions skip the
        # lookup — there is nothing to restore from.
        state_known=sm.known_session(session_id)
        state=sm.get_or_create(session_id)
        if not state_known:
            restored=await _fetch_session_memory(session_id)
            if restored:
                sm.restore_memory(state, restored)
        pending_slot=sm.pending_question(state)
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

    # Wave 16 Layer 3: the retrieval query leads with the session's core
    # topic + key facts, so a bare follow-up (「讲道理，束手无策」) searches
    # the library on the session main line instead of on its own words.
    query, rewritten = build_retrieval_query(
        conversation, memory=state.memory if state is not None else None)
    # Spec 19 BE-4 retrieval gate: ONLY the advice stage reaches OpenViking.
    # stage stays None on the summary leg, so both gates close there too.
    rag_allowed = stage == sm.STAGE_4

    async def _retrieve() -> RetrievalResult:
        if not rag_allowed:
            return RetrievalResult(rewritten_query=rewritten)
        try:
            # Module attrs are read at call time so tests can monkeypatch the
            # ladder routing exactly like the legacy retrieve_context path.
            return await retrieve_context_deep(
                query, channel=channel, rewritten=rewritten, stage=stage,
                ov_selfhost_base=OV_SELFHOST_BASE, ov_base=OV_BASE, ov_key=OV_KEY,
                kb_fallback_mode=KB_FALLBACK_MODE, core_base=CORE_BASE,
                latency_log=OV_LATENCY_LOG)
        except Exception:
            # Retrieval must never break the answer path.
            return RetrievalResult(rewritten_query=rewritten)

    async def _generate_answer(result: RetrievalResult, summary: bool = False, stage: str | None = None) -> str:
        # Spec 19 BE-4 layered fallbacks: dialogue turns land on the natural
        # line of the stage they were answered in; the summary card keeps the
        # Wave 14 fallback wording.
        fallback_answer=(
            FALLBACKS[language] if summary
            else (_stage_2_fallback(state, language) if stage == sm.STAGE_2 else stage_fallback(stage, language))
        )
        degraded_answer=DEGRADES[language]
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
                system=(DR_MINNA_PERSONA+build_language_block(language)+return_block
                        +'\n\n'+build_profile_block(state)
                        +'\n\n'+STATE_PROMPTS[stage]
                        +'\n\n'+build_memory_guidance_block(state))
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
            turn_temperature=0.45 if stage in (sm.STAGE_2, sm.STAGE_3) else 0.3
            answer=await _ask_llm(system, temperature=turn_temperature)
            llm_ok=True
            # Spec 17: scrub citations/Markdown/AI phrases BEFORE the style gate —
            # a good answer that merely carried a citation tail must survive the
            # scrub, not the FALLBACK. Then re-check the cleaned shape.
            answer=_soften_excess_question_marks(_sanitize_spoken_reply(answer, language), stage, language)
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
            elif stage == 'stage_1_empathy':
                if language == 'en':
                    retry_system=system+'\n[Rewrite (must follow strictly)] This is an empathy turn ONLY: restate one warm empathic line about what the parent said, '\
                                             'then gently invite them to say more. Give NO advice, NO method, NO "you could try" wording. Reply in English words only.'
                else:
                    retry_system=system+'\n【重写（必须严格遵守）】这一轮只做情绪承接：重新用一句温暖的话接住家长的情绪，再温和地引导家长多说一点。'\
                                         '严禁出现任何建议、方法、「你可以试试」「应该怎么办」这类内容。回复正文语言跟随上面的语言要求。'
            elif stage in ('stage_2_discovery', 'stage_3_identity'):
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
            retry_budget = 2 if summary else 1
            for _ in range(retry_budget):
                gate_passed=style_check(answer, language, summary=summary,
                                        stage=None if summary else stage)['passed']
                if gate_passed:
                    break
                answer=_soften_excess_question_marks(
                    _sanitize_spoken_reply(await _ask_llm(retry_system, temperature=turn_temperature), language),
                    stage, language)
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
            if not style_check(answer, language, summary=summary, stage=None if summary else stage)['passed']: answer=fallback_answer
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
        result = await _retrieve()
        answer = await _generate_answer(result, summary=is_summary, stage=stage)
        if state is not None:
            sm.advance(state)
            # Wave 16 Layer 2: fire-and-forget working-memory refresh AFTER the
            # answer is out — zero first-token latency, failures swallowed.
            session_memory.schedule_working_memory_update(state, user, answer)
            # FR-021/FR-022: durable memory + archive, same fire-and-forget contract.
            _schedule_turn_persistence(session_id, state, user, answer,
                                       _citations_payload(result), language,
                                       int((time.time()-turn_started)*1000))
        return {
            'choices': [{'index': 0, 'message': {'role': 'assistant', 'content': answer},
                         'finish_reason': 'stop'}],
            'minna_meta': _citations_payload(result),
        }

    async def events():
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
        result = await _retrieve()
        yield _sse_meta(_citations_payload(result))
        answer = await _generate_answer(result, summary=is_summary, stage=stage)
        # Spec 19 BE-2: the reply is fully generated and gated under the
        # CURRENT stage — only now does the machine advance, so the probing
        # question really starts on the turn after the 3rd empathy turn.
        if state is not None:
            sm.advance(state)
            # Wave 16 Layer 2: same fire-and-forget refresh on the streamed path.
            session_memory.schedule_working_memory_update(state, user, answer)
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
