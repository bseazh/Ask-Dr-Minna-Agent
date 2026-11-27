from __future__ import annotations

from app.core.config import Settings


def test_auto_mode_stays_mock_without_livekit_configuration() -> None:
    settings = Settings(
        _env_file=None,
        provider_mode="auto",
        anam_api_key="configured",
        anam_persona_id="persona",
    )
    assert settings.avatar_mode == "mock"
    assert settings.voice_ready is False


def test_auto_mode_turns_live_with_livekit_configuration() -> None:
    settings = Settings(
        _env_file=None,
        provider_mode="auto",
        livekit_url="wss://voice.example.com",
        livekit_api_key="dev-key",
        livekit_api_secret="dev-secret",
    )
    assert settings.avatar_mode == "anam"
    assert settings.voice_ready is True


def test_dashscope_provider_disables_thinking_via_enable_thinking_key() -> None:
    settings = Settings(
        _env_file=None,
        llm_base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
    )
    assert settings.llm_thinking_body == {"enable_thinking": False}


def test_other_provider_disables_thinking_via_thinking_key() -> None:
    settings = Settings(_env_file=None, llm_base_url="https://api.deepseek.com")
    assert settings.llm_thinking_body == {"thinking": {"type": "disabled"}}


def test_explicit_mock_mode_does_not_switch_when_credentials_exist() -> None:
    settings = Settings(
        _env_file=None,
        provider_mode="mock",
        livekit_url="wss://voice.example.com",
        livekit_api_key="dev-key",
        livekit_api_secret="dev-secret",
    )
    assert settings.avatar_mode == "mock"
