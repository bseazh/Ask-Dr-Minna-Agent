"""Public iFLYTEK call verification with synthetic audio and allowlisted results."""
import asyncio, json, os, time
from pathlib import Path
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1]
async def main():
    web=os.getenv('MINNA_PROBE_WEB','https://call-minna.hehaizhao.site')
    auth=json.loads(Path(os.environ['MINNA_PROBE_AUTH_FILE']).read_text())
    out=Path(os.environ['MINNA_PROBE_OUT']);out.mkdir(parents=True,exist_ok=True)
    result={'synthetic_input':True,'asr_final':0,'brain_final':0,'speaking':0,'errors':0}
    sid=None; started=time.monotonic()
    async with async_playwright() as p:
        browser=await p.chromium.launch(channel='chrome',headless=True,args=['--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream','--use-file-for-fake-audio-capture='+os.environ['MINNA_PROBE_AUDIO'],'--autoplay-policy=no-user-gesture-required'])
        ctx=await browser.new_context(permissions=['microphone'],http_credentials={k:auth[k] for k in ('username','password')})
        page=await ctx.new_page()
        await page.add_init_script('''window.probe={micCalls:0,micBeforeVideo:false};const gum=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);navigator.mediaDevices.getUserMedia=(...a)=>{window.probe.micCalls++;window.probe.micBeforeVideo=!(document.querySelector('.xunfei-avatar-video')?.videoWidth>0);return gum(...a)};window.probeWS=[];const W=window.WebSocket;window.WebSocket=class extends W{constructor(...a){super(...a);window.probeWS.push(this)}}''')
        def received(data):
            try:
                e=json.loads(data)
                if e.get('type')=='transcript' and e.get('is_final') and e.get('speaker')=='user':result['asr_final']+=1
                if e.get('type')=='llm_token' and e.get('is_final'):result['brain_final']+=1
                if e.get('type')=='avatar_status' and e.get('status')=='speaking':result['speaking']+=1
                if e.get('type')=='error':result['errors']+=1
            except (ValueError,TypeError):pass
        page.on('websocket',lambda ws:ws.on('framereceived',received))
        try:
            await page.goto(web+'/minna/xunfei')
            result['page_title']=await page.locator('h1').inner_text()
            await page.get_by_role('button',name='开始讯飞数字人通话 / Start iFLYTEK call',exact=True).click()
            await page.wait_for_url('**/session/**',timeout=45000)
            sid=page.url.split('/session/')[1].split('?')[0]
            await page.wait_for_function("document.querySelector('.xunfei-avatar-video')?.videoWidth>0",timeout=45000)
            result['first_video_ms']=round((time.monotonic()-started)*1000)
            await page.wait_for_function("document.querySelector('.xunfei-avatar-video')?.paused===false",timeout=20000)
            await page.evaluate("""()=>{const v=document.querySelector('.xunfei-avatar-video');const c=new AudioContext();const src=c.createMediaElementSource(v);const a=c.createAnalyser();src.connect(a);a.connect(c.destination);window.probe.maxRms=0;window.probe.rms=0;const b=new Float32Array(a.fftSize);window.probe.audioTimer=setInterval(()=>{a.getFloatTimeDomainData(b);window.probe.rms=Math.sqrt(b.reduce((s,x)=>s+x*x,0)/b.length);window.probe.maxRms=Math.max(window.probe.maxRms,window.probe.rms)},50);c.resume()}""")
            # Use a synthetic microphone first, then verify explicit interrupt and text recovery.
            for _ in range(150):
                await page.wait_for_timeout(400)
                if result['asr_final'] and result['brain_final'] and result['speaking'] and await page.evaluate('window.probe.maxRms>0.002'):break
            await page.wait_for_timeout(10000)
            await page.screenshot(path=str(out/'call.png'))
            result['media']=await page.evaluate('''()=>{const v=document.querySelector('.xunfei-avatar-video');return {width:v.videoWidth,height:v.videoHeight,time:v.currentTime,frames:v.getVideoPlaybackQuality().totalVideoFrames,...window.probe}}''')
            await page.evaluate('''()=>{window.probeWS.find(w=>w.url.includes('/ws/chat/')&&w.readyState===1).send(JSON.stringify({type:'text_input',text:'请用两句话介绍怎样平静地和孩子沟通。'}))}''')
            await page.wait_for_timeout(7000)
            await page.get_by_role('button',name='停止播报 / Stop speaking',exact=True).click()
            result['interrupt_clicked']=True
            result['paused_on_interrupt']=await page.evaluate("document.querySelector('.xunfei-avatar-video').paused")
            await page.wait_for_timeout(4000)
            before=result['brain_final']
            await page.evaluate('window.probe.maxRms=0')
            await page.evaluate('''()=>{window.probeWS.find(w=>w.url.includes('/ws/chat/')&&w.readyState===1).send(JSON.stringify({type:'text_input',text:'谢谢，请再给我一个简单建议。'}))}''')
            for _ in range(60):
                await page.wait_for_timeout(500)
                if result['brain_final']>before and await page.evaluate('window.probe.maxRms>0.002'):break
            result['after_interrupt_reply']=result['brain_final']>before
            result['after_interrupt_audio']=await page.evaluate('window.probe.maxRms>0.002')
            await page.wait_for_timeout(12000)
            result['passed']=result['asr_final']>0 and result['brain_final']>0 and result['speaking']>0 and result['media']['frames']>5 and not result['media']['micBeforeVideo'] and result['after_interrupt_reply'] and result['errors']==0 and result['media'].get('maxRms',0)>0.002 and result['after_interrupt_audio']
        except Exception as e:
            result['exception_type']=type(e).__name__
            result['passed']=False
        finally:
            if sid: result['cleanup_status']=(await ctx.request.delete(web+'/api/v1/sessions/'+sid)).status
            await browser.close()
            (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
            print(json.dumps(result,ensure_ascii=False))
if __name__=='__main__':asyncio.run(main())
