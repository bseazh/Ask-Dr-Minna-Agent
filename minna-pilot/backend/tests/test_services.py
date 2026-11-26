from __future__ import annotations

import json
from typing import Any, cast

import pytest

from app.core.config import Settings
from app.core.security import hash_password, verify_password
from app.models import ContentItem, VideoItem
from app.services.answers import AnswerService, split_sentences
from app.services.input_gate import InputGate
from app.services.rag import (
    RetrievalIndex,
    RetrievedItem,
    cosine,
    is_non_parenting_prompt,
    vectorise,
)
from app.services.recommendations import RecommendationResult, RecommendationService
from app.services.routing import IntentRouter
from app.services.safety import SafetyService


def test_password_hash_round_trip() -> None:
    encoded = hash_password("correct horse battery staple")
    assert verify_password("correct horse battery staple", encoded)
    assert not verify_password("wrong", encoded)


def test_retrieval_vectors_favour_shared_terms() -> None:
    query = vectorise("bedtime sleep routine")
    sleep = vectorise("a predictable bedtime and sleep routine")
    unrelated = vectorise("starting homework after school")
    assert cosine(query, sleep) > cosine(query, unrelated)


def test_output_gate_blocks_medical_claims() -> None:
    service = SafetyService()
    assert service.sentence_is_safe("You could try one small routine tonight.")
    assert not service.sentence_is_safe("I diagnose your child with anxiety.")


def test_sentence_splitter_keeps_doctor_title_with_the_sentence() -> None:
    assert split_sentences("One point. Dr. Chau explains the next point.") == [
        "One point.",
        "Dr. Chau explains the next point.",
    ]


def test_input_gate_routes_accidental_ingestion_to_medical_safety() -> None:
    service = SafetyService()
    assert service.classify_input("My child swallowed some medicine.").risk == "medical"


def test_normal_fallback_does_not_use_crisis_language() -> None:
    service = SafetyService()
    fallback = service.insufficient_guidance_response()
    assert fallback == (
        "That’s a great question, let me add it to the list so you can find the answers later."
    )
    assert "emergency services" not in fallback


def test_retrieval_rejects_unrelated_small_talk() -> None:
    index = RetrievalIndex(top_k=3, min_score=0.12)
    item = type("Item", (), {"kind": "guidance", "search_text": "bedtime sleep routine child"})()
    index.rebuild([item])
    assert index.search("What is your name?") == []
    assert index.search("What would you like help with today?") == []
    assert is_non_parenting_prompt("It sounds as though this has been tiring.")


def test_input_gate_ignores_anam_silence_control_and_filters_history() -> None:
    gate = InputGate()
    silence = "**User has been silent for 28 seconds.**"
    assert gate.inspect(silence).reason == "provider_control_message"
    assert gate.valid_history(
        [
            {"role": "user", "content": "My child struggles at bedtime."},
            {"role": "assistant", "content": "Let us think about that."},
            {"role": "user", "content": silence},
        ]
    ) == [
        {"role": "user", "content": "My child struggles at bedtime."},
        {"role": "assistant", "content": "Let us think about that."},
    ]


def test_input_gate_removes_a_previously_ignored_background_turn_from_history() -> None:
    gate = InputGate()
    lyrics = "Maybe a place that is cold so you could hold me close"
    gate.mark_ignored(lyrics)
    assert gate.inspect(lyrics).reason == "previously_ignored"
    assert gate.valid_history(
        [
            {"role": "user", "content": lyrics},
            {"role": "user", "content": "My child struggles to sleep."},
        ]
    ) == [{"role": "user", "content": "My child struggles to sleep."}]


@pytest.mark.asyncio
async def test_deepseek_router_uses_search_tool_for_parenting(monkeypatch: pytest.MonkeyPatch) -> None:
    response_payload = {
        "choices": [
            {
                "message": {
                    "tool_calls": [
                        {
                            "function": {
                                "name": "search_approved_knowledge",
                                "arguments": json.dumps({"query": "child upset during the night"}),
                            }
                        }
                    ]
                }
            }
        ]
    }

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return response_payload

    class FakeClient:
        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, *args: object, **kwargs: object) -> FakeResponse:
            return FakeResponse()

    monkeypatch.setattr("app.services.routing.httpx.AsyncClient", lambda **_: FakeClient())
    router = IntentRouter(
        Settings(
            _env_file=None,
            llm_api_key="configured",
            llm_base_url="https://api.deepseek.example/v1",
        )
    )
    decision = await router.route("My child gets upset at night.", [])
    assert decision.intent == "parenting"
    assert decision.search_query == "child upset during the night"
    assert decision.provider_used


@pytest.mark.asyncio
async def test_grounded_answer_fails_closed_on_unknown_source_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response_payload = {
        "choices": [
            {
                "message": {
                    "tool_calls": [
                        {
                            "function": {
                                "name": "deliver_grounded_answer",
                                "arguments": json.dumps(
                                    {
                                        "source_ids": ["invented-source"],
                                        "answer": "Use advice that was never approved.",
                                    }
                                ),
                            }
                        }
                    ]
                }
            }
        ]
    }

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return response_payload

    class FakeClient:
        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, *args: object, **kwargs: object) -> FakeResponse:
            return FakeResponse()

    monkeypatch.setattr("app.services.answers.httpx.AsyncClient", lambda **_: FakeClient())
    settings = Settings(_env_file=None, llm_api_key="configured")
    safety = SafetyService()
    service = AnswerService(settings, safety)
    item = ContentItem(
        id="approved-source",
        kind="guidance",
        title="Bedtime",
        category="Sleep",
        guidance="Use one calm and predictable bedtime step.",
        when_to_use="bedtime struggles",
        limitations="General guidance only.",
    )
    result = await service.compose(
        "My child struggles at bedtime.",
        [RetrievedItem(item=item, score=0.9)],
        [],
    )
    assert result.source_ids == ()
    assert result.text == safety.insufficient_guidance_response()


async def recommendation_with_acknowledgement(
    monkeypatch: pytest.MonkeyPatch,
    acknowledgement: str,
    query: str,
) -> tuple[RecommendationResult, dict[str, Any], VideoItem]:
    response_payload = {
        "choices": [
            {
                "message": {
                    "tool_calls": [
                        {
                            "function": {
                                "name": "select_video",
                                "arguments": json.dumps(
                                    {
                                        "video_id": "bedtime-video",
                                        "acknowledgement": acknowledgement,
                                    }
                                ),
                            }
                        }
                    ]
                }
            }
        ]
    }
    captured: dict[str, Any] = {}

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return response_payload

    class FakeClient:
        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, *args: object, **kwargs: object) -> FakeResponse:
            captured["payload"] = kwargs["json"]
            return FakeResponse()

    class FakeRetrieval:
        def __init__(self, video: VideoItem) -> None:
            self.video = video

        def search(self, _query: str, language: str | None = None) -> list[RetrievedItem]:
            return [RetrievedItem(self.video, 0.92)]

    video = VideoItem(
        id="bedtime-video",
        title="A calmer bedtime",
        category="Sleep and Routines",
        video_url="https://example.com/bedtime.mp4",
        summary="A doctor-approved video about bedtime struggles.",
        when_to_use="bedtime resistance and evening routines",
    )
    monkeypatch.setattr("app.services.recommendations.httpx.AsyncClient", lambda **_: FakeClient())
    service = RecommendationService(
        Settings(_env_file=None, llm_api_key="configured"),
        cast(RetrievalIndex, FakeRetrieval(video)),
    )
    result = await service.recommend(query)
    return result, captured["payload"], video


@pytest.mark.asyncio
async def test_video_selection_builds_checked_contextual_handoff_and_redacts_private_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, payload, video = await recommendation_with_acknowledgement(
        monkeypatch,
        "It sounds like bedtime has become difficult for both of you.",
        "Bedtime is difficult. Contact Sam at sam@example.com or +853 6688 1234.",
    )

    assert result.video is video
    assert result.handoff_contextual is True
    assert result.handoff_text == (
        "It sounds like bedtime has become difficult for both of you. "
        "I have enough context, and I found a Dr. Minna video that focuses on sleep and routines. "
        "This video may help you."
    )
    user_content = payload["messages"][-1]["content"]
    assert user_content.count("[private detail]") == 2
    assert "sam@example.com" not in user_content
    assert "6688 1234" not in user_content


@pytest.mark.parametrize(
    "unsafe_acknowledgement",
    [
        "You should try a strict bedtime routine tonight.",
        "Your child appears anxious about bedtime lately.",
    ],
)
@pytest.mark.asyncio
async def test_contextual_handoff_rejects_unsafe_text_but_keeps_the_approved_video(
    monkeypatch: pytest.MonkeyPatch,
    unsafe_acknowledgement: str,
) -> None:
    result, _, video = await recommendation_with_acknowledgement(
        monkeypatch,
        unsafe_acknowledgement,
        "My child gets upset when bedtime begins.",
    )

    assert result.video is video
    assert result.handoff_contextual is False
    assert result.handoff_text == (
        "Thank you for sharing what has been happening. "
        "I have enough context, and I found a Dr. Minna video that focuses on sleep and routines. "
        "This video may help you."
    )
