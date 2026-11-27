from __future__ import annotations

from fastapi.testclient import TestClient


def test_admin_requires_password(client: TestClient) -> None:
    assert client.get("/api/admin/content").status_code == 401
    assert client.post("/api/admin/login", json={"password": "wrong"}).status_code == 401


def test_admin_can_create_and_immediately_update_content(
    admin: tuple[TestClient, dict[str, str]],
) -> None:
    client, headers = admin
    payload = {
        "kind": "guidance",
        "title": "A calm school morning",
        "category": "Routines",
        "guidance": "Prepare one small choice the night before and keep the first morning step predictable.",
        "when_to_use": "morning routine, leaving for school",
        "limitations": "General educational guidance only.",
    }
    created = client.post("/api/admin/content", json=payload, headers=headers)
    assert created.status_code == 201
    item_id = created.json()["id"]

    payload["guidance"] = "Prepare clothes the night before and agree on one clear first step."
    updated = client.put(f"/api/admin/content/{item_id}", json=payload, headers=headers)
    assert updated.status_code == 200
    assert updated.json()["guidance"] == payload["guidance"]

    items = client.get("/api/admin/content", params={"query": "school morning"})
    assert items.status_code == 200
    assert any(item["id"] == item_id for item in items.json())


def test_admin_write_requires_csrf(admin: tuple[TestClient, dict[str, str]]) -> None:
    client, _ = admin
    response = client.post(
        "/api/admin/content",
        json={
            "kind": "guidance",
            "title": "Blocked write",
            "category": "Test",
            "guidance": "This write should not pass without the CSRF header.",
            "when_to_use": "test",
            "limitations": "test",
        },
    )
    assert response.status_code == 403


def test_unmatched_question_is_visible_to_admin_and_can_be_reviewed(
    client: TestClient,
) -> None:
    session = client.post("/api/sessions").json()
    question = "How can I help my child prepare for school on a zeppelin?"
    client.app.state.container.retrieval._entries = []
    response = client.post(
        "/api/mock/respond",
        json={"sessionId": session["sessionId"], "message": question},
    )
    assert response.status_code == 200
    assert response.json()["response"] == (
        "That’s a great question, let me add it to the list so you can find the answers later."
    )

    login = client.post("/api/admin/login", json={"password": "test-password"})
    headers = {"X-CSRF-Token": login.json()["csrfToken"]}
    pending = client.get("/api/admin/unanswered-questions?status=open")
    assert pending.status_code == 200
    item = next(item for item in pending.json() if item["question"] == question)
    assert item["occurrence_count"] == 1

    updated = client.put(
        f"/api/admin/unanswered-questions/{item['id']}",
        json={"status": "reviewed"},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "reviewed"


def test_unmatched_question_can_be_approved_as_active_guidance(
    client: TestClient,
) -> None:
    question_text = "How can I help my child settle into a new school?"
    with client.app.state.container.database.session_factory() as db:
        question = client.app.state.container.repository.record_unanswered(db, question_text)
        question_id = question.id

    login = client.post("/api/admin/login", json={"password": "test-password"})
    headers = {"X-CSRF-Token": login.json()["csrfToken"]}
    payload = {
        "title": "Settling into a new school",
        "category": "School transitions",
        "guidance": (
            "Keep one familiar routine steady and invite the child to name one thing "
            "they want to understand about the new school."
        ),
        "when_to_use": "starting a new school, changing schools",
        "limitations": "Ask the school for direct support if distress continues.",
    }

    status_only_conversion = client.put(
        f"/api/admin/unanswered-questions/{question_id}",
        json={"status": "converted"},
        headers=headers,
    )
    assert status_only_conversion.status_code == 422

    converted = client.post(
        f"/api/admin/unanswered-questions/{question_id}/convert",
        json=payload,
        headers=headers,
    )

    assert converted.status_code == 201
    result = converted.json()
    assert result["question"]["status"] == "converted"
    assert result["content"]["kind"] == "guidance"
    assert question_text in result["content"]["when_to_use"]
    assert payload["when_to_use"] in result["content"]["when_to_use"]

    search_results = client.app.state.container.retrieval.search(question_text)
    assert any(item.item.id == result["content"]["id"] for item in search_results)

    duplicate = client.post(
        f"/api/admin/unanswered-questions/{question_id}/convert",
        json=payload,
        headers=headers,
    )
    assert duplicate.status_code == 409
