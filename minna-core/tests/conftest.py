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


@pytest.fixture(autouse=True)
def no_background_memory_update(monkeypatch):
    """Wave 16: keep the Layer-2 background memory refresh OFF by default.

    The refresh is a fire-and-forget LLM call fired after the answer; leaving
    it on would append extra requests to the fake LLM servers and break the
    request-count assertions. ``test_brain_memory.py`` re-enables it.
    """
    monkeypatch.setenv("MINNA_MEMORY_UPDATE", "0")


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
    seen_webdav_deletes: list = []
    seen_api_deletes: list = []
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
        # Spec 15 fix: the online instance exposes deletes over WebDAV
        # (/webdav/resources/<path> -> 204); the API DELETE below stays as the
        # legacy fallback shape (DELETE /api/v1/resources?uri=...&recursive=true).
        if self.path.startswith("/webdav/resources/"):
            self.seen_webdav_deletes.append(self.path)
            self._no_content(204)
            return
        from urllib.parse import parse_qs, urlparse

        query = parse_qs(urlparse(self.path).query)
        if urlparse(self.path).path == "/api/v1/resources" and query.get("uri"):
            self.seen_api_deletes.append(query["uri"][0])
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

    def _no_content(self, code: int) -> None:
        """RFC-compliant bodyless reply (204 WebDAV DELETE)."""
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):  # silence the test console
        pass


@pytest.fixture()
def fake_selfhost_ov(monkeypatch):
    """Point KB_FALLBACK_MODE=selfhosted at a local fake :1933 and return its base."""
    from minna.worker import ov_ingest

    _FakeSelfhostOVHandler.seen_auth = []
    _FakeSelfhostOVHandler.seen_webdav_deletes = []
    _FakeSelfhostOVHandler.seen_api_deletes = []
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


@pytest.fixture()
def fake_ov_seen(fake_selfhost_ov):
    """Seen-request lists owned by the pytest-loaded handler class.

    Tests must assert on these references instead of importing
    ``_FakeSelfhostOVHandler`` from ``tests.conftest``: there is no
    ``tests/__init__.py``, so pytest loads conftest.py as module ``conftest``
    while ``from tests.conftest import ...`` builds a second module object —
    two distinct classes, each with its own class-level ``seen_*`` lists.
    """
    return {
        "webdav": _FakeSelfhostOVHandler.seen_webdav_deletes,
        "api": _FakeSelfhostOVHandler.seen_api_deletes,
    }
