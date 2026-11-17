"""Loopback-only FlowAct SDK diagnostic bridge, separate from the Minna brain."""
import asyncio
import base64
import datetime
import hashlib
import hmac
import json
import os
from pathlib import Path
import uuid

from fastapi import FastAPI, WebSocket
import tos
import websockets

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = Path(__file__).resolve().parents[1] / 'private_runtime'
BUSINESS = ROOT if (ROOT/'minna-core').is_dir() else ROOT/'github-repo'
ORIGINS = set(os.getenv('MINNA_ALLOWED_ORIGINS','http://127.0.0.1:15173,http://localhost:15173').split(','))
SDK_ENDPOINT = os.getenv('MINNA_FLOWACT_SDK_ENDPOINT', 'wss://cv-api-ws.zijieapi.com/api/avatar')
MAX_SECONDS = 180
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
gate = asyncio.Lock()


def credentials():
    return dict(line.split('=', 1) for line in (Path(os.getenv('MINNA_PRIVATE_DIR',str(ROOT/'private-workspace')))/'volcengine.env').read_text().splitlines() if '=' in line and not line.startswith('#'))


def wss_token(ak, sk, timestamp=None):
    """Implement the CV ConnectWebsocket signing contract from official SDK 1.0.3."""
    date = timestamp or datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    host = 'visual.volcengineapi.com'
    query = 'Action=ConnectWebsocket&Version=2022-08-31'
    canonical = f'GET\n/\n{query}\nhost:{host}\nx-date:{date}\n\nhost;x-date\n{hashlib.sha256(b"").hexdigest()}'
    scope = f'{date[:8]}/cn-beijing/cv/request'
    signing = f'HMAC-SHA256\n{date}\n{scope}\n{hashlib.sha256(canonical.encode()).hexdigest()}'
    key = sk.encode()
    for part in (date[:8], 'cn-beijing', 'cv', 'request'):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, signing.encode(), hashlib.sha256).hexdigest()
    authorization = f'HMAC-SHA256 Credential={ak}/{scope}, SignedHeaders=host;x-date, Signature={signature}'
    payload = {'url': f'https://{host}?{query}', 'header': {'X-Date': date, 'Authorization': authorization, 'Host': host}}
    return base64.b64encode(json.dumps(payload, separators=(',', ':')).encode()).decode()


def rtc_fields(data):
    source = data.get('rtc', {})
    fields = ('app_id', 'room_id', 'avatar_id', 'user_id', 'user_token')
    if not all(isinstance(source.get(k), str) and source[k] for k in fields):
        raise ValueError('RTC_CONFIG_INVALID')
    return {k: source[k] for k in fields}


@app.get('/health')
async def health():
    return {'ok': True, 'mode': 'isolated_vendor_diagnostic', 'busy': gate.locked()}


@app.websocket('/volc-test/ws')
async def connect(browser: WebSocket):
    if browser.headers.get('origin') not in ORIGINS:
        await browser.close(code=1008)
        return
    await browser.accept()
    if gate.locked():
        await browser.send_json({'type': 'error', 'code': 'BUSY'})
        await browser.close(code=1008)
        return
    async with gate:
        session_id = str(uuid.uuid4())
        def log(event):
            print(f'{event} session={session_id}', flush=True)
        log('volc_session_starting')
        provider = None
        client = None
        object_key = None
        tasks = []
        try:
            # Wait for an explicit start before allocating any cloud resources.
            if await asyncio.wait_for(browser.receive_text(), 10) != 'start':
                await browser.close(code=1008)
                return
            env = credentials()
            bucket = os.getenv('MINNA_FLOWACT_TEST_BUCKET', 'forpodcast')
            client = tos.TosClientV2(env['VOLC_ACCESS_KEY_ID'], env['VOLC_SECRET_ACCESS_KEY'], 'tos-cn-beijing.volces.com', 'cn-beijing')
            object_key = 'minna-diagnostics/' + uuid.uuid4().hex + '/role.jpeg'
            await asyncio.to_thread(client.put_object, bucket, object_key, content=(RUNTIME/'flowact-probe-role-standard.jpeg').read_bytes(), content_type='image/jpeg', acl=tos.ACLType.ACL_Private)
            role = client.pre_signed_url(tos.HttpMethodType.Http_Method_Get, bucket, object_key, expires=300).signed_url
            token = wss_token(env['VOLC_ACCESS_KEY_ID'], env['VOLC_SECRET_ACCESS_KEY'])
            provider = await websockets.connect(SDK_ENDPOINT+'?req_key=flowact_r1&wss_token='+token, open_timeout=15, close_timeout=5, ping_interval=5)
            await provider.send('|CTL|00|'+json.dumps({'avatar': {'image_url': role}, 'tts': {'speaker': 'saturn_zh_female_aojiaonvyou_tob'}, 'user_prompt': '你是连通性测试助手。请简短回复测试问题，不提供医疗或育儿建议。', 'enable_websearch': False}))
            async with asyncio.timeout(45):
                while True:
                    frame = await provider.recv()
                    if isinstance(frame, str) and frame.startswith('|MSG|00|'):
                        ack = json.loads(frame[8:])
                        break
            if ack.get('code') != 1000:
                log('volc_init_failed')
                await browser.send_json({'type': 'error', 'code': 'INIT_REJECTED', 'provider_code': ack.get('code')})
                return
            log('volc_session_ready')
            await browser.send_json({'type': 'ready', 'rtc': rtc_fields(ack.get('data', {})), 'max_seconds': MAX_SECONDS})

            async def from_browser():
                while True:
                    message = await browser.receive()
                    if message['type'] == 'websocket.disconnect' or message.get('text') == 'end':
                        return
                    pcm = message.get('bytes')
                    if pcm is not None:
                        if not 1280 <= len(pcm) <= 32000 or len(pcm) % 2:
                            await browser.send_json({'type': 'error', 'code': 'INVALID_PCM'})
                            return
                        await provider.send(b'|DAT|02|' + pcm)

            async def from_provider():
                async for frame in provider:
                    if isinstance(frame, str) and frame.startswith('|MSG|01|'):
                        data = json.loads(frame[8:])
                        await browser.send_json({'type': 'error', 'code': 'PROVIDER_ERROR', 'provider_code': data.get('code')})
                        return
            tasks = [asyncio.create_task(from_browser()), asyncio.create_task(from_provider())]
            done, _ = await asyncio.wait(tasks, timeout=MAX_SECONDS, return_when=asyncio.FIRST_COMPLETED)
            if not done:
                await browser.send_json({'type': 'ended', 'code': 'TIME_LIMIT'})
            for task in done:
                task.result()
        except Exception:
            log('volc_connection_failed')
            try:
                await browser.send_json({'type': 'error', 'code': 'CONNECTION_FAILED'})
            except Exception:
                pass
        finally:
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            if provider:
                try:
                    await asyncio.wait_for(provider.send('|CTL|01|'), 5)
                except Exception:
                    pass
                try:
                    await provider.close()
                except Exception:
                    log('volc_cleanup_failed')
            if client and object_key:
                try:
                    await asyncio.to_thread(client.delete_object, bucket, object_key)
                except Exception:
                    # Log only an event name; never include object URLs or credentials.
                    log('volc_cleanup_failed')
            log('volc_session_ended')
            try:
                await browser.close()
            except Exception:
                pass


@app.websocket('/volc-test/standard')
async def standard(browser: WebSocket):
    from minna_flowact_standard import standard_session
    await standard_session(browser, gate)
