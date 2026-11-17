"""Exercise authorization, single-session admission and cleanup without cloud calls."""
import asyncio
import base64
import json
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
import minna_volcengine_bridge as bridge

ORIGIN = {'origin': 'http://127.0.0.1:15173'}

@pytest.fixture
def backend(monkeypatch):
    bridge.gate = asyncio.Lock()
    state = SimpleNamespace(uploaded=0, deleted=0, closed=0, sent=[], code=1000)
    class Storage:
        def put_object(self,*a,**kw):state.uploaded+=1
        def delete_object(self,*a,**kw):state.deleted+=1
        def pre_signed_url(self,*a,**kw):return SimpleNamespace(signed_url='https://example.com/test.jpeg')
    class Provider:
        async def send(self,frame):state.sent.append(frame)
        async def close(self):state.closed+=1
        async def recv(self):return '|MSG|00|'+json.dumps({'code':state.code,'data':{'rtc':{k:'test' for k in ('app_id','room_id','avatar_id','user_id','user_token')}}})
        def __aiter__(self):return self
        async def __anext__(self):await asyncio.Event().wait()
    async def connect(*a,**kw):return Provider()
    monkeypatch.setattr(bridge,'credentials',lambda:{'VOLC_ACCESS_KEY_ID':'fake','VOLC_SECRET_ACCESS_KEY':'fake'})
    monkeypatch.setattr(bridge.tos,'TosClientV2',lambda *a,**kw:Storage())
    monkeypatch.setattr(bridge.websockets,'connect',connect)
    with TestClient(bridge.app) as client:
        yield client,state


def test_signing_matches_official_sdk_vector():
    data=json.loads(base64.b64decode(bridge.wss_token('test-ak','test-sk','20261111T110000Z')))
    assert data['header']['Authorization'].endswith('830a3e7c452267a20c74408f8e6d32de15886f8b00e7b799e6604a1709ca02fe')


def test_cross_origin_never_allocates(backend):
    client,state=backend
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect('/volc-test/ws',headers={'origin':'https://attacker.invalid'}):pass
    assert state.uploaded==0


def test_duplicate_start_and_end_release(backend):
    client,state=backend
    with client.websocket_connect('/volc-test/ws',headers=ORIGIN) as ws:
        ws.send_text('start');assert ws.receive_json()['type']=='ready'
        with client.websocket_connect('/volc-test/ws',headers=ORIGIN) as other:
            assert other.receive_json()['code']=='BUSY'
        ws.send_text('end')
        with pytest.raises(WebSocketDisconnect):ws.receive_text()
    assert state.uploaded==state.deleted==state.closed==1
    assert state.sent[-1]=='|CTL|01|'
    assert client.get('/health').json()['busy'] is False


def test_provider_rejection_releases(backend):
    client,state=backend;state.code=4000
    with client.websocket_connect('/volc-test/ws',headers=ORIGIN) as ws:
        ws.send_text('start');assert ws.receive_json()['provider_code']==4000
        with pytest.raises(WebSocketDisconnect):ws.receive_text()
    assert state.deleted==state.closed==1


def test_invalid_pcm_closes_without_forwarding(backend):
    client,state=backend
    with client.websocket_connect('/volc-test/ws',headers=ORIGIN) as ws:
        ws.send_text('start');ws.receive_json();ws.send_bytes(b'odd')
        assert ws.receive_json()['code']=='INVALID_PCM'
        with pytest.raises(WebSocketDisconnect):ws.receive_text()
    assert not any(isinstance(frame,bytes) for frame in state.sent)
    assert state.deleted==state.closed==1
