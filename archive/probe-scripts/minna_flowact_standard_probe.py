"""End-to-end standard ASR/brain/TTS/avatar verification using synthetic audio."""
import asyncio
import json
import os
import time
import base64
import sys
import websockets
from pathlib import Path
import httpx
from playwright.async_api import async_playwright

ROOT=Path(__file__).resolve().parents[1]
(ROOT/'private_runtime').mkdir(exist_ok=True)
WEB=os.getenv('MINNA_PROBE_WEB','http://127.0.0.1:15173')
API=os.getenv('MINNA_PROBE_API','http://127.0.0.1:18080')
BRIDGE=os.getenv('MINNA_PROBE_BRIDGE','http://127.0.0.1:18101')
async def main():
    result={'synthetic_input':True,'asr_final_events':0,'brain_final_events':0,'tts_chunks':0,'avatar_packets':0,'turn_complete':False}
    sid=None
    interrupt_test='--interrupt' in sys.argv
    collecting=True
    timing={}
    started=time.monotonic()
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(channel='chrome',headless=True,args=['--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream','--use-file-for-fake-audio-capture='+os.getenv('MINNA_PROBE_AUDIO',str(ROOT/'private_runtime/synthetic-avatar.wav')),'--autoplay-policy=no-user-gesture-required'])
        auth_path=os.getenv('MINNA_PROBE_AUTH_FILE')
        auth=json.loads(Path(auth_path).read_text()) if auth_path else None
        options={'permissions':['microphone']}
        if auth: options['http_credentials']={k:auth[k] for k in ('username','password')}
        context=await browser.new_context(**options);page=await context.new_page()
        await page.add_init_script('window.probePeers=[];const PC=window.RTCPeerConnection;window.RTCPeerConnection=class extends PC{constructor(...a){super(...a);window.probePeers.push(this)}}')
        def received(payload):
            if not collecting:return
            try:
                event=json.loads(payload)
                now=round(time.monotonic()-started,3)
                if event.get('type')=='transcript' and event.get('is_final') and event.get('speaker')=='user': timing.setdefault('asr_final',now)
                if event.get('type')=='llm_token': timing.setdefault('brain_first',now)
                if event.get('type')=='minna_tts_audio' and not event.get('final'): timing.setdefault('tts_first',now)
                if event.get('type')=='audio_progress': timing.setdefault('avatar_25_packets',now)
                if event.get('type')=='transcript' and event.get('is_final') and event.get('speaker')=='user':result['asr_final_events']+=1
                if event.get('type')=='llm_token' and event.get('is_final'):result['brain_final_events']+=1
                if event.get('type')=='minna_tts_audio' and not event.get('final'):result['tts_chunks']+=1
                if event.get('type')=='audio_progress':
                    result['avatar_packets']=event.get('packets',0)
                    if event.get('turn_complete'):result['turn_complete']=True
                if event.get('type')=='error':result['error_code']=event.get('code','CV_ERROR')
            except (ValueError,TypeError):pass
        page.on('websocket',lambda ws:ws.on('framereceived',received))
        try:
            await page.goto(WEB+'/minna')
            await page.get_by_role('button',name='开始数字人通话 / Start avatar call',exact=True).click()
            await page.wait_for_url('**/session/**');sid=page.url.split('/session/',1)[1].split('?',1)[0]
            await page.wait_for_function("document.querySelector('.flowact-player video')?.videoWidth>0",timeout=60000)
            result['video_visible']=True
            # Wait for one complete synthetic utterance and a cloud-rendered audio reply.
            for _ in range(240):
                await page.wait_for_timeout(250)
                peers=await page.evaluate('''async()=>{const peers=[];for(const pc of window.probePeers){const rows=[];try{const stats=await pc.getStats();for(const s of stats.values())if(s.type==='inbound-rtp')rows.push({kind:s.kind,bytes:s.bytesReceived,frames:s.framesDecoded,energy:s.totalAudioEnergy,width:s.frameWidth,height:s.frameHeight})}catch{}peers.push(rows)}return peers}''')
                if any(any(v.get('kind')=='video' for v in rows) and any(v.get('kind')=='audio' and (v.get('energy') or 0)>0.001 for v in rows) for rows in peers): timing.setdefault('cloud_audio_detected',round(time.monotonic()-started,3))
                if interrupt_test and result['avatar_packets']>=25 and not result.get('interrupt_sent'):
                    async with websockets.connect(API.replace('http','ws',1)+'/ws/chat/'+sid) as control:
                        await control.send(json.dumps({'type':'interrupt'}))
                    result['interrupt_sent']=True
                if interrupt_test and result.get('interrupt_sent') and result.get('error_code')=='INTERRUPTED_VOICE_FALLBACK':
                    await page.wait_for_function("!document.querySelector('.flowact-player video')?.srcObject",timeout=10000)
                    result['interruption_video_stopped']=True
                    break
                if result['turn_complete'] and any(any(s.get('kind')=='video' and s.get('frames',0)>5 for s in rows) and any(s.get('kind')=='audio' and (s.get('energy') or 0)>0.001 for s in rows) for rows in peers):break
            result['peers']=peers
            result['cloud_audio_reply']=any(any(s.get('kind')=='video' and s.get('frames',0)>5 for s in rows) and any(s.get('kind')=='audio' and (s.get('energy') or 0)>0.001 for s in rows) for rows in peers)
            result['avatar_status']=await page.locator('.flowact-player .notice').inner_text()
            screenshot_name = 'flowact-standard-interruption.png' if interrupt_test else 'flowact-standard-cyberverse.png'
            await page.screenshot(path=str(ROOT/'private_runtime'/screenshot_name))
            if not interrupt_test:
                captured=await page.evaluate("""()=>{const v=document.querySelector('.flowact-player video');if(!v?.videoWidth)return null;const c=document.createElement('canvas');c.width=v.videoWidth;c.height=v.videoHeight;const x=c.getContext('2d');x.drawImage(v,0,0);const p=x.getImageData(0,0,c.width,c.height).data;let lit=0;for(let i=0;i<p.length;i+=4)if(p[i]+p[i+1]+p[i+2]>45)lit++;return {lit:lit/(p.length/4),png:c.toDataURL('image/png').split(',')[1]}}""")
                result['video_nonblack']=bool(captured and captured['lit']>.01)
                if captured:
                    frame=ROOT/'private_runtime/flowact-standard-frame.png'
                    frame.write_bytes(base64.b64decode(captured['png']));frame.chmod(0o600)

        except Exception as exc:
            result['error_type']=type(exc).__name__
            if await page.locator('.flowact-player .notice').count():result['avatar_status']=await page.locator('.flowact-player .notice').inner_text()
        finally:
            collecting=False
            if sid:
                response=await context.request.delete(API+'/api/v1/sessions/'+sid)
                result['cv_delete_status']=response.status
            await page.goto(WEB+'/minna')
            await browser.close()
    try:
        async with httpx.AsyncClient() as client:
            for _ in range(20):
                health=(await client.get(BRIDGE+'/health')).json()
                if not health['busy']:break
                await asyncio.sleep(.5)
            result['server_session_released']=not health['busy']
    except (httpx.HTTPError,ValueError,KeyError):
        result['server_session_released']=False
        result['cleanup_check_error']='HEALTH_CHECK_UNAVAILABLE'
    result['timing_seconds']=timing
    if 'asr_final' in timing: result['after_asr_seconds']={k:round(v-timing['asr_final'],3) for k,v in timing.items()}
    result['passed']=all([result.get('video_visible'),result.get('video_nonblack'),result.get('cloud_audio_reply'),result['asr_final_events']>0,result['brain_final_events']>0,result['tts_chunks']>0,result['avatar_packets']>0,result['turn_complete'],result.get('server_session_released'),result.get('cv_delete_status')==204])
    if interrupt_test:
        result['passed']=all([result.get('asr_final_events'),result.get('tts_chunks'),result.get('interrupt_sent'),result.get('interruption_video_stopped'),result.get('server_session_released'),result.get('cv_delete_status')==204])
    path=ROOT/('private_runtime/flowact-standard-interruption.json' if interrupt_test else 'private_runtime/flowact-standard-verification.json');path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');path.chmod(0o600)
    print(json.dumps(result,ensure_ascii=False),flush=True)
if __name__=='__main__':asyncio.run(main())
