"""Tencent v5 connectivity diagnostic; creation is opt-in and always cleaned up.

Credentials: MINNA_PRIVATE_DIR/tencent-avatar.json (never sent to the browser).
Only numeric status codes and counts are persisted, never upstream messages,
stream URLs, request bodies or credentials. No microphone or dialogue is used.
"""
import argparse
import asyncio
import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode

import httpx

ENGINE = Path(__file__).resolve().parents[1]


def signed_query(appkey, access_token, timestamp):
    params = {'appkey': appkey, 'timestamp': str(timestamp)}
    canonical = '&'.join(f'{key}={params[key]}' for key in sorted(params))
    params['signature'] = base64.b64encode(hmac.new(
        access_token.encode(), canonical.encode(), hashlib.sha256).digest()).decode()
    return urlencode(params)


async def probe(create=False):
    result = {'provider': 'tencent', 'create_requested': create, 'microphone': False}
    sid = None
    started = time.monotonic()
    try:
        private = Path(os.environ.get('MINNA_PRIVATE_DIR', str(ENGINE.parents[1] / 'private-workspace')))
        env = json.loads((private / 'tencent-avatar.json').read_text())
        async with httpx.AsyncClient(timeout=25) as client:
            async def call(action, payload):
                query = signed_query(env['appkey'], env['accesstoken'], int(time.time()))
                response = await client.post(
                    'https://gw.tvs.qq.com/v2/ivh/sessionmanager/sessionmanagerservice/' + action + '?' + query,
                    json={'Header': {}, 'Payload': {'ReqId': uuid.uuid4().hex, **payload}})
                response.raise_for_status()
                return response.json()

            for label, action, payload in [
                ('project', 'listsessionofprojectid', {'VirtualmanProjectId': env['virtualmanProjectId']}),
                ('account', 'listsessionofuin', {}),
            ]:
                reply = await call(action, payload)
                result[label + '_list_code'] = reply.get('Header', {}).get('Code')
                sessions = reply.get('Payload', {}).get('Sessions')
                result[label + '_session_count'] = len(sessions) if isinstance(sessions, list) else None
            if create:
                if result.get('account_list_code') != 0 or result.get('account_session_count') != 0:
                    result['creation_skipped'] = 'ACCOUNT_NOT_CONFIRMED_IDLE'
                else:
                    try:
                        reply = await call('createsession', {
                            'VirtualmanProjectId': env['virtualmanProjectId'],
                            'UserId': 'minna-tencent-diagnostic', 'Protocol': 'webrtc', 'DriverType': 3,
                        })
                        result['create_code'] = reply.get('Header', {}).get('Code')
                        payload = reply.get('Payload', {})
                        sid = payload.get('SessionId')
                        result['session_created'] = bool(sid)
                        deadline = time.monotonic() + 115
                        while sid and payload.get('SessionStatus') == 3 and time.monotonic() < deadline:
                            await asyncio.sleep(3)
                            reply = await call('statsession', {'SessionId': sid})
                            payload = reply.get('Payload', {})
                        result['session_status'] = payload.get('SessionStatus')
                        result['stream_url_present'] = bool(payload.get('PlayStreamAddr'))
                    finally:
                        if sid:
                            try:
                                reply = await call('closesession', {'SessionId': sid})
                                result['close_code'] = reply.get('Header', {}).get('Code')
                            except Exception as exc:
                                result['cleanup_error'] = type(exc).__name__
    except Exception as exc:
        result['error_type'] = type(exc).__name__
    result['elapsed_seconds'] = round(time.monotonic() - started, 3)
    directory = ENGINE / 'private_runtime' / 'test-runs' / ('tencent-' + uuid.uuid4().hex)
    directory.mkdir(parents=True, exist_ok=True)
    directory.chmod(0o700)
    path = directory / 'result.json'
    path.write_text(json.dumps(result, indent=2) + '\n')
    path.chmod(0o600)
    print(json.dumps(result))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--create', action='store_true', help='Attempt one cloud session; may consume existing quota.')
    args = parser.parse_args()
    asyncio.run(probe(args.create))
