"""Local voice brain. General Q&A via LLM with optional OpenViking knowledge retrieval."""
import asyncio
import hashlib
import json
import os
import re
import time
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse

from minna.brain.prompts import build_return_context_block, build_style_rules_block, style_check

app = FastAPI()
SYSTEM = ('你是Ask Dr Minna的AI助手Minna。当前未加载已审核的医学知识库，'
          '可以用通用常识自然地闲聊和回答问题，语气亲切、适合语音播报。'
          '涉及诊断、治疗、用药、剂量的医疗决策：不给确定性建议，说明专业资料尚未覆盖，建议咨询医生。'
          '紧急安全情况优先引导联系当地紧急服务或身边能帮忙的人，不要等待AI回应。'
          '不索要个人资料，不声称已通知人员或报警，不自称真人医生。输出纯口语，一般不超过150个汉字。')
KNOWLEDGE_INSTRUCTION = ('回答时优先使用下方【知识库参考】中的育儿资料（来自已审核的育儿书籍），'
                         '结合参考内容用口语作答；参考内容没有覆盖的部分可以用通用常识补充，但不要编造书中没有的说法。'
                         '参考条目里的(出处: viking://...)是内部路径：绝对不要读出、复述或在回答里出现URI、路径或英文目录代号；'
                         '来源书名会由系统统一附在回答末尾，正文里只需自然说明方法来自书里的做法。')
FALLBACK = '现有资料还没有覆盖这个问题。我可以先听你说，但不能作诊断或治疗建议。'
DEGRADED = '语音服务这会儿有点忙，请稍后再试一次。'
EMERGENCY = '我们先停下来。如果眼前有人可能受伤，请立即联系当地紧急服务或身边能帮忙的人，不要等待AI回应。'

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

BOOKS_ROOT = 'viking://resources/parenting-books/'
# Friendly Chinese titles for the 18 core parenting books ingested on :1933
# (the OpenViking manifest titles are English/verbose). Parents must never
# hear an English slug, so this builtin table is authoritative and any
# OPENVIKING_BOOKS_MANIFEST only contributes unknown extra slugs.
BOOK_TITLES_ZH: dict[str, str] = {
    'dr-minna-library-xian-lian-xin-zai-jiao-lu': '《先连心，再教路》',
    'no-drama-discipline': '《平息戏剧化管教》',
    'how-to-talk-so-kids-will-listen': '《如何说孩子才会听》',
    'the-explosive-child-6e': '《易怒的孩子》',
    'the-whole-brain-child': '《全脑教养法》',
    'boundaries-with-teens': '《为青少年立界限》',
    'iy-control-upsetting-thoughts': '《掌控烦躁念头》',
    'iy-regulate-emotion': '《帮孩子学会调节情绪》',
    'iy-ignore': '《刻意忽视法》',
    'iy-limit-setting': '《给孩子立界限》',
    'iy-natural-logical-consequences': '《自然与逻辑后果》',
    'iy-problem-solving-between-adults': '《大人之间先解决问题》',
    'iy-friendship-skills': '《教孩子交朋友》',
    'iy-teaching-problem-solve': '《教孩子学会解决问题》',
    'iy-time-out-from-stress-anger': '《压力与愤怒中的冷静法》',
    'iy-time-out-to-calm-down': '《冷静角：平静下来》',
    'iy-tangible-rewards': '《实物奖励法》',
    'iy-working-with-teachers': '《与老师协同育儿》',
}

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


def _strip_internal_leaks(text: str) -> str:
    """Parent-facing redline: strip any viking:// citation (with or without
    parentheses) plus bare kebab-case slug tokens from the spoken answer."""
    text = _VIKING_CITE_RE.sub('', text)
    text = _SLUG_TOKEN_RE.sub('', text)
    text = re.sub(r' {2,}', ' ', text)
    return re.sub(r' +([，。！？；、：])', r'\1', text).strip()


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


async def retrieve_context(query: str) -> tuple[str, int]:
    """Search knowledge and return (context block, latency_ms).

    Retrieval ladder (M1 self-host priority + Spec 03 whitelist hard isolation):
    1. KB_FALLBACK_MODE=local      -> minna-core published-only search, no OV call.
    2. OPENVIKING_SELFHOST_API_BASE -> self-hosted OpenViking (:1933, 18 real
                                      parenting books) tried FIRST; on error or
                                      zero hits the ladder keeps going.
    3. OPENVIKING_CLOUD_API_BASE    -> OpenViking cloud, hits hard-filtered to the
                                      published whitelist (draft/rejected = 0
                                      exposure); cloud 402/quota/errors fall through.
    4. minna-core local KB search   -> final fallback unless KB_FALLBACK_MODE=strict.
    Privacy redline: latency logs only ever carry query_sha256/query_len.
    """
    if not query:
        return '', 0
    t0 = time.time()
    status = 'ok'
    hits: list[dict] = []
    chunks: list[str] = []
    mode_used = KB_FALLBACK_MODE

    def _absorb(entries: list[dict]) -> None:
        for h in entries:
            uri = str(h.get('uri', '') or '')
            text = str(h.get('snippet', '') or h.get('abstract', '') or '')
            if len(text) < 40:
                continue
            # Skip system files and failed page-image summaries: neither is book content.
            if uri.endswith('.abstract.md') or uri.endswith('.overview.md'):
                continue
            if 'generation failed' in text or 'not ready' in text:
                continue
            # E2E probe uploads must never reach a parent-facing context.
            if _is_test_probe(uri, text):
                continue
            # M1: keep the viking:// URI (book directory) inline so answers can
            # cite which book the method came from.
            source = f" (出处: {uri})" if uri.startswith('viking://') else ''
            chunks.append(f"- {text.strip()[:300]}{source}")
            if len(chunks) >= 3:
                break

    async def _selfhost_search() -> list[dict]:
        async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
            r = await client.post(f'{OV_SELFHOST_BASE}/api/v1/search/search',
                                  json={'query': query[:200], 'limit': 6})
            r.raise_for_status()
            return (r.json().get('result', {}) or {}).get('resources', []) or []

    async def _cloud_search() -> list[dict]:
        async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
            r = await client.post(f'{OV_BASE}/api/v1/search/search',
                headers={'Authorization': 'Bearer ' + OV_KEY, 'Content-Type': 'application/json'},
                json={'query': query[:200], 'limit': 6})
            r.raise_for_status()
            return (r.json().get('result', {}) or {}).get('resources', []) or []

    if KB_FALLBACK_MODE == 'local':
        _absorb(await _local_kb_search(query))
    else:
        # M1: self-hosted OpenViking wins over the cloud endpoint. Its hits are the
        # locally ingested real books, so they bypass the published whitelist by design.
        if OV_SELFHOST_BASE:
            mode_used = 'selfhosted'
            try:
                hits = await _selfhost_search()
            except Exception as e:
                status = f'selfhost_error:{type(e).__name__}'
                hits = []
            _absorb(hits)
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
            _absorb(filtered)
            if filtered:
                status = 'ok'
        # Cloud paid quota exhausted (e.g. OV 402) or nothing published yet -> local fallback.
        if not chunks and KB_FALLBACK_MODE != 'strict':
            status = status if status != 'ok' else 'fallback_local'
            _absorb(await _local_kb_search(query))
            if chunks:
                mode_used = 'local'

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
    })
    if not chunks:
        return '', latency_ms
    context = '【知识库参考】\n' + '\n'.join(chunks)
    return context, latency_ms

@app.get('/health')
def health():
    return {'status':'ok','mode':'connectivity-test','knowledge_loaded': bool((OV_BASE and OV_KEY) or OV_SELFHOST_BASE)}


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

def _book_title_map() -> dict[str, str]:
    """slug->friendly Chinese title map for spoken source citations.

    The builtin 18-book table (BOOK_TITLES_ZH) is authoritative; an optional
    OPENVIKING_BOOKS_MANIFEST only contributes slugs the table does not cover.
    Anything failing here still leaves the builtin titles usable.
    """
    cached = _book_title_map._cache
    if cached is not None:
        return cached
    manifest: dict[str, str] = {}
    try:
        path = os.environ.get('OPENVIKING_BOOKS_MANIFEST', '')
        books = json.load(open(path, encoding='utf-8')) if path else []
        manifest = {b['slug']: b['title'] for b in books if b.get('slug') and b.get('title')}
    except Exception:
        manifest = {}
    _book_title_map._cache = {**manifest, **BOOK_TITLES_ZH}
    return _book_title_map._cache


_book_title_map._cache = None


def _source_titles(context: str) -> list[str]:
    """Top friendly book titles cited in a knowledge context block (max 2).

    Slugs without a known title are dropped entirely: an English slug must
    never reach the spoken answer, even when no manifest is configured.
    """
    slugs = re.findall(r'出处: viking://resources/parenting-books/([^/)\s]+)', context)
    titles: list[str] = []
    for slug in dict.fromkeys(slugs):
        title = _book_title_map().get(slug)
        if not title:
            continue
        titles.append(title)
        if len(titles) >= 2:
            break
    return titles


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
    # M8 return-greeting context: the proxy forwards the consented parent's id.
    parent_user_id=request.headers.get('x-parent-user-id','')
    if re.search(r'自杀|自傷|自伤|杀死|正在受虐|想死|suicide|kill myself',user,re.I):
        answer=EMERGENCY
        # M14 linkage: report the high-risk turn to the duty desk. Fire-and-forget —
        # never blocks the emergency spoken line, and logs nothing but ids/codes.
        asyncio.ensure_future(_report_internal_alert(parent_user_id, str(body.get('session_id') or '')))
    else:
        llm_ok=False
        sources: list[str] = []
        try:
            context,_=await retrieve_context(user)
            return_block=await _fetch_return_block(parent_user_id)
            # Spec 06: the style rules block teaches the model the exact shape the
            # post-generation style_check gate expects (empathy opener + follow-up).
            system=SYSTEM+return_block+'\n\n'+build_style_rules_block()
            if context: system+='\n\n'+KNOWLEDGE_INSTRUCTION+'\n\n'+context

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
            if context:
                sources=_source_titles(context)
            # Spec 06 gate often trips on fresh output; give the model up to two
            # shaped retries (explicit empathy-opener + closing question) before
            # the gate below gives up to FALLBACK. Keeps the spoken turn alive.
            retry_system=system+'\n【回答句式（必须严格遵守）】第一句必须以"我理解"或"这确实不容易"这类共情开头；'\
                                     '中间给书里的具体做法；最后必须以一个问句结尾（用"？"）。'
            for _ in range(2):
                if style_check(answer)['passed']:
                    break
                answer=await _ask_llm(retry_system)
        except Exception:
            # Keep the voice turn alive with a spoken line instead of failing the pipeline.
            answer=DEGRADED
        if not isinstance(answer,str) or re.search(r'已报警|已经通知|保证治|一定有效|服用.{0,12}(毫克|mg)|我是周博士',answer): answer=FALLBACK
        elif llm_ok:
            # Dr-Zhou style gate (Spec 06): empathy-first, one follow-up question,
            # spoken length, no labels, no diagnosis. Only gates fresh LLM output.
            if not style_check(answer)['passed']: answer=FALLBACK
        # Parent-facing redline: no viking:// path or internal slug may reach the
        # spoken answer, whatever the LLM echoed back from the context block.
        answer=_strip_internal_leaks(answer)
        answer=answer[:200]
        # M1: cite the real book titles behind the retrieved methods (spoken-safe).
        if sources and answer not in (FALLBACK, DEGRADED):
            answer=answer+'（参考书目：'+'、'.join(sources)+'）'
    # Buffer and check before any audio downstream can be generated.
    async def events():
        for sentence in re.findall(r'[^。！？!?]+[。！？!?]?|[。！？!?]',answer):
            yield 'data: '+json.dumps({'choices':[{'index':0,'delta':{'content':sentence},'finish_reason':None}]},ensure_ascii=False)+'\n\n'
        yield 'data: '+json.dumps({'choices':[{'index':0,'delta':{},'finish_reason':'stop'}]})+'\n\n'
        yield 'data: [DONE]\n\n'
    return StreamingResponse(events(),media_type='text/event-stream')
