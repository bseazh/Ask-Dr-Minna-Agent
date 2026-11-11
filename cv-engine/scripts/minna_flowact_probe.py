"""One short FlowAct capability probe. May consume provisioned service quota.

No microphone, user dialogue, automatic purchase, or create retry. Uses the
official signing example and RTC token SDK cached in private_runtime.
"""
import asyncio
import datetime
import json
from pathlib import Path
import runpy
import re
import sys
import time
import uuid
from io import BytesIO
import httpx
from PIL import Image

ENGINE = Path(__file__).resolve().parents[1]
ROOT = ENGINE.parent
RUNTIME = ENGINE / 'private_runtime'
sys.path.insert(0, str(ROOT / 'github-repo/minna-core'))
sys.path.insert(0, str(RUNTIME))
from minna.vendors.flowact import FlowActConfig, WS_URL, acknowledgement
from AccessToken import AccessToken, PrivPublishStream, parse
import websockets


async def main(role_url=None):
    env = dict(line.split('=', 1) for line in
               (ROOT / 'private-workspace/volcengine.env').read_text().splitlines()
               if '=' in line and not line.startswith('#'))
    sign = runpy.run_path(str(RUNTIME / 'flowact-official-signing.py'))[
        'generate_volcengine_presigned_url']
    room = 'minna_probe_' + uuid.uuid4().hex
    uid = 'avatar_publisher'
    token = AccessToken(env['VOLC_RTC_APP_ID'], env['VOLC_RTC_APP_KEY'], room, uid)
    expiry = int(time.time()) + 300
    token.expire_time(expiry)
    token.add_privilege(PrivPublishStream, expiry)
    encoded = token.serialize()
    assert parse(encoded).verify(env['VOLC_RTC_APP_KEY'])
    role_url = role_url or env.get('VOLC_FLOWACT_ROLE_URL')
    if not role_url:
        raise ValueError('FLOWACT_ROLE_URL_REQUIRED')
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(role_url)
        response.raise_for_status()
    with Image.open(BytesIO(response.content)) as image:
        image.load()
        width, height = image.size
        if image.format not in ('JPEG', 'PNG'):
            raise ValueError('FLOWACT_UNSUPPORTED_IMAGE_FORMAT')
        if min(width, height) < 480 or max(width, height) > 1920 or min(width, height) > 1080:
            raise ValueError('FLOWACT_IMAGE_SIZE_INVALID')
        if not any(width * b == height * a for a, b in [(1, 1), (3, 4), (4, 3), (9, 16), (16, 9)]):
            raise ValueError('FLOWACT_IMAGE_RATIO_INVALID')
        image_info = {'format': image.format, 'width': width, 'height': height}
    config = FlowActConfig(
        account_id=env['VOLC_ACCOUNT_ID'], live_id=room,
        role_url=role_url,
        rtc_app_id=env['VOLC_RTC_APP_ID'], rtc_room_id=room, rtc_uid=uid,
        rtc_token=encoded,
        auth_url=sign(env['VOLC_ACCESS_KEY_ID'], env['VOLC_SECRET_ACCESS_KEY'],
                      'cn-beijing', 'avatar_streaming_auth',
                      'billing.volcengineapi.com', expires=300),
    )
    result = {'attempted_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
              'attempts': 1, 'rtc_token_local_verification': True,
              'websocket_connected': False, 'init_code': None,
              'cloud_session_started': False, 'video_frame_verified': False,
              'close_control_sent': False, 'socket_closed': False}
    result['image_preflight'] = image_info
    ws = None
    try:
        ws = await websockets.connect(WS_URL, ping_interval=5, ping_timeout=10,
                                      open_timeout=15, close_timeout=5)
        result['websocket_connected'] = True
        await ws.send(config.start_frame())
        ack = await asyncio.wait_for(ws.recv(), 30)
        result['init_code'] = acknowledgement(ack)
        result['cloud_session_started'] = result['init_code'] == 1000
        if not result['cloud_session_started']:
            message = str(json.loads(ack[8:]).get('message', ''))
            for secret in [*env.values(), encoded, config.auth_url, role_url, room]:
                if secret:
                    message = message.replace(secret, '[redacted]')
            message = re.sub(r'https?://\S+|AKLT\S+|[A-Za-z0-9_+/=-]{32,}',
                             '[redacted]', message)
            result['provider_error_message'] = message[:300]
        # No speech/RTC viewer yet: only check whether the account can initialize.
    except Exception as exc:
        result['error_type'] = type(exc).__name__
    finally:
        if ws:
            try:
                await asyncio.wait_for(ws.send('|CTL|01|'), 5)
                result['close_control_sent'] = True
            except Exception:
                pass
            try:
                await ws.close()
                result['socket_closed'] = True
            except Exception:
                pass
        path = RUNTIME / 'volc-flowact-probe.json'
        path.write_text(json.dumps(result, indent=2) + '\n')
        path.chmod(0o600)
        print(json.dumps(result))
    return result


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except Exception as exc:
        # HTTP exceptions may contain a signed role URL; never print a traceback.
        print(json.dumps({'stage': 'setup_or_preflight', 'error_type': type(exc).__name__}))
        sys.exit(1)
