"""Bounded SDK endpoint diagnostics; never persist credentials or RTC tokens."""
import asyncio
import base64
import datetime
import json
from pathlib import Path
import re
import subprocess
import uuid
import sys
import httpx
import tos
import websockets

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / 'cv-engine-work/private_runtime'

def read_env(name):
    return dict(l.split('=', 1) for l in (ROOT / 'private-workspace' / name).read_text().splitlines() if '=' in l and not l.startswith('#'))

def clean(message, secrets):
    text = str(message)
    for secret in secrets:
        if secret:
            text = text.replace(secret, '[redacted]')
    return re.sub(r'https?://\S+|[A-Za-z0-9_+/=-]{32,}', '[redacted]', text)[:400]

async def main():
    env = read_env('volcengine.env')
    key = read_env('volcengine-api-key.env')['VOLC_API_KEY']
    secrets = [*env.values(), key]
    results = {'attempted_at': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'sdk_version': '1.0.3', 'ability_id': 20031, 'attempts': [], 'temporary_asset_deleted': False}
    # Use the exact signing class shipped in the official SDK, server-side only.
    source = (RUNTIME / 'avatar-web-sdk.es.js').read_text()
    signer = source[source.index('class gR {'):source.index('const fR =')]
    js = 'globalThis.window = {crypto: globalThis.crypto};\n' + signer + '\nlet s="";for await(const c of process.stdin)s+=c;process.stdout.write(await gR.signWithConfigBase64(JSON.parse(s)));'
    proc = subprocess.run(['node', '--input-type=module', '-e', js], input=json.dumps({'appKey':env['VOLC_ACCESS_KEY_ID'], 'secretKey':env['VOLC_SECRET_ACCESS_KEY'], 'environment':'cn'}), capture_output=True, text=True, timeout=20)
    if proc.returncode:
        raise RuntimeError('SDK_SIGNING_FAILED')
    signed = proc.stdout.strip()
    secrets.append(signed)
    # Check the new key against the same CV action before any session request.
    if '--signed-only' not in sys.argv and '--browser' not in sys.argv:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get('https://visual.volcengineapi.com', params={'Action':'ConnectWebsocket','Version':'2022-08-31'}, headers={'Authorization':'Bearer '+key})
            results['api_key_http'] = {'http_status':response.status_code}
            try:
                data=response.json()
                err=data.get('ResponseMetadata',{}).get('Error',{})
                results['api_key_http'].update({'error_code':err.get('Code'), 'message':clean(err.get('Message',''),secrets), 'request_id':data.get('ResponseMetadata',{}).get('RequestId')})
            except ValueError:
                results['api_key_http']['body_not_json']=True
    client = tos.TosClientV2(env['VOLC_ACCESS_KEY_ID'],env['VOLC_SECRET_ACCESS_KEY'],'tos-cn-beijing.volces.com','cn-beijing')
    bucket = 'forpodcast'
    object_key = 'minna-diagnostics/' + uuid.uuid4().hex + '/role.jpeg'
    uploaded=False
    try:
        client.put_object(bucket, object_key, content=(RUNTIME/'flowact-probe-role-standard.jpeg').read_bytes(), content_type='image/jpeg', acl=tos.ACLType.ACL_Private)
        uploaded=True
        role=client.pre_signed_url(tos.HttpMethodType.Http_Method_Get, bucket, object_key, expires=300).signed_url
        secrets.append(role)
        bearer = base64.b64encode(json.dumps({'url':'https://visual.volcengineapi.com?Action=ConnectWebsocket&Version=2022-08-31','header':{'Authorization':'Bearer '+key,'Host':'visual.volcengineapi.com'}}).encode()).decode()
        secrets.append(bearer)
        # Bearer-envelope compatibility is an explicit probe, not documented SDK support.
        methods = [] if '--browser' in sys.argv else [('official_sdk_aksk',signed)] if '--signed-only' in sys.argv else [('api_key_bearer_envelope_probe',bearer), ('official_sdk_aksk',signed)]
        if '--browser' in sys.argv:
            from playwright.async_api import async_playwright
            result = {'auth_method': 'official_web_sdk_wss_token', 'cloud_session_started': False, 'video_frame_verified': False}
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(channel='chrome', headless=True, args=['--autoplay-policy=no-user-gesture-required'])
                page = await browser.new_page()
                async def route_local(route):
                    if route.request.url.endswith('/sdk.js'):
                        await route.fulfill(content_type='text/javascript', body=source)
                    else:
                        await route.fulfill(content_type='text/html', body='<html><body><div id="avatar" style="width:640px;height:800px"></div></body></html>')
                await page.route('http://localhost:15373/**', route_local)
                await page.add_init_script('window.probePCs=[];const PC=window.RTCPeerConnection;window.RTCPeerConnection=class extends PC{constructor(...args){super(...args);window.probePCs.push(this)}}')
                await page.goto('http://localhost:15373/')
                try:
                    result.update(await asyncio.wait_for(page.evaluate("""async ({token,role}) => {
                        const {AvatarSDK}=await import('/sdk.js');
                        const sdk=new AvatarSDK({wssToken:token,environment:'cn',logEnabled:false});
                        const session=sdk.createSession({avatarImageUrl:role,speaker:'saturn_zh_female_aojiaonvyou_tob',enableWebsearch:false});
                        const out={cloud_session_started:false,video_frame_verified:false,microphone_started:false};
                        window.probeSession=session;
                        session.on('end',e=>{if(e){out.sdk_error_code=e.code;out.provider_error_code=e.details?.code;out.error_message=e.message}});
                        try {
                            await Promise.race([session.start(),new Promise((_,r)=>setTimeout(()=>r(new Error('SDK_START_TIMEOUT')),45000))]);
                            out.cloud_session_started=true;
                            session.setAvatarVideoCanvas(document.getElementById('avatar'),'fit');
                            const deadline=Date.now()+25000;
                            let fallback=false;
                            while(Date.now()<deadline){
                                const findVideos=(root)=>[...root.querySelectorAll('video'),...Array.from(root.querySelectorAll('*')).flatMap(e=>e.shadowRoot?findVideos(e.shadowRoot):[])];
                                const v=findVideos(document).find(v=>v.videoWidth>0);
                                if(!v && !fallback && Date.now()>deadline-20000){
                                    let track;
                                    for(const pc of window.probePCs){const stats=await pc.getStats();let activeId;stats.forEach(s=>{if(s.type==='inbound-rtp'&&s.kind==='video'&&s.framesDecoded>0)activeId=s.trackIdentifier});if(activeId)track=pc.getReceivers().map(r=>r.track).find(t=>t?.id===activeId);}
                                    if(track){const video=document.createElement('video');video.autoplay=true;video.muted=true;video.playsInline=true;video.style.cssText='width:544px;height:736px;object-fit:contain';video.srcObject=new MediaStream([track]);document.getElementById('avatar').appendChild(video);video.play().catch(()=>{});fallback=true;out.native_receiver_renderer=true;}
                                }
                                if(v && v.videoWidth>0 && v.readyState>=2){
                                    out.video_frame_verified=true;out.video_rendered=true;out.video_width=v.videoWidth;out.video_height=v.videoHeight;
                                    out.frames_decoded=v.getVideoPlaybackQuality?.().totalVideoFrames;
                                    break;
                                }
                                await new Promise(r=>setTimeout(r,250));
                            }
                        }catch(e){out.error_message=e.message;out.sdk_error_code=e.code;}
                        out.inbound_video=[];
                        for(const pc of window.probePCs){try{const stats=await pc.getStats();stats.forEach(s=>{if(s.type==='inbound-rtp' && s.kind==='video')out.inbound_video.push({bytes:s.bytesReceived,frames:s.framesDecoded,width:s.frameWidth,height:s.frameHeight})})}catch{}}
                        if(out.inbound_video.some(s=>s.frames>0))out.video_frame_verified=true;
                        out.video_elements=document.querySelectorAll('video').length;
                        out.canvas_elements=document.querySelectorAll('canvas').length;
                        return out;
                    }""", {'token':signed,'role':role}), timeout=80))
                    if result.get('video_rendered'):
                        await page.screenshot(path=str(RUNTIME/'flowact-sdk-first-frame.png'))
                except Exception as exc:
                    result['error_type']=type(exc).__name__
                finally:
                    try:
                        await asyncio.wait_for(page.evaluate('async()=>{await window.probeSession?.end()}'),15)
                        result['session_end_called']=True
                    except Exception:
                        result['session_end_called']=False
                    await browser.close()
                    result['browser_closed']=True
            if 'error_message' in result:
                result['error_message']=clean(result['error_message'],secrets)
            results['attempts'].append(result)
            print(json.dumps(result),flush=True)
        for method, token in methods:
            result={'auth_method':method,'websocket_connected':False,'cloud_session_started':False,'video_frame_verified':False,'socket_closed':False}
            ws=None
            try:
                ws=await websockets.connect('wss://cv-api-ws.zijieapi.com/api/avatar?req_key=flowact_r1&wss_token='+token, open_timeout=20,close_timeout=5,ping_interval=5)
                result['websocket_connected']=True
                await ws.send('|CTL|00|'+json.dumps({'avatar':{'image_url':role},'tts':{'speaker':'saturn_zh_female_aojiaonvyou_tob','audio_config':{'speech_rate':0,'loudness_rate':0}},'user_prompt':'这是连接测试，请简短问好。','enable_websearch':False}))
                async with asyncio.timeout(45):
                    while True:
                        ack=await ws.recv()
                        if ack != '|MSG|02|':
                            break
                if isinstance(ack,str) and ack.startswith('|MSG|'):
                    d=json.loads(ack[8:]);result.update({'init_code':d.get('code'),'message':clean(d.get('message',''),secrets),'cloud_session_started':d.get('code')==1000,'rtc_config_received':bool(d.get('data',{}).get('rtc'))})
                else:result['unexpected_response']=True
            except Exception as exc:
                result['error_type']=type(exc).__name__
                response=getattr(exc,'response',None)
                if response is not None:
                    result['http_status']=response.status_code
                    result['response_message']=clean(response.body.decode(errors='replace'),secrets)
            finally:
                if ws:
                    try:await asyncio.wait_for(ws.send('|CTL|01|'),5);result['close_control_sent']=True
                    except Exception:result['close_control_sent']=False
                    try:await ws.close();result['socket_closed']=True
                    except Exception:pass
                results['attempts'].append(result)
                print(json.dumps(result),flush=True)
    finally:
        if uploaded:
            try:client.delete_object(bucket,object_key);results['temporary_asset_deleted']=True
            except Exception:results['cleanup_failed']=True
        p=RUNTIME/('volc-flowact-sdk-browser-probe.json' if '--browser' in sys.argv else 'volc-flowact-sdk-probe.json');p.write_text(json.dumps(results,indent=2)+'\n');p.chmod(0o600)
        print(json.dumps(results),flush=True)

if __name__ == '__main__':
    try:asyncio.run(main())
    except (Exception, KeyboardInterrupt) as exc:
        print(json.dumps({'stage':'setup','error_type':type(exc).__name__}))
        raise SystemExit(1)
