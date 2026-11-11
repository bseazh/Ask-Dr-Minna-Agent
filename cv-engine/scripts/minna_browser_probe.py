"""Exercise real WebRTC using a synthetic microphone, never a personal recording."""
import asyncio,json
from pathlib import Path
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1]
async def main():
 async with async_playwright() as p:
  browser=await p.chromium.launch(executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless=True,args=['--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream','--use-file-for-fake-audio-capture='+str(ROOT/'private_runtime/synthetic.wav'),'--autoplay-policy=no-user-gesture-required'])
  context=await browser.new_context(permissions=['microphone'])
  page=await context.new_page()
  await page.add_init_script('''window.testPeers=[];const Original=window.RTCPeerConnection;window.RTCPeerConnection=class extends Original{constructor(...args){super(...args);window.testPeers.push(this)}}''')
  events=[]
  def received(payload):
   try:
    event=json.loads(payload)
    if event.get('type') in ['transcript','llm_token','error','avatar_status']:events.append(event)
   except Exception:pass
  page.on('websocket',lambda ws:ws.on('framereceived',received))
  await page.goto('http://127.0.0.1:15173/minna')
  await page.get_by_role('button',name='开始语音测试 / Start voice test').click()
  await page.wait_for_timeout(35000)
  stats=await page.evaluate('''async()=>{let result=[];for(const pc of window.testPeers){const stats=await pc.getStats();result.push({state:pc.connectionState,rtp:[...stats.values()].filter(s=>s.type==='inbound-rtp'||s.type==='outbound-rtp').map(s=>({type:s.type,kind:s.kind,bytesReceived:s.bytesReceived,bytesSent:s.bytesSent,totalAudioEnergy:s.totalAudioEnergy}))})}return result}''')
  passed=any(e.get('type')=='transcript' and e.get('is_final') for e in events) and any(e.get('type')=='llm_token' and e.get('is_final') for e in events) and any(r.get('totalAudioEnergy',0)>0 for peer in stats for r in peer['rtp'] if r.get('totalAudioEnergy') is not None)
  (ROOT/'private_runtime/browser-verification.json').write_text(json.dumps({'passed':passed,'stats':stats,'synthetic_input':True},indent=2))
  print(json.dumps({'url':page.url,'events':events,'stats':stats,'ui':(await page.locator('body').inner_text())[-3000:]},ensure_ascii=False),flush=True)
  if '/session/' in page.url:
   sid=page.url.rsplit('/',1)[-1]
   response=await context.request.delete('http://127.0.0.1:18080/api/v1/sessions/'+sid)
   print('Cleanup:',response.status)
  await browser.close()
  assert passed, 'ASR, LLM and non-silent inbound WebRTC audio are all required'
if __name__=='__main__':asyncio.run(main())
