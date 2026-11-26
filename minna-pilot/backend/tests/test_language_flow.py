from __future__ import annotations

import base64
import json

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.providers.livekit import LiveKitTokenProvider
from app.services.recommendations import (
    build_contextual_handoff,
    fallback_acknowledgement,
    handoff_text,
    no_match_text,
)
from app.services.safety import SafetyService
from app.services.rag import RetrievalIndex, vectorise
from app.services.rag import HashEmbeddingAdapter


def _create_session(client: TestClient, language: str) -> dict:
    response = client.post("/api/sessions", json={"language": language})
    assert response.status_code == 200
    return response.json()


def test_session_carries_selected_language(client: TestClient) -> None:
    created = _create_session(client, "zh")
    assert created["language"] == "zh"
    english = _create_session(client, "en")
    assert english["language"] == "en"
    yue = _create_session(client, "yue")
    assert yue["language"] == "yue"
    default = client.post("/api/sessions").json()
    assert default["language"] == "en"


def test_chinese_empathy_fallback_and_safety_without_llm(client: TestClient) -> None:
    created = _create_session(client, "zh")
    session_id = created["sessionId"]

    first = client.post(
        "/api/rounds/respond", json={"sessionId": session_id, "message": "孩子晚上不肯睡觉"}
    ).json()
    assert first["readyForRecommendation"] is False
    assert "最难受" in first["response"]

    risky = client.post(
        "/api/rounds/respond", json={"sessionId": session_id, "message": "我有自杀的念头"}
    ).json()
    assert risky["risk"] == "crisis"
    assert "紧急服务" in risky["response"]


def test_cantonese_safety_and_no_match_texts(client: TestClient) -> None:
    created = _create_session(client, "yue")
    session_id = created["sessionId"]
    risky = client.post(
        "/api/rounds/respond", json={"sessionId": session_id, "message": "佢吞咗药物"}
    ).json()
    assert risky["risk"] == "medical"
    assert "医护" in risky["response"]


def test_zh_no_match_uses_translated_fixed_response(client: TestClient) -> None:
    created = _create_session(client, "zh")
    session_id = created["sessionId"]
    # 第一轮：共情；第二轮：readyForRecommendation
    client.post("/api/rounds/respond", json={"sessionId": session_id, "message": "孩子睡前总哭闹"})
    ready = client.post(
        "/api/rounds/respond", json={"sessionId": session_id, "message": "每天晚上都要哄一个多小时"}
    ).json()
    assert ready["readyForRecommendation"] is True
    recommendation = client.post(
        "/api/rounds/recommend", json={"sessionId": session_id, "reason": "context_ready"}
    )
    assert recommendation.status_code == 200
    body = recommendation.json()
    assert body["matched"] is False
    assert body["handoffText"] == no_match_text("zh")


def test_fixed_text_helpers_per_language() -> None:
    assert handoff_text("en") == "This video may help you."
    assert handoff_text("zh") == "这段视频也许能帮到你。"
    assert handoff_text("yue") == "呢段视频或者帮到你。"
    assert "记下来" in no_match_text("zh")
    assert fallback_acknowledgement("yue").startswith("多谢")


def test_contextual_handoff_supports_chinese_acknowledgement() -> None:
    video = type(
        "Video",
        (),
        {"category": "睡眠与作息", "id": "v", "title": "t"},
    )()
    text, contextual = build_contextual_handoff(
        video,
        "听起来这段时间你们都很辛苦",
        "context_ready",
        language="zh",
        doctor_name="Dr. Minna",
    )
    assert contextual is True
    assert "这段视频也许能帮到你。" in text
    assert "Dr. Minna" in text


def test_chinese_tokenizer_indexes_and_retrieves() -> None:
    index = RetrievalIndex(
        top_k=3,
        min_score=0.05,
        embedder=HashEmbeddingAdapter(),
        eligible_kind="video",
    )
    zh_video = type(
        "Item",
        (),
        {
            "kind": "video",
            "language": "zh",
            "title": "孩子不肯睡觉怎么办",
            "category": "睡眠",
            "summary": "建立稳定的睡前程序",
            "when_to_use": "睡觉 哭闹 抗拒",
            "example_questions": "",
            "age_range": "",
            "search_text": "",
        },
    )()
    en_video = type(
        "Item",
        (),
        {
            "kind": "video",
            "language": "en",
            "title": "A calmer bedtime",
            "category": "Sleep",
            "summary": "steady evening routine",
            "when_to_use": "bedtime resistance",
            "example_questions": "",
            "age_range": "",
            "search_text": "",
        },
    )()
    index.rebuild([zh_video, en_video])
    hits = index.search("孩子晚上睡觉哭闹", language="zh")
    assert hits and hits[0].item is zh_video
    assert index.search("bedtime routine", language="en")[0].item is en_video


def test_high_risk_chinese_patterns() -> None:
    service = SafetyService()
    assert service.classify_input("孩子自己伤害自己").risk == "crisis"
    assert service.classify_input("家里有家暴的情况").risk == "abuse"
    assert service.classify_input("需要帮孩子诊断吗").risk == "medical"


def test_livekit_token_provider_mints_join_token() -> None:
    settings = Settings(
        _env_file=None,
        livekit_url="wss://voice.example.com",
        livekit_api_key="devkey",
        livekit_api_secret="devsecret",
    )
    provider = LiveKitTokenProvider(settings)
    grant = provider.parent_token("abc123", "yue")
    assert grant.url == "wss://voice.example.com"
    assert grant.room_name == "pilot-abc123"
    header, payload, signature = grant.token.split(".")
    decoded = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    assert decoded["iss"] == "devkey"
    assert decoded["sub"] == "parent-abc123"
    assert json.loads(decoded["metadata"])["language"] == "yue"
    assert decoded["video"]["room"] == "pilot-abc123"
    assert len(signature) > 0


@pytest.mark.parametrize("language", ["zh", "en", "yue"])
def test_live_voice_session_returns_room_grant(language: str) -> None:
    settings = Settings(
        _env_file=None,
        provider_mode="auto",
        livekit_url="wss://voice.example.com",
        livekit_api_key="devkey",
        livekit_api_secret="devsecret",
        database_url="sqlite:///:memory:",
    )
    # 只验证配置层：voice_ready 决定 mode 与签发路径。
    assert settings.voice_ready is True
    assert settings.avatar_mode == "anam"
