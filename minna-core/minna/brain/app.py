"""Local voice brain. Dr Minna spoken companion with weighted OpenViking retrieval.

Spec 17 (Wave 12) redlines implemented here:
- Zero citation surface: no viking:// URIs, no book titles, no reference tail —
  retrieval results are context-only and every emitted sentence passes
  ``_sanitize_spoken_reply`` (sync and streamed alike).
- Dr-Zhou persona: warm old-friend voice chat, empathy -> one concrete action ->
  one light follow-up question, hard spoken-length caps, AI-phrase blacklist.
- Trilingual: ``X-Minna-Language`` header or body ``language`` pins zh-CN/yue/en;
  yue forces authentic colloquial Cantonese characters.
"""
import asyncio
import hashlib
import json
import os
import re
import time
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse

from minna.brain.knowledge import (
    RetrievalResult,
    SEARCHING_LABEL,
    _citations_payload,
    build_retrieval_query,
    retrieve_context_deep,
)
from minna.brain.prompts import (
    AI_PHRASE_BLACKLIST,
    MAX_SUMMARY_EN_WORDS,
    MAX_SUMMARY_HAN_CHARS,
    build_language_block,
    build_return_context_block,
    build_style_rules_block,
    build_summary_rules_block,
    normalize_language,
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
                if not dr_hits:
                    # Spec 17: first query missed the Dr-Zhou library -> one
                    # dedicated boost re-query, merged ahead of the first pass.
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


@app.post('/v1/chat/completions')
async def chat(request: Request):
    if request.headers.get('authorization') != 'Bearer '+os.environ['BRAIN_INTERNAL_TOKEN']:
        raise HTTPException(401, 'Unauthorized')
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, 'Invalid JSON') from None
    if not isinstance(body, dict): raise HTTPException(400, 'Invalid body')
    messages=body.get('messages',[])
    if not isinstance(messages,list) or any(not isinstance(m,dict) or not isinstance(m.get('content',''),str) for m in messages): raise HTTPException(400,'Invalid messages')
    conversation=[{'role':m['role'],'content':str(m.get('content',''))[:3000]} for m in messages[-24:] if m.get('role') in ('user','assistant')]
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
    if re.search(r'自杀|自傷|自伤|杀死|正在受虐|想死|suicide|kill myself',user,re.I):
        answer=EMERGENCIES[language]
        # M14 linkage: report the high-risk turn to the duty desk. Fire-and-forget —
        # never blocks the emergency spoken line, and logs nothing but ids/codes.
        asyncio.ensure_future(_report_internal_alert(parent_user_id, str(body.get('session_id') or '')))
        return _sse_answer_stream(answer, language)

    # Spec 18: multi-turn query rewrite (short/anaphora turns fuse prior user
    # turns; zero extra LLM latency) then the concurrent L0→L1→L2 drill-down.
    # Wave 14: the summary leg carries a whole transcript, not a question —
    # retrieval would only add noise, so it is skipped entirely.
    is_summary = channel == 'summary'
    query, rewritten = build_retrieval_query(conversation)

    async def _retrieve() -> RetrievalResult:
        if is_summary:
            return RetrievalResult()
        try:
            # Module attrs are read at call time so tests can monkeypatch the
            # ladder routing exactly like the legacy retrieve_context path.
            return await retrieve_context_deep(
                query, channel=channel, rewritten=rewritten,
                ov_selfhost_base=OV_SELFHOST_BASE, ov_base=OV_BASE, ov_key=OV_KEY,
                kb_fallback_mode=KB_FALLBACK_MODE, core_base=CORE_BASE,
                latency_log=OV_LATENCY_LOG)
        except Exception:
            # Retrieval must never break the answer path.
            return RetrievalResult(rewritten_query=rewritten)

    async def _generate_answer(result: RetrievalResult, summary: bool = False) -> str:
        fallback_answer=FALLBACKS[language]
        degraded_answer=DEGRADES[language]
        llm_ok=False
        try:
            # M8 return-greeting continuity is conversational glue; it must not
            # leak into the read-back summary card, so summary skips the fetch.
            return_block='' if summary else await _fetch_return_block(parent_user_id)
            # Spec 06/17: style rules teach the exact shape the post-generation
            # gate expects (empathy opener + follow-up); the language block pins
            # the trilingual spoken standard. Wave 14: the summary leg swaps in
            # SUMMARY_RULES_PROMPT — the spoken SYSTEM teaches empathy opener ->
            # one action -> closing follow-up question, the exact shape the
            # summary card must NOT have, so it would re-create the prompt/gate
            # conflict that dropped every real summary onto the fallback line.
            if summary:
                system=build_summary_rules_block()+build_language_block(language)
            else:
                system=SYSTEM+build_language_block(language)+return_block+'\n\n'+build_style_rules_block()
            if result.context_text: system+='\n\n'+KNOWLEDGE_INSTRUCTION+'\n\n'+result.context_text

            async def _ask_llm(prompt_system: str) -> str:
                async with httpx.AsyncClient(timeout=20) as client:
                    response=await client.post(os.environ['DASHSCOPE_BASE_URL']+'/chat/completions',
                        headers={'Authorization':'Bearer '+os.environ['DASHSCOPE_API_KEY']},
                        json={'model':os.environ.get('LLM_MODEL','qwen-plus'),'messages':[{'role':'system','content':prompt_system}]+conversation,
                              'max_tokens':320,'temperature':0.3})
                    response.raise_for_status()
                    return response.json()['choices'][0]['message']['content']

            answer=await _ask_llm(system)
            llm_ok=True
            # Spec 17: scrub citations/Markdown/AI phrases BEFORE the style gate —
            # a good answer that merely carried a citation tail must survive the
            # scrub, not the FALLBACK. Then re-check the cleaned shape.
            answer=_sanitize_spoken_reply(answer, language)
            # Spec 06 gate often trips on fresh output; give the model up to two
            # shaped retries (explicit empathy-opener + closing question) before
            # the gate below gives up to FALLBACK. Keeps the spoken turn alive.
            # The shape instruction is written in the pinned reply language: a
            # Chinese-only retry prompt steers en turns back into Mandarin
            # (Wave 12 production regression — en questions answered in
            # Chinese), so English gets its own wording. Wave 14: the summary
            # leg retries restate the three-line card instead of the spoken
            # shape (the reply body itself still follows the language pin).
            if summary:
                retry_system=system+'\n【小结格式（必须严格遵守）】严格输出三行，每行以「核心困扰：」「建议：」「沟通话术：」开头；'\
                                         '陈述式收尾：不要反问、不要向家长提问、不要说需要更多信息；'\
                                         '不说机器腔（「作为AI」「根据知识库」等），不提书名和任何出处，不用 Markdown 符号；'\
                                         '回复正文语言跟随上面的语言要求。'
            elif language == 'en':
                retry_system=system+'\n[Reply shape (must follow strictly)] Start with a short empathic line such as "I hear you" or "That sounds really hard"; '\
                                         'then give the everyday spoken version of one concrete action (no book titles, no sources); '\
                                         'end with one gentle follow-up question (finish with "?"). Reply in English words only.'
            else:
                retry_system=system+'\n【回答句式（必须严格遵守）】第一句必须以"我理解"或"这确实不容易"这类共情开头；'\
                                         '中间只给方法的生活口语版本（不提书名和任何出处）；最后必须以一个问句结尾（用"？"）。'
            for _ in range(2):
                if style_check(answer, language, summary=summary)['passed']:
                    break
                answer=_sanitize_spoken_reply(await _ask_llm(retry_system), language)
        except Exception:
            # Keep the voice turn alive with a spoken line instead of failing the pipeline.
            answer=degraded_answer
        if not isinstance(answer,str) or re.search(r'已报警|已经通知|保证治|一定有效|服用.{0,12}(毫克|mg)|我是周博士',answer): answer=fallback_answer
        elif llm_ok:
            # Dr-Zhou style gate (Spec 06/17): empathy-first, one follow-up
            # question, spoken length, no labels, no diagnosis, no AI phrases.
            # Only gates fresh LLM output. Wave 14: summary requests keep the
            # safety/content rules but exempt the spoken shape (empathy opener
            # + closing follow-up question) and use the wider summary budget.
            if not style_check(answer, language, summary=summary)['passed']: answer=fallback_answer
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
        answer = await _generate_answer(result, summary=is_summary)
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
        # Summary legs skip retrieval, so both meta frames carry empty data.
        yield _sse_meta({'stage': 'searching', 'label': SEARCHING_LABEL})
        result = await _retrieve()
        yield _sse_meta(_citations_payload(result))
        answer = await _generate_answer(result, summary=is_summary)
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
