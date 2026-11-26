from __future__ import annotations

import base64

import httpx

from app.core.config import Settings

LANGUAGE_BOOST = {"zh": "Chinese", "en": "English", "yue": "Chinese,Yue"}


class MinimaxTtsError(RuntimeError):
    pass


class MinimaxTtsProvider:
    """Direct MiniMax REST synthesis for the browser-direct avatar variant.

    The browser relays the returned PCM into the Anam engine's
    AgentAudioInputStream, so lips are driven by the cloned voice while the
    audio never touches an SFU relay.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _voice(self, language: str) -> str:
        if language == "yue":
            return self.settings.minimax_voice_yue
        return self.settings.minimax_voice_zh_en

    def _key(self, language: str) -> str:
        if language == "yue" and self.settings.minimax_key_yue:
            return self.settings.minimax_key_yue
        return self.settings.minimax_api_key

    async def synthesize(self, text: str, language: str) -> str:
        """Return base64-encoded 16k s16 mono PCM for the utterance."""
        key = self._key(language)
        if not key:
            raise MinimaxTtsError("MiniMax API key is not configured")
        voice = self._voice(language)
        if not voice:
            raise MinimaxTtsError(f"No MiniMax voice configured for {language}")
        payload = {
            "model": self.settings.minimax_tts_model,
            "text": text,
            "voice_setting": {"voice_id": voice, "speed": 1.0, "vol": 1.0, "pitch": 0},
            "audio_setting": {"sample_rate": 16000, "format": "pcm", "channel": 1},
            "language_boost": LANGUAGE_BOOST.get(language, "auto"),
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                "https://api.minimax.cn/v1/t2a_v2",
                headers={"Authorization": f"Bearer {key}"},
                json=payload,
            )
            response.raise_for_status()
            data = response.json()
        status = (data.get("base_resp") or {}).get("status_code")
        if status not in (0, None):
            raise MinimaxTtsError(f"MiniMax synthesis failed: {data.get('base_resp')}")
        audio_hex = (data.get("data") or {}).get("audio") or ""
        if not audio_hex:
            raise MinimaxTtsError("MiniMax synthesis returned no audio")
        return base64.b64encode(bytes.fromhex(audio_hex)).decode("ascii")
