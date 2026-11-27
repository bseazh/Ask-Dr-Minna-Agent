from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

os.environ["APP_ENV"] = "test"
os.environ["PROVIDER_MODE"] = "mock"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["PLACEHOLDER_MEDIA_DIR"] = "/tmp/dr-chau-placeholder-media-tests"
os.environ["VIDEO_MEDIA_DIR"] = "/tmp/dr-chau-approved-video-media-tests"
os.environ["LOG_PATH"] = "/tmp/dr-chau-avatar-tests.jsonl"
os.environ["DEV_RAW_TURN_LOG_ENABLED"] = "false"
os.environ["DEV_RAW_TURN_LOG_PATH"] = "/tmp/dr-chau-avatar-raw-turn-tests.jsonl"
os.environ["ADMIN_PASSWORD"] = "test-password"
os.environ["ANAM_API_KEY"] = ""
os.environ["ANAM_PERSONA_ID"] = ""
os.environ["ANAM_AVATAR_ID"] = ""
os.environ["ANAM_VOICE_ID"] = ""
os.environ["ANAM_LLM_ID"] = ""
os.environ["ANAM_CUSTOM_LLM_SHARED_SECRET"] = ""
os.environ["LLM_API_KEY"] = ""
os.environ["RAG_EMBEDDING_MODE"] = "hash"
os.environ["RAG_MIN_SCORE"] = "0.12"
os.environ["RAG_MIN_MARGIN"] = "0"

from app.core.config import get_settings  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture
def client() -> TestClient:
    get_settings.cache_clear()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def admin(client: TestClient) -> tuple[TestClient, dict[str, str]]:
    response = client.post("/api/admin/login", json={"password": "test-password"})
    assert response.status_code == 200
    return client, {"X-CSRF-Token": response.json()["csrfToken"]}
