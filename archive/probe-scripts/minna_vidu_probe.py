"""One short provider-only session with mandatory hangup and billing verification."""
import asyncio,json,os,time
from pathlib import Path
import httpx,websockets
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1]
RUN=ROOT/'private_runtime'
async def main():
 os.umask(0o077)
 env=dict(line.split('=',1) for line in (ROOT.parent/'private-workspace/vidu.env').read_text().splitlines())
 base=env['VIDU_API_BASE'];headers={'Authorization':'Token '+env['VIDU_API_KEY']}
 report={'provider':'vidu','microphone_enabled':False,'cloud_created':False,'ended_confirmed':False}
 live_id=None;ws=None
 async with httpx.AsyncClient(timeout=90) as client, async_playwright() as p:
  browser=await p.chromium.launch(executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless=True,args=['--autoplay-policy=no-user-gesture-required'])
  page=await browser.new_page()
  try:
   await page.goto('http://localhost:15173/minna')
   await page.evaluate("async()=>{window.viduProbe=await import('/src/embed/vidu/probe.ts')}")
   response=await client.post(base+'/live/v1/lives',headers=headers,json={
    'call_mode':'video','avatar':{'persona':'你是虚构的连通性测试助手。只说：你好，这是数字人连接测试。不要提问，不提供建议。',
     'image_uri':'https://scene.cf.vidu.studio/media-asset/070302-ZFkgvJxBTM0ZQJoO.png','voice':'Tina',
     'greeting_instruction':'只说：你好，这是数字人连接测试。','farewell_enabled':False,'persona_enhance':False,'idle_action':True},
    'idle_timeout_seconds':30,'audio':{'enable_transcription':False},'vad':{'idle_timeout_ms':0},'llm':{'max_tokens':30}})
   report['create_http']=response.status_code
   payload=response.json()
   if response.status_code!=200:
    report['error_code']=str(payload.get('code',''));report['error_message']=str(payload.get('message',''))[:250]
    return
   live_id=payload['live']['id'];report['live_id']=live_id;report['cloud_created']=True
   (RUN/'vidu-active-session.json').write_text(json.dumps({'live_id':live_id}))
   print('Vidu cloud session created; checking RTC and readiness.',flush=True)
   rtc=payload['rtc']
   await asyncio.wait_for(page.evaluate('(rtc)=>window.viduProbe.join(rtc.token,rtc.user_id)',rtc),30)
   ws=await websockets.connect(base.replace('https://','wss://')+'/live/ws/live/connect?live_id='+str(live_id),additional_headers=headers,open_timeout=15)
   for attempt in range(5):
    await ws.send(json.dumps({'type':1,'live_id':live_id,'seq_id':attempt+1,'payload':{'conn_init':{'version':1}}}))
    message=json.loads(await asyncio.wait_for(ws.recv(),10))
    ack=message.get('payload',{}).get('conn_init_ack',{})
    report['ready_ack']=ack.get('success',False)
    if report['ready_ack']:break
    report['ready_error']=ack.get('error_code','UNKNOWN')
    await asyncio.sleep(2)
   for _ in range(15):
    report['rtc']=await page.evaluate('()=>window.viduProbe.stats()')
    if any(v['frames']>5 for v in report['rtc']['videos']):break
    await asyncio.sleep(1)
  except Exception as exc:
   report['exception_type']=type(exc).__name__
  finally:
   if live_id:
    try:
     if ws is None or ws.state.name!='OPEN':
      ws=await websockets.connect(base.replace('https://','wss://')+'/live/ws/live/connect?live_id='+str(live_id),additional_headers=headers,open_timeout=15)
     await ws.send(json.dumps({'type':5,'live_id':live_id,'seq_id':99,'payload':{'hangup':{'hangup_reason':'user_end'}}}))
     report['hangup_sent']=True
    except Exception as exc:report['cleanup_error_type']=type(exc).__name__
    if ws:await ws.close()
    try:await page.evaluate('()=>window.viduProbe.leave()')
    except Exception:pass
    for _ in range(12):
     try:
      r=await client.get(base+'/live/v1/lives/'+str(live_id),headers=headers)
      data=r.json().get('live',{})
      report['final']={k:data.get(k) for k in ['status','billed_seconds','credits_cost','trace_id']}
      if data.get('status')=='ended':report['ended_confirmed']=True;break
     except Exception:pass
     await asyncio.sleep(3)
   await browser.close()
   (RUN/'vidu-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
   print(json.dumps(report,ensure_ascii=False),flush=True)
if __name__=='__main__':asyncio.run(main())
