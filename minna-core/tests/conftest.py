"""Shared pytest fixtures for domain-isolated and integrated tests."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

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


class _FakeSelfhostOVHandler(BaseHTTPRequestHandler):
    """Minimal self-hosted OpenViking (:1933): temp_upload -> resources -> tasks.

    Returns a real ``viking://`` root_uri and never sees an Authorization
    header (the key-less self-host contract under Spec 13 T1.1).
    """

    seen_auth: list = []
    root_uri = "viking://resources/uploads/wave8-doc.md"

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        if self.path == "/api/v1/resources/temp_upload":
            self.seen_auth.append(self.headers.get("Authorization"))
            self._json(200, {"result": {"temp_file_id": "tmp_wave8"}})
        elif self.path == "/api/v1/resources":
            self._json(200, {"result": {"task_id": "task_wave8", "root_uri": self.root_uri}})
        else:
            self._json(404, {"error": "not found"})

    def do_GET(self):  # noqa: N802 - http.server API
        if self.path == "/api/v1/tasks/task_wave8":
            self._json(200, {"result": {"status": "completed"}})
        else:
            self._json(404, {"error": "not found"})

    def do_DELETE(self):  # noqa: N802 - http.server API
        # Self-host shape: DELETE /api/v1/resources?uri=...&recursive=true
        from urllib.parse import parse_qs, urlparse

        query = parse_qs(urlparse(self.path).query)
        if urlparse(self.path).path == "/api/v1/resources" and query.get("uri"):
            self._json(200, {"result": {"uri": query["uri"][0], "estimated_deleted_count": 1}})
        else:
            self._json(404, {"error": "not found"})

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence the test console
        pass


@pytest.fixture()
def fake_selfhost_ov(monkeypatch):
    """Point KB_FALLBACK_MODE=selfhosted at a local fake :1933 and return its base."""
    from minna.worker import ov_ingest

    _FakeSelfhostOVHandler.seen_auth = []
    server = HTTPServer(("127.0.0.1", 0), _FakeSelfhostOVHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setenv("KB_FALLBACK_MODE", "selfhosted")
    monkeypatch.setenv("OPENVIKING_SELFHOST_API_BASE", base)
    monkeypatch.delenv("OPENVIKING_SELFHOST_BASE", raising=False)
    monkeypatch.delenv("OPENVIKING_SELFHOST_KEY", raising=False)
    monkeypatch.delenv("OPENVIKING_CLOUD_API_BASE", raising=False)
    monkeypatch.delenv("OPENVIKING_CLOUD_SPACE_API_KEY", raising=False)
    monkeypatch.setattr(ov_ingest, "POLL_INTERVAL_SECONDS", 0.01)
    yield base
    server.shutdown()
    thread.join(timeout=5)
