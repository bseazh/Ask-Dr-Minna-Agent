"""Domain 5 standalone tests: Opt-In Action Plans, Return Greeting & Session Reports."""
from __future__ import annotations

from tests.conftest import login_and_consent


def test_action_plan_requires_opt_in_and_drives_return_greeting(client):
    _, headers = login_and_consent(client)

    # Declined opt-in must NOT save.
    declined = client.post(
        "/api/v1/plans",
        json={"session_id": "ses_1", "title": "起床小游戏", "detail": "猜动物叫声", "opt_in_confirmed": False},
        headers=headers,
    )
    assert declined.json()["saved"] is False
    assert client.get("/api/v1/plans", headers=headers).json()["plans"] == []

    # Confirmed opt-in saves and powers return greeting.
    saved = client.post(
        "/api/v1/plans",
        json={"session_id": "ses_1", "title": "起床小游戏", "detail": "猜动物叫声", "opt_in_confirmed": True},
        headers=headers,
    )
    assert saved.json()["saved"] is True
    greeting = client.get("/api/v1/plans/return-greeting", headers=headers).json()
    assert greeting["has_saved_plan"] is True
    assert "起床小游戏" in greeting["greeting_zh"]

    report = client.post("/api/v1/sessions/ses_1/report", headers=headers).json()
    assert report["style_check_passed"] is True
