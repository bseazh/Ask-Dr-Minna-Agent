"""Local-only voice connectivity brain. No approved knowledge corpus is loaded."""
import json
import os
import re
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse

app = FastAPI()
SYSTEM = ('你是Ask Dr Minna的AI语音技术测试助手，不是真人医生。当前没有加载已审核知识库。'
          '仅做简短自然的语音连通测试，可打招呼、说明当前功能。育儿事实问题应说明资料尚未覆盖，'
          '不能给诊断、治疗、用药或确定性育儿建议；可以倾听并问一个非身份性问题。'
          '不索要个人资料，不声称已通知人员或报警。输出纯口语，不超过120个汉字。')
FALLBACK = '现有资料还没有覆盖这个问题。我可以先听你说，但不能作诊断或治疗建议。'
EMERGENCY = '我们先停下来。如果眼前有人可能受伤，请立即联系当地紧急服务或身边能帮忙的人，不要等待AI回应。'

@app.get('/health')
def health():
    return {'status':'ok','mode':'connectivity-test','knowledge_loaded':False}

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
            async with httpx.AsyncClient(timeout=20) as client:
                response=await client.post(os.environ['DASHSCOPE_BASE_URL']+'/chat/completions',
                    headers={'Authorization':'Bearer '+os.environ['DASHSCOPE_API_KEY']},
                    json={'model':os.environ.get('LLM_MODEL','qwen-plus'),'messages':[{'role':'system','content':SYSTEM}]+conversation,
                          'max_tokens':180,'temperature':0.3})
                response.raise_for_status()
                answer=response.json()['choices'][0]['message']['content']
        except Exception:
            raise HTTPException(503,'Voice test model unavailable') from None
        if not isinstance(answer,str) or re.search(r'已报警|已经通知|保证治|一定有效|服用.{0,12}(毫克|mg)|我是周博士',answer): answer=FALLBACK
        answer=answer[:120]
    # Buffer and check before any audio downstream can be generated.
    async def events():
        for sentence in re.findall(r'[^。！？!?]+[。！？!?]?|[。！？!?]',answer):
            yield 'data: '+json.dumps({'choices':[{'index':0,'delta':{'content':sentence},'finish_reason':None}]},ensure_ascii=False)+'\n\n'
        yield 'data: '+json.dumps({'choices':[{'index':0,'delta':{},'finish_reason':'stop'}]})+'\n\n'
        yield 'data: [DONE]\n\n'
    return StreamingResponse(events(),media_type='text/event-stream')
