"""Shared pytest fixtures for domain-isolated and integrated tests."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from minna.api.app import create_app
from minna.shared.store import default_store


@pytest.fixture(autouse=True)
def reset_state():
    default_store.reset()
    yield
    default_store.reset()


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


def login_and_consent(
    client: TestClient,
    phone: str = "+8613800138000",
    school_id: str = "sz_pilot",
    role: str = "parent",
    accept_consent: bool = True,
) -> tuple[str, dict[str, str]]:
    res = client.post(
        "/api/v1/auth/sms/verify",
        json={"phone_e164": phone, "otp_code": "123456", "school_id": school_id, "role": role},
    )
    assert res.status_code == 200
    body = res.json()
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    if role == "parent" and accept_consent:
        c_res = client.post("/api/v1/consent/accept", json={}, headers=headers)
        assert c_res.status_code == 200
    return body["user_id"], headers
