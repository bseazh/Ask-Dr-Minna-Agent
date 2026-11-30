"""Local voice brain. General Q&A via LLM with optional OpenViking knowledge retrieval."""
import hashlib
import json
import os
import re
import time
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse

app = FastAPI()
SYSTEM = ('你是Ask Dr Minna的AI助手Minna。当前未加载已审核的医学知识库，'
          '可以用通用常识自然地闲聊和回答问题，语气亲切、适合语音播报。'
          '涉及诊断、治疗、用药、剂量的医疗决策：不给确定性建议，说明专业资料尚未覆盖，建议咨询医生。'
          '紧急安全情况优先引导联系当地紧急服务或身边能帮忙的人，不要等待AI回应。'
          '不索要个人资料，不声称已通知人员或报警，不自称真人医生。输出纯口语，一般不超过150个汉字。')
KNOWLEDGE_INSTRUCTION = ('回答时优先使用下方【知识库参考】中的育儿资料（来自已审核的育儿书籍），'
                         '结合参考内容用口语作答；参考内容没有覆盖的部分可以用通用常识补充，但不要编造书中没有的说法。')
FALLBACK = '现有资料还没有覆盖这个问题。我可以先听你说，但不能作诊断或治疗建议。'
DEGRADED = '语音服务这会儿有点忙，请稍后再试一次。'
EMERGENCY = '我们先停下来。如果眼前有人可能受伤，请立即联系当地紧急服务或身边能帮忙的人，不要等待AI回应。'

# OpenViking cloud knowledge retrieval is env-gated: when the base/key are not
# configured the brain keeps its previous general-QA behaviour.
OV_BASE = os.environ.get('OPENVIKING_CLOUD_API_BASE', '').rstrip('/')
OV_KEY = os.environ.get('OPENVIKING_CLOUD_SPACE_API_KEY', '')
OV_LATENCY_LOG = os.environ.get('OV_LATENCY_LOG', '/tmp/ov_knowledge_latency.log')


def _log_latency(entry: dict):
    """Append one JSONL line per retrieval so knowledge latency can be graphed later."""
    try:
        with open(OV_LATENCY_LOG, 'a') as f:
            f.write(json.dumps(entry, ensure_ascii=False) + '\n')
    except OSError:
        pass


async def retrieve_context(query: str) -> tuple[str, int]:
    """Search the OpenViking space and return (context block, latency_ms).

    Scaffold nodes (.abstract.md / .overview.md directory stubs) are filtered so
    only real document content is injected. Latency is logged per call.
    """
    if not OV_BASE or not OV_KEY or not query:
        return '', 0
    t0 = time.time()
    status = 'ok'
    hits = []
    try:
        async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
            r = await client.post(f'{OV_BASE}/api/v1/search/search',
                headers={'Authorization': 'Bearer ' + OV_KEY, 'Content-Type': 'application/json'},
                json={'query': query[:200], 'limit': 6})
            r.raise_for_status()
            result = r.json().get('result', {}) or {}
            hits = result.get('resources', []) or []
    except Exception as e:
        status = f'error:{type(e).__name__}'
        hits = []
    latency_ms = int((time.time() - t0) * 1000)
    # Keep real document chunks: skip directory scaffold URIs and short stubs.
    chunks = []
    for h in hits:
        uri = str(h.get('uri', ''))
        abstract = str(h.get('abstract', '') or '')
        if uri.endswith('.abstract.md') or uri.endswith('.overview.md'):
            continue
        if len(abstract) < 40:
            continue
        chunks.append(f"- {abstract.strip()[:300]}")
        if len(chunks) >= 3:
            break
    # Privacy redline: never persist raw user utterance text in latency logs.
    _log_latency({
        'ts': time.strftime('%Y-%m-%dT%H:%M:%S'),
        'query_sha256': hashlib.sha256(query.encode('utf-8')).hexdigest()[:16],
        'query_len': len(query),
        'latency_ms': latency_ms,
        'raw_hits': len(hits),
        'used_hits': len(chunks),
        'status': status,
    })
    if not chunks:
        return '', latency_ms
    context = '【知识库参考】\n' + '\n'.join(chunks)
    return context, latency_ms

@app.get('/health')
def health():
    return {'status':'ok','mode':'connectivity-test','knowledge_loaded': bool(OV_BASE and OV_KEY)}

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
    if re.search(r'自杀|自傷|自伤|杀死|正在受虐|想死|suicide|kill myself',user,re.I):
        answer=EMERGENCY
    else:
        try:
            context,_=await retrieve_context(user)
            system=SYSTEM if not context else SYSTEM+'\n\n'+KNOWLEDGE_INSTRUCTION+'\n\n'+context
            async with httpx.AsyncClient(timeout=20) as client:
                response=await client.post(os.environ['DASHSCOPE_BASE_URL']+'/chat/completions',
                    headers={'Authorization':'Bearer '+os.environ['DASHSCOPE_API_KEY']},
                    json={'model':os.environ.get('LLM_MODEL','qwen-plus'),'messages':[{'role':'system','content':system}]+conversation,
                          'max_tokens':320,'temperature':0.3})
                response.raise_for_status()
                answer=response.json()['choices'][0]['message']['content']
        except Exception:
            # Keep the voice turn alive with a spoken line instead of failing the pipeline.
            answer=DEGRADED
        if not isinstance(answer,str) or re.search(r'已报警|已经通知|保证治|一定有效|服用.{0,12}(毫克|mg)|我是周博士',answer): answer=FALLBACK
        answer=answer[:200]
    # Buffer and check before any audio downstream can be generated.
    async def events():
        for sentence in re.findall(r'[^。！？!?]+[。！？!?]?|[。！？!?]',answer):
            yield 'data: '+json.dumps({'choices':[{'index':0,'delta':{'content':sentence},'finish_reason':None}]},ensure_ascii=False)+'\n\n'
        yield 'data: '+json.dumps({'choices':[{'index':0,'delta':{},'finish_reason':'stop'}]})+'\n\n'
        yield 'data: [DONE]\n\n'
    return StreamingResponse(events(),media_type='text/event-stream')
