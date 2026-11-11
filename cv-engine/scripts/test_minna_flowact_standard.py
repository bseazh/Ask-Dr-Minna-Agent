"""Verify standard bridge end reasons and cleanup without allocating cloud resources."""
import asyncio
import json
from types import SimpleNamespace
import pytest
import minna_flowact_standard as standard

SID = '22f0b196-9f56-442e-823f-c0dd7c0d9211'

@pytest.mark.asyncio
@pytest.mark.parametrize('ending,expected', [('timeout','TIME_LIMIT_VOICE_FALLBACK'),('provider','PROVIDER_DISCONNECTED'),('client','CLIENT_ENDED')])
async def test_standard_end_reason_and_cleanup(monkeypatch, tmp_path, capsys, ending, expected):
    state=SimpleNamespace(deleted=0,closed=0,events=[])
    (tmp_path/'flowact-probe-role-standard.jpeg').write_bytes(b'test')
    class Socket:
        headers={'origin':'http://127.0.0.1:15173'}
        async def accept(self):pass
        async def receive_text(self):return SID
        async def send_json(self,event):state.events.append(event)
        async def receive(self):
            if ending=='client':return {'type':'websocket.disconnect'}
            await asyncio.Event().wait()
        async def close(self,**kw):pass
    class Stream:
        def __init__(self,provider):self.provider=provider
        async def send(self,data):pass
        async def recv(self):return '|MSG|00|'+json.dumps({'code':1000})
        async def close(self):state.closed+=1
        def __aiter__(self):return self
        async def __anext__(self):
            if self.provider and ending=='provider':raise StopAsyncIteration
            await asyncio.Event().wait()
    async def connect(url,**kw):return Stream(not url.startswith('ws://127.0.0.1'))
    class HTTP:
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        async def get(self,*a):return SimpleNamespace(raise_for_status=lambda:None,json=lambda:[{'id':SID}])
    class Storage:
        def put_object(self,*a,**kw):pass
        def delete_object(self,*a,**kw):state.deleted+=1
        def pre_signed_url(self,*a,**kw):return SimpleNamespace(signed_url='https://example.com/test')
    monkeypatch.setattr(standard,'RUNTIME',tmp_path)
    monkeypatch.setattr(standard,'credentials',lambda:{k:'fake' for k in ['VOLC_ACCESS_KEY_ID','VOLC_SECRET_ACCESS_KEY','VOLC_RTC_APP_ID','VOLC_ACCOUNT_ID']})
    monkeypatch.setattr(standard,'rtc_token',lambda *a:'fake')
    monkeypatch.setattr(standard.runpy,'run_path',lambda *a:{'generate_volcengine_presigned_url':lambda *a,**kw:'https://example.com/auth'})
    monkeypatch.setattr(standard.httpx,'AsyncClient',lambda **kw:HTTP())
    monkeypatch.setattr(standard.tos,'TosClientV2',lambda *a:Storage())
    monkeypatch.setattr(standard.websockets,'connect',connect)
    if ending=='timeout':
        async def timeout(tasks,**kw):
            await asyncio.sleep(0)
            return set(),set(tasks)
        monkeypatch.setattr(standard.asyncio,'wait',timeout)
    gate=asyncio.Lock()
    await asyncio.wait_for(standard.standard_session(Socket(),gate),3)
    assert state.deleted==1 and state.closed==2 and not gate.locked()
    assert any(e['type']=='ready' for e in state.events)
    assert f'reason={expected}' in capsys.readouterr().out
    if ending=='timeout':
        assert any(e.get('code')==expected for e in state.events)
        assert any(e['type']=='remaining' for e in state.events)
