from __future__ import annotations

import json

import httpx
import pytest

from app.core.config import Settings
from app.providers.anam import CLIENT_SIDE_LLM_ID, AnamProvider, ProviderError


def settings(**overrides: str) -> Settings:
    return Settings(
        _env_file=None,
        provider_mode="anam",
        anam_api_key="server-key",
        anam_api_base_url="https://api.anam.test",
        **overrides,
    )


@pytest.mark.asyncio
async def test_persona_is_resolved_once_into_client_side_session_tokens() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "name": "dr-chau",
                    "avatar": {"id": "doctor-avatar"},
                    "voice": {"id": "doctor-voice"},
                    "avatarModel": "cara-4",
                    "languageCode": "en",
                    "skipGreeting": True,
                    "voiceDetectionOptions": {
                        "silenceBeforeSkipTurnSeconds": 600,
                        "silenceBeforeSessionEndSeconds": 600,
                        "silenceBeforeAutoEndTurnSeconds": 3.5,
                    },
                },
            )
        return httpx.Response(200, json={"sessionToken": "short-lived-token"})

    provider = AnamProvider(
        settings(anam_persona_id="stateful-persona"),
        transport=httpx.MockTransport(handler),
    )

    assert await provider.create_session_token() == "short-lived-token"
    assert await provider.create_session_token() == "short-lived-token"

    persona_requests = [request for request in requests if request.method == "GET"]
    token_requests = [request for request in requests if request.method == "POST"]
    assert len(persona_requests) == 1
    assert len(token_requests) == 2
    payload = json.loads(token_requests[0].content)["personaConfig"]
    assert payload == {
        "name": "dr-chau",
        "avatarId": "doctor-avatar",
        "voiceId": "doctor-voice",
        "llmId": CLIENT_SIDE_LLM_ID,
        "languageCode": "en",
        "skipGreeting": True,
        "avatarModel": "cara-4",
        "voiceDetectionOptions": {
            "silenceBeforeSkipTurnSeconds": 600,
            "silenceBeforeSessionEndSeconds": 600,
            "silenceBeforeAutoEndTurnSeconds": 3.5,
        },
    }
    assert "personaId" not in payload


@pytest.mark.asyncio
async def test_explicit_avatar_and_voice_ignore_server_side_llm_id() -> None:
    token_payload: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        token_payload.update(json.loads(request.content)["personaConfig"])
        return httpx.Response(200, json={"sessionToken": "token"})

    provider = AnamProvider(
        settings(
            anam_avatar_id="avatar",
            anam_voice_id="voice",
            anam_llm_id="legacy-server-side-llm",
        ),
        transport=httpx.MockTransport(handler),
    )

    assert await provider.create_session_token() == "token"
    assert token_payload["llmId"] == CLIENT_SIDE_LLM_ID
    assert token_payload["avatarId"] == "avatar"
    assert token_payload["voiceId"] == "voice"


@pytest.mark.asyncio
async def test_invalid_persona_resources_fail_closed() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"name": "incomplete", "avatar": {}, "voice": {}})

    provider = AnamProvider(
        settings(anam_persona_id="incomplete-persona"),
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ProviderError, match="invalid avatar ID"):
        await provider.create_session_token()
