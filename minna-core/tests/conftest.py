"""Shared pytest fixtures for domain-isolated and integrated tests."""
from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from minna.api.app import create_app
from minna.shared.store import default_store

# Phase 4: the test database is the only persistence the suites may touch.
# Rows seeded by the initial migration must survive every truncate.
SCHOOL_SEEDS = (
    {"id": "sz_pilot", "code": "sz_pilot", "name": "深圳试点学校"},
    {"id": "mo_pilot", "code": "mo_pilot", "name": "澳门试点学校"},
)

# Every business table, minus ``schools`` (re-seeded below) and
# ``alembic_version`` (migration bookkeeping must never be truncated).
BUSINESS_TABLES = (
    "audit_logs",
    "payment_proofs",
    "safety_alerts",
    "minute_ledger",
    "session_memory",
    "session_reports",
    "action_plans",
    "chat_messages",
    "chat_sessions",
    "media_catalog_items",
    "knowledge_reviews",
    "knowledge_versions",
    "knowledge_assets",
    "deletion_requests",
    "consent_records",
    "user_identities",
    "users",
    "job_queue",
)


def reset_postgres() -> None:
    """Truncate every business table and re-seed the reference rows.

    ``minute_ledger`` installs a row-level append-only trigger (UPDATE/DELETE
    only); TRUNCATE is statement-level and therefore allowed.
    """
    from sqlalchemy import text

    from minna.db.session import get_engine

    with get_engine().begin() as conn:
        conn.execute(
            text(f"TRUNCATE TABLE {', '.join(BUSINESS_TABLES)} RESTART IDENTITY CASCADE")
        )
        for school in SCHOOL_SEEDS:
            conn.execute(
                text("INSERT INTO schools (id, code, name) VALUES (:id, :code, :name) ON CONFLICT (id) DO NOTHING"),
                school,
            )

    from minna.domains.catalog import service as catalog_service

    catalog_service.ensure_catalog_seed()


@pytest.fixture(autouse=True)
def reset_state():
    default_store.reset()
    reset_postgres()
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


class _FakeOVUpstreamHandler(BaseHTTPRequestHandler):
    """Minimal OpenViking-shaped upstream for gateway tests.

    Records every request (method, path, trusted headers, raw body) in a
    class-level ``seen`` list so tests can assert the gateway injected the
    root key, the three identity headers and forwarded CJK bodies untouched.
    Search/read/shelf/task/upload/delete answers mirror the OV 0.5.x shapes
    the gateway and worker consume.
    """

    seen: list = []
    seen_auth: list = []
    seen_webdav_deletes: list = []
    seen_api_deletes: list = []
    root_uri = "viking://resources/uploads/wave8-doc.md"

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        self._record("POST", self.path, body)
        if self.path == "/api/v1/resources/temp_upload":
            self.seen_auth.append(self.headers.get("Authorization"))
            self._json(200, {"result": {"temp_file_id": "tmp_wave8"}})
        elif self.path == "/api/v1/resources":
            self._json(200, {"result": {"task_id": "task_wave8", "root_uri": self.root_uri}})
        elif self.path == "/api/v1/search/search":
            self._json(200, {"result": {"sources": self.search_sources}})
        elif self.path == "/api/v1/search/find":
            self._json(200, {"result": {"sources": self.find_sources}})
        else:
            self._json(404, {"error": "not found"})

    def do_GET(self):  # noqa: N802 - http.server API
        self._record("GET", self.path, b"")
        from urllib.parse import parse_qs, urlparse

        parsed = urlparse(self.path)
        if parsed.path == "/api/v1/tasks/task_wave8":
            self._json(200, {"result": {"status": "completed"}})
        elif parsed.path == "/api/v1/content/read":
            self._json(200, {"status": "ok", "result": self.bodies.get("read", "")})
        elif parsed.path == "/api/v1/content/overview":
            self._json(200, {"status": "ok", "result": self.bodies.get("overview", "")})
        elif parsed.path == "/api/v1/fs/ls":
            self._json(200, {"status": "ok", "result": self.shelf_entries})
        else:
            self._json(404, {"error": "not found"})

    def do_DELETE(self):  # noqa: N802 - http.server API
        self._record("DELETE", self.path, b"")
        from urllib.parse import parse_qs, urlparse

        # WebDAV plane first (/webdav/resources/<path> -> 204), then the
        # legacy API shape (DELETE /api/v1/resources?uri=...&recursive=true).
        if self.path.startswith("/webdav/resources/"):
            self.seen_webdav_deletes.append(self.path)
            self._no_content(204)
            return
        query = parse_qs(urlparse(self.path).query)
        if urlparse(self.path).path == "/api/v1/resources" and query.get("uri"):
            self.seen_api_deletes.append(query["uri"][0])
            self._json(200, {"result": {"uri": query["uri"][0], "estimated_deleted_count": 1}})
        else:
            self._json(404, {"error": "not found"})

    # --- configurable payloads (class attrs so a test can retarget them) ---

    search_sources = [
        {
            "uri": "viking://resources/parenting-books/dr-minna-library-xian-lian-xin-zai-jiao-lu/p1.md",
            "abstract": "先连接情绪，再处理行为。",
            "score": 0.72,
        }
    ]
    find_sources = [
        {
            "uri": "viking://resources/parenting-books/dr-minna-library-xian-lian-xin-zai-jiao-lu/p1.md",
            "abstract": "先连接情绪，再处理行为。",
            "score": 0.78,
        },
        {
            "uri": "viking://resources/parenting-books/iy-time-out-to-calm-down/p1.md",
            "abstract": "冷静暂停的步骤。",
            "score": 0.55,
        },
        {
            "uri": "viking://resources/parenting-books/iy-ignore/p1.md",
            "abstract": "温和忽略法。",
            "score": 0.31,
        },
    ]
    bodies = {
        "read": (
            "第二章 先连心，再教路。孩子发脾气的时候，先蹲下来帮他把情绪说出名字，"
            "等他平静一点再用一句他能听懂的话讲清楚界限在哪里，最后给他一个可以自己做的小选择。"
        ),
        "overview": "第一章 情绪像水：先接住再引导。第二章 教路：界限、后果与小选择的日常练习。",
    }
    shelf_entries = [
        {
            "uri": "viking://resources/parenting-books/dr-minna-library-xian-lian-xin-zai-jiao-lu",
            "abstract": "周博士核心书",
            "isDir": True,
            "modTime": "2026-12-10 10:00:00",
        }
    ]

    # --- bookkeeping ---

    def _record(self, method: str, path: str, body: bytes) -> None:
        self.seen.append(
            {
                "method": method,
                "path": path,
                "api_key": self.headers.get("X-API-Key"),
                "account": self.headers.get("X-OpenViking-Account"),
                "user": self.headers.get("X-OpenViking-User"),
                "role": self.headers.get("X-OpenViking-Role"),
                "authorization": self.headers.get("Authorization"),
                "body": body,
            }
        )

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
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


def _free_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _serve_http(handler_cls):
    server = HTTPServer(("127.0.0.1", 0), handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_address[1]}"


def _stop_http(server, thread) -> None:
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def _serve_fastapi(app):
    """Run a FastAPI app on a real ephemeral port in a background thread."""
    import uvicorn

    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    import time

    end = time.monotonic() + 10
    while not server.started and time.monotonic() < end:
        threading.Event().wait(0.05)
    assert server.started, "gateway uvicorn server did not start"
    return server, thread, f"http://127.0.0.1:{port}"


def _stop_fastapi(server, thread) -> None:
    server.should_exit = True
    thread.join(timeout=10)


# Canned payload attrs a test may retarget on ``_FakeOVUpstreamHandler``;
# ``fake_ov_upstream`` restores them so one test never leaks into the next.
_FAKE_OV_PAYLOAD_ATTRS = ("search_sources", "find_sources", "bodies", "shelf_entries")

_FAKE_OV_PAYLOAD_DEFAULTS = {
    name: getattr(_FakeOVUpstreamHandler, name) for name in _FAKE_OV_PAYLOAD_ATTRS
}


@pytest.fixture()
def fake_ov_upstream(monkeypatch):
    """A fake OpenViking upstream plus the env that points the gateway at it.

    The gateway reads its OpenViking base / root key / tenant identity per
    call from ``minna.ov_gateway.config``, so setting the env here is enough:
    nothing is fixed at import time.
    """
    _FakeOVUpstreamHandler.seen = []
    _FakeOVUpstreamHandler.seen_auth = []
    _FakeOVUpstreamHandler.seen_webdav_deletes = []
    _FakeOVUpstreamHandler.seen_api_deletes = []
    for name, default in _FAKE_OV_PAYLOAD_DEFAULTS.items():
        setattr(_FakeOVUpstreamHandler, name, default)
    server, thread, base = _serve_http(_FakeOVUpstreamHandler)
    monkeypatch.setenv("OPENVIKING_SELFHOST_API_BASE", base)
    monkeypatch.setenv("OPENVIKING_ROOT_API_KEY", "test-root-key")
    monkeypatch.delenv("MINNA_OV_ACCOUNT", raising=False)
    monkeypatch.delenv("MINNA_OV_SERVICE_USER", raising=False)
    yield base
    _stop_http(server, thread)


@pytest.fixture()
def fake_ov_gateway(monkeypatch, fake_ov_upstream):
    """A real HTTP gateway (the business API app) in front of the fake upstream.

    Yields the gateway base URL and wires ``MINNA_OV_GATEWAY_BASE`` +
    ``MINNA_CORE_INTERNAL_TOKEN`` so brain / worker / admin callers reach it
    exactly like they would in production. The gateway runs in this process,
    so its own outbound dials still honour the upstream env from
    ``fake_ov_upstream``.
    """
    from minna.api.app import create_app

    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "test-internal-token")
    monkeypatch.setenv("KB_FALLBACK_MODE", "selfhosted")
    monkeypatch.delenv("OPENVIKING_CLOUD_API_BASE", raising=False)
    monkeypatch.delenv("OPENVIKING_CLOUD_SPACE_API_KEY", raising=False)
    server, thread, base = _serve_fastapi(create_app())
    monkeypatch.setenv("MINNA_OV_GATEWAY_BASE", base)
    try:
        yield base
    finally:
        _stop_fastapi(server, thread)


@pytest.fixture()
def fake_ov_seen(fake_ov_gateway):
    """Seen-request lists owned by the pytest-loaded upstream handler class.

    Tests must assert on these references instead of importing
    ``_FakeOVUpstreamHandler`` from ``tests.conftest``: there is no
    ``tests/__init__.py``, so pytest loads conftest.py as module ``conftest``
    while ``from tests.conftest import ...`` builds a second module object —
    two distinct classes, each with its own class-level ``seen_*`` lists.
    The same goes for retargeting canned payloads: mutate them through
    ``fake_ov_seen["handler"]``, never through a direct ``tests.conftest``
    import.
    """
    return {
        "all": _FakeOVUpstreamHandler.seen,
        "auth": _FakeOVUpstreamHandler.seen_auth,
        "webdav": _FakeOVUpstreamHandler.seen_webdav_deletes,
        "api": _FakeOVUpstreamHandler.seen_api_deletes,
        "handler": _FakeOVUpstreamHandler,
    }


@pytest.fixture()
def fake_selfhost_ov(fake_ov_gateway):
    """Historic name of ``fake_ov_gateway`` kept for the media/ingest suites.

    Phase 1: the KB self-hosted leg runs through the trusted gateway, so the
    suites only need ``KB_FALLBACK_MODE=selfhosted`` plus a reachable gateway
    base; the fake upstream behind it answers the OpenViking shape.
    """
    return fake_ov_gateway


def spin_gateway_stack(upstream_handler_cls):
    """Gateway (real HTTP) in front of a custom fake upstream; env fully wired.

    Returns ``(gateway_base, stop)``. ``stop()`` tears both servers down and
    restores the environment. Use this in tests that need a *custom* upstream
    handler class; fixture-based tests should prefer ``fake_ov_gateway``.
    """
    from minna.api.app import create_app

    upstream_handler_cls.seen = getattr(upstream_handler_cls, "seen", [])
    watched = (
        "OPENVIKING_SELFHOST_API_BASE", "OPENVIKING_ROOT_API_KEY",
        "MINNA_CORE_INTERNAL_TOKEN", "MINNA_OV_GATEWAY_BASE",
        "KB_FALLBACK_MODE",
    )
    saved = {key: os.environ.get(key) for key in watched}

    server = HTTPServer(("127.0.0.1", 0), upstream_handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    os.environ["OPENVIKING_SELFHOST_API_BASE"] = f"http://127.0.0.1:{server.server_address[1]}"
    os.environ["OPENVIKING_ROOT_API_KEY"] = "test-root-key"
    os.environ["MINNA_CORE_INTERNAL_TOKEN"] = "test-internal-token"
    os.environ["KB_FALLBACK_MODE"] = "selfhosted"
    gw_server, gw_thread, gw_base = _serve_fastapi(create_app())
    os.environ["MINNA_OV_GATEWAY_BASE"] = gw_base

    def stop() -> None:
        _stop_fastapi(gw_server, gw_thread)
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    return gw_base, stop
