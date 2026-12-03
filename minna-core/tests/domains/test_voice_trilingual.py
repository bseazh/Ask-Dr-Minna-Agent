"""Spec 17 BE-2/BE-4: L2 voice trilingual contracts (clone-voice routing +
brain language forwarding), mock-upstream only — no real credentials needed.
"""
from __future__ import annotations

import asyncio

import pytest

from minna.domains.voice import service


class _FakeResponse:
    def __init__(self, payload: dict, status_code: int = 200, text: str = ""):
        self._payload = payload
        self.status_code = status_code
        self.text = text

    def json(self) -> dict:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            import httpx

            raise httpx.HTTPStatusError(
                f"server error {self.status_code}", request=None, response=self
            )


class _FakeClient:
    """Stand-in for httpx.AsyncClient recording posts to the asserted URL."""

    posts: list[dict] = []
    response: _FakeResponse | None = None

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, headers=None, json=None):
        type(self).posts.append({"url": url, "headers": headers or {}, "json": json or {}})
        return type(self).response


def _audio_body() -> dict:
    # 4 bytes of valid mp3-ish payload as hex; only non-emptiness matters here.
    return {"data": {"audio": "fffefe00"}, "base_resp": {"status_code": 0}}


# ---------------------------------------------------------------------------
# clone-voice routing (Spec 17: yue -> minna_yue_clone01, rest -> minna_cn_clone03)
# ---------------------------------------------------------------------------

def test_voice_id_for_language_matrix():
    assert service.voice_id_for_language("yue") == "minna_yue_clone01"
    assert service.voice_id_for_language("zh-CN") == "minna_cn_clone03"
    assert service.voice_id_for_language("en") == "minna_cn_clone03"
    assert service.voice_id_for_language("") == "minna_cn_clone03"
    assert service.voice_id_for_language(None) == "minna_cn_clone03"


@pytest.fixture()
def tts_upstream(monkeypatch):
    monkeypatch.setenv("MINIMAX_API_KEY", "k")
    _FakeClient.posts = []
    _FakeClient.response = _FakeResponse(_audio_body())
    monkeypatch.setattr(service.httpx, "AsyncClient", _FakeClient)
    return _FakeClient


@pytest.mark.parametrize(
    ("language", "want_voice"),
    [("yue", "minna_yue_clone01"), ("zh-CN", "minna_cn_clone03"), ("en", "minna_cn_clone03")],
)
def test_synthesize_reply_routes_clone_voice(tts_upstream, language, want_voice):
    audio = asyncio.run(service.synthesize_reply("回复文本", language))
    assert audio == bytes.fromhex("fffefe00")
    payload = tts_upstream.posts[0]["json"]
    assert payload["voice_setting"]["voice_id"] == want_voice
    # Spec 17: speed locked to 1.0 for the natural companion voice.
    assert payload["voice_setting"]["speed"] == 1.0


# ---------------------------------------------------------------------------
# brain language forwarding (Spec 17 BE-3: text/voice share one standard)
# ---------------------------------------------------------------------------

def _sse_body(text: str) -> str:
    import json

    event = {"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]}
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n" + "data: [DONE]\n\n"


class _FakeSSEResponse:
    """Brain path reads response.text (raw SSE), never .json()."""

    status_code = 200

    def __init__(self, body: str):
        self._body = body

    def json(self) -> dict:
        return {}

    @property
    def text(self) -> str:
        return self._body

    def raise_for_status(self) -> None:
        return None


def test_ask_brain_forwards_language_header_and_body(monkeypatch):
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "tok")
    _FakeClient.posts = []
    _FakeClient.response = _FakeSSEResponse(_sse_body("我理解你的感受。你愿意试试吗？"))
    monkeypatch.setattr(service.httpx, "AsyncClient", _FakeClient)

    reply = asyncio.run(service.ask_brain("孩子发脾气", "usr_1", "ses_1", "yue"))
    assert "我理解" in reply
    post = _FakeClient.posts[0]
    assert post["headers"]["X-Minna-Language"] == "yue"
    assert post["json"]["language"] == "yue"


def test_ask_brain_omits_language_when_unset(monkeypatch):
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "tok")
    _FakeClient.posts = []
    _FakeClient.response = _FakeSSEResponse(_sse_body("我理解你的感受。你愿意试试吗？"))
    monkeypatch.setattr(service.httpx, "AsyncClient", _FakeClient)

    asyncio.run(service.ask_brain("孩子发脾气", "usr_1", "ses_1", ""))
    post = _FakeClient.posts[0]
    assert "X-Minna-Language" not in post["headers"]
    assert "language" not in post["json"]
