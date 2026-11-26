from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient


def test_runtime_uses_mock_without_provider_key(client: TestClient) -> None:
    response = client.get("/api/runtime")
    assert response.status_code == 200
    assert response.json()["avatarMode"] == "mock"
    assert "LIVEKIT_API_KEY" in response.json()["missingConfiguration"]
    assert response.json()["conversationTextRecorded"] is False


def test_development_placeholder_media_is_served_from_configured_directory(
    client: TestClient,
) -> None:
    media_root = Path(client.app.state.container.settings.placeholder_media_dir)
    media_root.mkdir(parents=True, exist_ok=True)
    sample = media_root / "sample.webm"
    sample.write_bytes(b"test-video-bytes")
    try:
        response = client.get("/test-media/sample.webm")
        assert response.status_code == 200
        assert response.content == b"test-video-bytes"
        assert response.headers["content-type"] == "video/webm"
        assert response.headers["x-robots-tag"] == "noindex, nofollow"
        assert client.get("/test-media/sample.txt").status_code == 404
    finally:
        sample.unlink(missing_ok=True)


def test_approved_video_media_is_served_from_configured_directory(
    client: TestClient,
) -> None:
    media_root = Path(client.app.state.container.settings.video_media_dir)
    media_root.mkdir(parents=True, exist_ok=True)
    sample = media_root / "V001E.mp4"
    sample.write_bytes(b"approved-video-bytes")
    try:
        response = client.get("/media/videos/V001E.mp4")
        assert response.status_code == 200
        assert response.content == b"approved-video-bytes"
        assert response.headers["content-type"] == "video/mp4"
        assert response.headers["content-disposition"].startswith("inline;")
        assert response.headers["x-robots-tag"] == "noindex, nofollow"
        assert client.get("/media/videos/%2E%2E%2Fapp.db").status_code == 404
        assert client.get("/media/videos/V001E.txt").status_code == 404
    finally:
        sample.unlink(missing_ok=True)


def test_mock_session_supports_retrieval_and_multiple_turns(client: TestClient) -> None:
    session = client.post("/api/sessions").json()
    assert session["mode"] == "mock"

    first = client.post(
        "/api/mock/respond",
        json={"sessionId": session["sessionId"], "message": "My child refuses to start homework."},
    )
    assert first.status_code == 200
    assert first.json()["risk"] is None
    assert first.json()["sources"]
    assert "tiring" in first.json()["response"]

    second = client.post(
        "/api/mock/respond",
        json={"sessionId": session["sessionId"], "message": "What should I try first?"},
    )
    assert second.status_code == 200


def test_hybrid_round_recommends_one_active_video(
    client: TestClient,
    admin: tuple[TestClient, dict[str, str]],
) -> None:
    _, headers = admin
    video = client.post(
        "/api/admin/videos",
        headers=headers,
        json={
            "id": "bedtime-video",
            "title": "A calmer bedtime",
            "category": "Sleep and routines",
            "video_url": "https://example.com/bedtime.mp4",
            "summary": "Dr. Chau discusses bedtime struggles and calm evening routines for children.",
            "transcript": "",
            "when_to_use": "bedtime arguments sleep refusal evening routine",
            "example_questions": "Why does my child fight bedtime every night?",
            "age_range": "3-10",
            "limitations": "Not for urgent medical sleep concerns.",
            "language": "en",
            "duration_seconds": 180,
            "active": True,
            "placeholder": True,
        },
    )
    assert video.status_code == 201

    session = client.post("/api/sessions").json()
    first = client.post(
        "/api/rounds/respond",
        json={"sessionId": session["sessionId"], "message": "Bedtime is a battle every night."},
    )
    assert first.status_code == 200
    assert first.json()["readyForRecommendation"] is False
    second = client.post(
        "/api/rounds/respond",
        json={
            "sessionId": session["sessionId"],
            "message": "My six-year-old gets angry when we begin the bedtime routine.",
        },
    )
    assert second.status_code == 200
    assert second.json()["readyForRecommendation"] is True

    recommendation = client.post(
        "/api/rounds/recommend", json={"sessionId": session["sessionId"]}
    )
    assert recommendation.status_code == 200
    assert recommendation.json() == {
        "matched": True,
        "handoffText": (
            "Thank you for sharing what has been happening. I have enough context, and I found "
            "a Dr. Minna video "
            "that focuses on sleep and routines. This video may help you."
        ),
        "completionReason": "context_ready",
        "video": {
            "id": "bedtime-video",
            "title": "A calmer bedtime",
            "category": "Sleep and routines",
            "videoUrl": "https://example.com/bedtime.mp4",
            "thumbnailUrl": "",
            "captionUrl": "",
            "durationSeconds": 180,
        },
    }

    continued = client.post(
        "/api/rounds/continue-text", json={"sessionId": session["sessionId"]}
    )
    assert continued.status_code == 200
    assert "Welcome back" in continued.json()["response"]
    follow_up = client.post(
        "/api/rounds/follow-up",
        json={
            "sessionId": session["sessionId"],
            "message": "What was the main point of that video?",
        },
    )
    assert follow_up.status_code == 200
    assert "bedtime struggles" in follow_up.json()["response"]
    assert follow_up.json()["sources"] == ["bedtime-video"]


def test_active_approved_videos_exclude_placeholders_from_retrieval(
    client: TestClient,
    admin: tuple[TestClient, dict[str, str]],
) -> None:
    _, headers = admin
    common = {
        "category": "School transition",
        "video_url": "https://example.com/school-transition.mp4",
        "summary": "Approved guidance about helping a child prepare for starting primary school.",
        "transcript": "",
        "when_to_use": "primary school transition preparation confidence",
        "example_questions": "How can I prepare my child for primary school?",
        "age_range": "4-6",
        "limitations": "Not for urgent safeguarding concerns.",
        "language": "en",
        "duration_seconds": 180,
        "active": True,
    }
    placeholder = client.post(
        "/api/admin/videos",
        headers=headers,
        json={
            **common,
            "id": "placeholder-school-transition",
            "title": "[TEST] Primary school transition",
            "placeholder": True,
        },
    )
    approved = client.post(
        "/api/admin/videos",
        headers=headers,
        json={
            **common,
            "id": "approved-school-transition",
            "title": "Preparing for primary school",
            "placeholder": False,
        },
    )
    assert placeholder.status_code == 201
    assert approved.status_code == 201

    results = client.app.state.container.video_retrieval.search(
        "How can I prepare my child for primary school?"
    )

    assert results
    assert {result.item.id for result in results} == {"approved-school-transition"}


def test_hybrid_no_match_records_question_and_new_round_clears_context(
    client: TestClient,
    admin: tuple[TestClient, dict[str, str]],
) -> None:
    _, headers = admin
    session = client.post("/api/sessions").json()
    first_question = "How do I parent a child while travelling on a zeppelin?"
    client.post(
        "/api/rounds/respond",
        json={"sessionId": session["sessionId"], "message": first_question},
    )
    client.post(
        "/api/rounds/respond",
        json={
            "sessionId": session["sessionId"],
            "message": "The unusual travel schedule is the difficult part.",
        },
    )
    recommendation = client.post(
        "/api/rounds/recommend", json={"sessionId": session["sessionId"]}
    )
    assert recommendation.status_code == 200
    assert recommendation.json()["matched"] is False
    assert recommendation.json()["handoffText"] == (
        "That’s a great question, let me add it to the list so you can find the answers later."
    )
    questions = client.get("/api/admin/unanswered-questions?status=open", headers=headers)
    assert any(item["question"] == first_question for item in questions.json())

    restarted = client.post(f"/api/sessions/{session['sessionId']}/rounds")
    assert restarted.status_code == 200
    conversation = client.app.state.container.sessions.conversation(session["sessionId"])
    assert conversation is not None
    assert conversation.history == []
    assert conversation.phase == "voice"


def test_high_risk_input_uses_fixed_response(client: TestClient) -> None:
    session = client.post("/api/sessions").json()
    response = client.post(
        "/api/mock/respond",
        json={
            "sessionId": session["sessionId"],
            "message": "My child says they want to self-harm.",
        },
    )
    assert response.status_code == 200
    assert response.json()["risk"] == "crisis"
    assert "emergency services" in response.json()["response"]
    assert response.json()["sources"] == []


def test_openai_compatible_endpoint_relays_transcript_without_persona_answer(
    client: TestClient,
) -> None:
    response = client.post(
        "/v1/chat/completions",
        json={
            "model": "controlled-parenting-demo",
            "stream": True,
            "messages": [{"role": "user", "content": "Bedtime becomes a fight every evening."}],
        },
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.text.strip() == "data: [DONE]"


def test_openai_compatible_endpoint_ignores_idle_prompt(client: TestClient) -> None:
    response = client.post(
        "/v1/chat/completions",
        json={
            "model": "controlled-parenting-demo",
            "stream": True,
            "messages": [{"role": "user", "content": "What would you like help with today?"}],
        },
    )
    assert response.status_code == 200
    assert response.text.strip() == "data: [DONE]"


def test_openai_compatible_endpoint_ignores_anam_silence_control(client: TestClient) -> None:
    response = client.post(
        "/v1/chat/completions",
        json={
            "model": "controlled-parenting-demo",
            "stream": True,
            "messages": [
                {"role": "user", "content": "**User has been silent for 28 seconds.**"}
            ],
        },
    )
    assert response.status_code == 200
    assert response.text.strip() == "data: [DONE]"


def test_background_lyrics_do_not_create_a_response_or_coverage_gap(client: TestClient) -> None:
    session = client.post("/api/sessions").json()
    response = client.post(
        "/api/mock/respond",
        json={
            "sessionId": session["sessionId"],
            "message": "Maybe a place that is cold so you could hold me close",
        },
    )
    assert response.status_code == 200
    assert response.json()["ignored"] is True
    assert response.json()["response"] == ""
    with client.app.state.container.database.session_factory() as db:
        assert client.app.state.container.repository.list_unanswered(db) == []


def test_identity_question_uses_scoped_fixed_response(client: TestClient) -> None:
    session = client.post("/api/sessions").json()
    response = client.post(
        "/api/mock/respond",
        json={"sessionId": session["sessionId"], "message": "What is your name?"},
    )
    assert response.status_code == 200
    assert "Dr. Chau" in response.json()["response"]
    assert response.json()["sources"] == []
