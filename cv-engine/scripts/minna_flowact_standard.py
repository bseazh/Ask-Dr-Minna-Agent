"""Render CyberVerse standard-pipeline TTS through FlowAct external-audio API."""
import asyncio
import base64
import json
import os
import runpy
import sys
import time
import uuid
from minna_latency import TurnTiming
from minna_pacing import AudioPacer

from fastapi import WebSocket
import httpx
import tos
import websockets

from minna_volcengine_bridge import RUNTIME, ROOT, BUSINESS, ORIGINS, credentials
sys.path.insert(0, str(RUNTIME))
sys.path.insert(0, str(BUSINESS/'minna-core'))
from AccessToken import AccessToken, PrivPublishStream, PrivSubscribeStream
from minna.vendors.flowact import FlowActConfig, WS_URL


def rtc_token(env, room, uid, privilege):
    token = AccessToken(env['VOLC_RTC_APP_ID'], env['VOLC_RTC_APP_KEY'], room, uid)
    expiry = int(time.time()) + 300
    token.expire_time(expiry); token.add_privilege(privilege, expiry)
    return token.serialize()


async def standard_session(browser: WebSocket, gate):
    if browser.headers.get('origin') not in ORIGINS:
        await browser.close(code=1008); return
    await browser.accept()
    if gate.locked():
        await browser.send_json({'type':'error','code':'BUSY'});await browser.close();return
    async with gate:
        provider = cv = client = None
        object_key = None
        tasks = []
        session_id = None
        started = time.monotonic()
        reason = 'INITIALIZATION_FAILED'
        async def fail(code):
            nonlocal reason
            reason = code
            await browser.send_json({'type':'error','code':code})
        try:
            session_id = await asyncio.wait_for(browser.receive_text(),10)
            uuid.UUID(session_id)
            timing=TurnTiming(session_id)
            print(f'avatar_diagnostic session={session_id} reason=STARTING',flush=True)
            max_seconds = max(30, min(240, int(os.getenv('MINNA_FLOWACT_MAX_SECONDS', '180'))))
            async with httpx.AsyncClient(timeout=5) as http:
                response=await http.get('http://127.0.0.1:18080/api/v1/sessions')
                response.raise_for_status()
                if session_id not in {item['id'] for item in response.json()}:
                    raise ValueError('SESSION_NOT_FOUND')
            cv=await websockets.connect('ws://127.0.0.1:18080/ws/chat/'+session_id,open_timeout=10,close_timeout=3,max_size=2**20)
            env=credentials();bucket=os.getenv('MINNA_FLOWACT_TEST_BUCKET','forpodcast')
            client=tos.TosClientV2(env['VOLC_ACCESS_KEY_ID'],env['VOLC_SECRET_ACCESS_KEY'],'tos-cn-beijing.volces.com','cn-beijing')
            object_key='minna-diagnostics/'+uuid.uuid4().hex+'/role.jpeg'
            await asyncio.to_thread(client.put_object,bucket,object_key,content=(RUNTIME/'flowact-probe-role-standard.jpeg').read_bytes(),content_type='image/jpeg',acl=tos.ACLType.ACL_Private)
            role=client.pre_signed_url(tos.HttpMethodType.Http_Method_Get,bucket,object_key,expires=300).signed_url
            room='minna_'+uuid.uuid4().hex; publisher='avatar_publisher';viewer='viewer'
            signer=runpy.run_path(str(RUNTIME/'flowact-official-signing.py'))['generate_volcengine_presigned_url']
            config=FlowActConfig(account_id=env['VOLC_ACCOUNT_ID'],live_id=room,role_url=role,rtc_app_id=env['VOLC_RTC_APP_ID'],rtc_room_id=room,rtc_uid=publisher,rtc_token=rtc_token(env,room,publisher,PrivPublishStream),auth_url=signer(env['VOLC_ACCESS_KEY_ID'],env['VOLC_SECRET_ACCESS_KEY'],'cn-beijing','avatar_streaming_auth','billing.volcengineapi.com',expires=300))
            provider=await websockets.connect(os.getenv('MINNA_FLOWACT_API_ENDPOINT', WS_URL),open_timeout=15,close_timeout=5,ping_interval=5)
            await provider.send(config.start_frame())
            async with asyncio.timeout(45):
                while True:
                    ack=await provider.recv()
                    if isinstance(ack,str) and ack.startswith('|MSG|00|'):
                        ack=json.loads(ack[8:]);break
            if ack.get('code')!=1000:
                if type(ack.get('code')) is int:
                    print(f"avatar_diagnostic session={session_id} reason=INIT_REJECTED provider_code={ack['code']}",flush=True)
                await fail('INIT_REJECTED');return
            await browser.send_json({'type':'ready','rtc':{'app_id':env['VOLC_RTC_APP_ID'],'room_id':room,'avatar_id':publisher,'user_id':viewer,'user_token':rtc_token(env,room,viewer,PrivSubscribeStream)},'max_seconds':max_seconds})
            print(f'volc_session_ready session={session_id}',flush=True)
            queue=asyncio.Queue(maxsize=128)
            playback_until=0.0
            current_turn=None
            expected_seq=0
            queued_bytes=0

            async def read_cv():
                nonlocal current_turn,expected_seq,queued_bytes,reason
                async for raw in cv:
                    event=json.loads(raw)
                    if event.get('type')=='transcript' and event.get('speaker')=='user' and event.get('is_final'):timing.mark('asr_final',event.get('turn_seq'))
                    if event.get('type')=='llm_token':timing.mark('brain_first',event.get('turn_seq'))
                    if event.get('type')=='transcript' and event.get('speaker')=='user' and time.monotonic()<playback_until:
                        # The API has no verified flush control: fail closed on interruption.
                        await fail('INTERRUPTED_VOICE_FALLBACK');return
                    if event.get('type')!='minna_tts_audio':continue
                    if event.get('cancelled'):
                        await fail('INTERRUPTED_VOICE_FALLBACK');return
                    turn=event['turn_seq']
                    if turn!=current_turn:
                        if current_turn is not None and time.monotonic()<playback_until:
                            await fail('INTERRUPTED_VOICE_FALLBACK');return
                        current_turn=turn;expected_seq=0
                    if event.get('chunk_seq')!=expected_seq:raise ValueError('AUDIO_PACKET_GAP')
                    expected_seq+=1
                    pcm=base64.b64decode(event.get('pcm') or '',validate=True)
                    if event.get('sample_rate')!=16000 or len(pcm)%2:raise ValueError('AUDIO_FORMAT_INVALID')
                    if pcm:timing.mark('tts_first',turn)
                    queued_bytes+=len(pcm)
                    if queued_bytes>320000:raise ValueError('AUDIO_QUEUE_LIMIT')
                    queue.put_nowait((pcm,bool(event.get('final')),turn))
                reason='ENGINE_DISCONNECTED'

            async def send_audio():
                nonlocal playback_until,queued_bytes
                pending=b'';count=0
                pacer=AudioPacer()
                while True:
                    pcm,final,turn=await queue.get();queued_bytes-=len(pcm);pending+=pcm
                    if final and pending:pending=pending.ljust((len(pending)+1279)//1280*1280,b'\0')
                    while len(pending)>=1280:
                        frame,pending=pending[:1280],pending[1280:]
                        await pacer.wait()
                        playback_until=time.monotonic()+2
                        await provider.send(b'|DAT|02|'+frame);count+=1
                        timing.mark('avatar_first_sent',turn)
                        if count%25==0:await browser.send_json({'type':'audio_progress','packets':count})
                    if final:
                        await provider.send('|CTL|12|')
                        timing.mark('avatar_turn_sent',turn)
                        await browser.send_json({'type':'audio_progress','packets':count,'turn_complete':True})

            async def read_provider():
                nonlocal reason
                async for frame in provider:
                    if isinstance(frame,str) and frame.startswith('|MSG|01|'):
                        await fail('PROVIDER_ERROR');return
                reason='PROVIDER_DISCONNECTED'

            async def read_browser():
                nonlocal reason
                while True:
                    message=await browser.receive()
                    if message['type']=='websocket.disconnect' or message.get('text')=='end':
                        reason='CLIENT_ENDED';return
                    # Browser PCM is never accepted on the standard-pipeline endpoint.
                    if message.get('bytes') is not None:raise ValueError('CLIENT_PCM_FORBIDDEN')
            tasks=[asyncio.create_task(fn()) for fn in (read_cv,send_audio,read_provider,read_browser)]
            reason='CONNECTED'
            async def report_remaining():
                deadline=time.monotonic()+max_seconds
                while True:
                    await browser.send_json({'type':'remaining','seconds':max(0,int(deadline-time.monotonic()))})
                    await asyncio.sleep(1)
            tasks.append(asyncio.create_task(report_remaining()))
            done,_=await asyncio.wait(tasks,timeout=max_seconds,return_when=asyncio.FIRST_COMPLETED)
            if not done:await fail('TIME_LIMIT_VOICE_FALLBACK')
            for task in done:task.result()
        except Exception as exc:
            known={'AUDIO_PACKET_GAP','AUDIO_FORMAT_INVALID','AUDIO_QUEUE_LIMIT','CLIENT_PCM_FORBIDDEN','SESSION_NOT_FOUND'}
            reason=str(exc) if isinstance(exc,ValueError) and str(exc) in known else ('AUDIO_QUEUE_LIMIT' if isinstance(exc,asyncio.QueueFull) else 'CONNECTION_FAILED')
            try:await browser.send_json({'type':'error','code':reason})
            except Exception:pass
        finally:
            for task in tasks:task.cancel()
            if tasks:await asyncio.gather(*tasks,return_exceptions=True)
            if provider:
                try:await asyncio.wait_for(provider.send('|CTL|01|'),5)
                except Exception:pass
                try:await provider.close()
                except Exception:pass
            if cv:
                try:await cv.close()
                except Exception:pass
            if client and object_key:
                try:await asyncio.to_thread(client.delete_object,bucket,object_key)
                except Exception:print('volc_cleanup_failed',flush=True)
            try:await browser.close()
            except Exception:pass
            try:safe_session=str(uuid.UUID(session_id))
            except (ValueError,TypeError,AttributeError):safe_session='unknown'
            print(f'avatar_diagnostic session={safe_session} reason={reason} elapsed_seconds={int(time.monotonic()-started)}',flush=True)
            print(f'volc_session_ended session={safe_session}',flush=True)
