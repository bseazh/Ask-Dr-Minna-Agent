"""FlowAct-R1 wire protocol; does not acquire credentials or purchase resources."""
import asyncio
import json
from dataclasses import dataclass, field
from urllib.parse import urlparse

WS_URL = 'wss://openspeech.bytedance.com/virtual_human/avatar_live/live'
MIN_PCM_BYTES = 1280

@dataclass(frozen=True)
class FlowActConfig:
    account_id: str
    live_id: str
    role_url: str = field(repr=False)
    rtc_app_id: str
    rtc_room_id: str
    rtc_uid: str
    auth_url: str = field(repr=False)
    rtc_token: str = field(repr=False)

    def start_frame(self) -> str:
        for value in vars(self).values():
            if not isinstance(value, str) or not value.strip():
                raise ValueError('FLOWACT_CONFIG_MISSING')
        if urlparse(self.role_url).scheme != 'https':
            raise ValueError('FLOWACT_IMAGE_REQUIRES_HTTPS')
        if urlparse(self.auth_url).scheme != 'https':
            raise ValueError('FLOWACT_AUTH_REQUIRES_HTTPS')
        return '|CTL|00|' + json.dumps({
            'live': {'live_id': self.live_id, 'keep_alive_duration': 0},
            'auth': {'type': 1, 'appid': self.account_id, 'token': self.auth_url},
            'avatar': {'avatar_type': 'flowact-r1', 'input_mode': 'audio', 'role': self.role_url},
            'streaming': {'type': 'bytertc', 'rtc_app_id': self.rtc_app_id,
                          'rtc_room_id': self.rtc_room_id, 'rtc_uid': self.rtc_uid,
                          'rtc_token': self.rtc_token},
        })


def pcm_frames(pcm: bytes):
    """Frame 16kHz mono signed PCM16; pad only the last partial 40ms block."""
    if len(pcm) % 2:
        raise ValueError('FLOWACT_PCM_MUST_BE_INT16')
    for offset in range(0, len(pcm), MIN_PCM_BYTES):
        yield b'|DAT|02|' + pcm[offset:offset+MIN_PCM_BYTES].ljust(MIN_PCM_BYTES, b'\0')


def acknowledgement(frame: str) -> int:
    if not isinstance(frame, str) or not frame.startswith('|MSG|00|'):
        raise ValueError('FLOWACT_INVALID_ACK')
    try:
        code = json.loads(frame[8:])['code']
    except (ValueError, KeyError, TypeError):
        raise ValueError('FLOWACT_INVALID_ACK') from None
    if type(code) is not int:
        raise ValueError('FLOWACT_INVALID_ACK')
    return code


class FlowActSession:
    """Use in async-with so failures also release the provider connection."""
    def __init__(self, config: FlowActConfig):
        self.config = config
        self.ws = None

    async def __aenter__(self):
        import websockets
        frame = self.config.start_frame()
        self.ws = await websockets.connect(WS_URL, ping_interval=5, ping_timeout=15, open_timeout=15)
        try:
            await self.ws.send(frame)
            code = acknowledgement(await asyncio.wait_for(self.ws.recv(), 30))
            if code != 1000:
                raise RuntimeError(f'FLOWACT_INIT_CODE_{code}')
        except BaseException:
            # Preserve the provider rejection when it has already closed the socket.
            try:
                await self.close()
            except Exception:
                pass
            raise
        return self

    async def send_pcm(self, pcm: bytes):
        if not self.ws:
            raise RuntimeError('FLOWACT_NOT_CONNECTED')
        for frame in pcm_frames(pcm):
            await self.ws.send(frame)
            await asyncio.sleep(0.04)
        await self.ws.send('|CTL|12|')

    async def close(self):
        ws, self.ws = self.ws, None
        if ws:
            try:
                await asyncio.wait_for(ws.send('|CTL|01|'), 5)
            finally:
                await ws.close()

    async def __aexit__(self, *_):
        await self.close()
