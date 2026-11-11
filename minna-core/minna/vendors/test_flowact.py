import json
import pytest
from unittest.mock import AsyncMock, patch
from minna.vendors.flowact import FlowActConfig, FlowActSession, acknowledgement, pcm_frames

def config():
    return FlowActConfig('account','unique-live','https://example.org/role.png','rtc-app','room','publisher','https://billing.volcengineapi.com/?test-signature','test-rtc-token')

def test_wire_init_and_secret_repr():
    c=config();payload=json.loads(c.start_frame()[8:])
    assert c.start_frame().startswith('|CTL|00|')
    assert payload['live']['keep_alive_duration']==0
    assert payload['avatar']['input_mode']=='audio'
    assert 'test-signature' not in repr(c) and 'test-rtc-token' not in repr(c)
    assert c.role_url not in repr(c)

def test_short_last_audio_is_padded_without_losing_samples():
    source=b'\x01\x02'*700
    packets=list(pcm_frames(source))
    assert len(packets)==2 and all(len(p)==1288 for p in packets)
    restored=b''.join(p[8:] for p in packets)
    assert restored[:len(source)]==source
    assert restored[len(source):]==bytes(len(restored)-len(source))
    with pytest.raises(ValueError):list(pcm_frames(b'\x01'))

def test_ack_accepts_only_expected_frame_and_integer_code():
    assert acknowledgement('|MSG|00|{"code":1000}')==1000
    assert acknowledgement('|MSG|00|{"code":4000}')==4000
    for bad in ['{}','|MSG|01|{"code":1000}','|MSG|00|{"code":"1000"}']:
        with pytest.raises(ValueError):acknowledgement(bad)

@pytest.mark.asyncio
async def test_close_always_closes_socket_even_if_hangup_fails():
    session=FlowActSession(config());ws=AsyncMock();session.ws=ws
    ws.send.side_effect=ConnectionError('synthetic')
    with pytest.raises(ConnectionError):await session.close()
    ws.close.assert_awaited_once()
    assert session.ws is None

@pytest.mark.asyncio
async def test_provider_rejection_survives_failed_close():
    ws = AsyncMock()
    ws.recv.return_value = '|MSG|00|{"code":4000}'
    ws.send.side_effect = [None, ConnectionError('already closed')]
    with patch('websockets.connect', new=AsyncMock(return_value=ws)):
        with pytest.raises(RuntimeError, match='FLOWACT_INIT_CODE_4000'):
            async with FlowActSession(config()):
                pytest.fail('A rejected session must never become usable')
    ws.close.assert_awaited_once()
