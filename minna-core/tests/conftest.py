"""Shared pytest fixtures for domain-isolated and integrated tests."""
from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from minna.api.app import create_app
from minna.brain import context_assembler
from minna.brain import state_machine as sm
from minna.shared import login_throttle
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
    # Phase 2 commit-state tables FK -> chat_sessions/users: truncate first.
    "memory_commit_jobs",
    "parent_memory_settings",
    # F11 (D-F11-1): FK -> users, must clear before the parent accounts.
    "parent_memory_off_periods",
    "chat_messages",
    "chat_sessions",
    "media_catalog_items",
    "knowledge_reviews",
    "knowledge_versions",
    "knowledge_assets",
    "deletion_requests",
    # WP6.2c: FK -> users/schools, must clear before the parent accounts.
    "survey_participations",
    "consent_records",
    "school_invites",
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
    context_assembler.reset_all()
    sm.reset_all()
    login_throttle.reset_attempts()
    yield
    default_store.reset()
    context_assembler.reset_all()
    sm.reset_all()
    login_throttle.reset_attempts()


@pytest.fixture(autouse=True)
def force_non_production_env(monkeypatch):
    """WP2: every test runs pinned to a non-production environment.

    Production flips security-relevant switches (fixed OTP forced off,
    username login closed, default accounts never seeded) in later WP2
    steps; pinning ``MINNA_ENV`` here keeps every case on the dev behaviour
    regardless of the shell environment the suite is started from.
    """
    monkeypatch.setenv("MINNA_ENV", "development")


@pytest.fixture(autouse=True)
def no_background_memory_update(monkeypatch):
    """Phase 3: keep the judgment's Layer-2 slot merge OFF by default.

    The post-answer background extraction is retired; ``MINNA_MEMORY_UPDATE``
    now gates the per-turn merged judgment's slot merge into the working
    memory. Keeping it off by default keeps the fake LLM servers'
    request-count assertions deterministic (a router-on test sees exactly one
    judgment call and one answer call); ``test_brain_memory.py`` re-enables it
    where the merged picture itself is under test.
    """
    monkeypatch.setenv("MINNA_MEMORY_UPDATE", "0")


@pytest.fixture()
def client() -> TestClient:
    return TestClient(create_app())


# Fixture-side passwords for the accounts the tests seed themselves. They
# satisfy the WP2 password policy (>= 8 chars, letters + digits) before that
# rule even lands, so tightening it later cannot break the suites.
TEST_PASSWORDS = {
    "parent": "ParentTest2026a",
    "uploader": "UploaderTest2026a",
    "reviewer": "ReviewerTest2026a",
    "ops": "OpsTest2026a",
}


def fixture_password(role: str) -> str:
    return TEST_PASSWORDS.get(role) or TEST_PASSWORDS["parent"]


def seed_account(
    phone: str,
    school_id: str = "sz_pilot",
    role: str = "parent",
    password: str | None = None,
) -> str:
    """Create the account straight in the test database (WP2 step 1).

    The old fixture went through ``POST /api/v1/auth/sms/verify``, which both
    created the account *and* trusted the request's ``role``/``school_id`` —
    the A9 privilege-escalation hole. Tests must not rely on that path any
    more: the row is inserted here and the token comes from the password
    login endpoint instead.

    Semantics mirror the OTP login it replaces: an existing phone keeps its
    role/school (only the password identity is re-pinned so the fixture can
    always sign in with a known password); a parent gets the same idempotent
    1200s welcome grant and no pre-accepted consent, exactly like a first
    OTP login used to produce.
    """
    from sqlalchemy import select

    from minna.db.models import User, UserIdentity
    from minna.db.session import get_session_factory
    from minna.domains.admin_users.service import hash_password
    from minna.shared.store import new_id

    pw = password or fixture_password(role)
    factory = get_session_factory()
    with factory() as db:
        row = db.scalar(select(User).where(User.phone_e164 == phone))
        if row is None:
            uid = new_id("usr")
            db.add(
                User(
                    id=uid,
                    school_id=school_id,
                    phone_e164=phone,
                    role=role,
                    # No pre-accepted consent: exactly what a first OTP login
                    # produced, so accept_consent still drives /consent/accept.
                    consent_version=None,
                    status="active",
                )
            )
            db.add(
                UserIdentity(
                    id=new_id("ide"),
                    school_id=school_id,
                    user_id=uid,
                    provider="phone",
                    provider_uid=phone,
                )
            )
            db.add(
                UserIdentity(
                    id=new_id("ide"),
                    school_id=school_id,
                    user_id=uid,
                    provider="password_hash",
                    provider_uid=f"{uid}:{hash_password(pw)}",
                )
            )
            if role == "parent":
                # Same idempotent welcome grant a first OTP login produces.
                from minna.domains.auth_consent.service import _grant_initial_minutes_pg

                _grant_initial_minutes_pg(db, uid, school_id)
            db.commit()
            return uid
        uid = row.id
        pinned = f"{uid}:{hash_password(pw)}"
        pw_row = db.scalar(
            select(UserIdentity).where(
                UserIdentity.user_id == uid,
                UserIdentity.provider == "password_hash",
            )
        )
        if pw_row is None:
            db.add(
                UserIdentity(
                    id=new_id("ide"),
                    school_id=row.school_id,
                    user_id=uid,
                    provider="password_hash",
                    provider_uid=pinned,
                )
            )
        else:
            pw_row.provider_uid = pinned
        db.commit()
        return uid


def login_and_consent(
    client: TestClient,
    phone: str = "+8613800138000",
    school_id: str = "sz_pilot",
    role: str = "parent",
    accept_consent: bool = True,
) -> tuple[str, dict[str, str]]:
    """Seed the account in the DB, then issue its token directly (WP2 step 1).

    Signature unchanged on purpose: the ~190 existing call sites keep working
    while the account-creation path stops trusting the request's ``role``.

    The token is signed with the very same ``issue_access_token`` the login
    endpoints use, but the fixture does NOT call a login endpoint: both login
    handlers still lazily re-seed the four pilot accounts (until WP2 step 7
    removes that), which would pollute ledger tables behind "no extra rows"
    assertions. Tests that exercise the login endpoints themselves call them
    explicitly instead.
    """
    from sqlalchemy import select

    from minna.db.models import User
    from minna.db.session import get_session_factory
    from minna.domains.auth_consent import service as auth_service
    from minna.shared.store import default_store

    uid = seed_account(phone, school_id=school_id, role=role)
    with get_session_factory()() as db:
        row = db.scalar(select(User).where(User.id == uid))
        user = {
            "id": row.id,
            "school_id": row.school_id,
            "phone_e164": row.phone_e164,
            "role": row.role,
            "consent_version": row.consent_version,
        }
    token = auth_service.issue_access_token(default_store, user)
    headers = {"Authorization": f"Bearer {token}"}
    if role == "parent" and accept_consent:
        c_res = client.post("/api/v1/consent/accept", json={}, headers=headers)
        assert c_res.status_code == 200
    return uid, headers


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
    seen_fs_deletes: list = []
    created_sessions: set = set()
    root_uri = "viking://resources/uploads/wave8-doc.md"

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        self._record("POST", self.path, body)
        payload: dict = {}
        try:
            payload = json.loads(body) if body else {}
        except ValueError:
            payload = {}
        if self.path == "/api/v1/resources/temp_upload":
            self.seen_auth.append(self.headers.get("Authorization"))
            self._json(200, {"result": {"temp_file_id": "tmp_wave8"}})
        elif self.path == "/api/v1/resources":
            self._json(200, {"result": {"task_id": "task_wave8", "root_uri": self.root_uri}})
        elif self.path == "/api/v1/search/search":
            if payload.get("context_type") == "memory":
                # OV 0.5.6 buckets the list-mode reply; memory hits live in
                # ``memories`` and only appear when the caller asked for the
                # memory context type.
                self._json(200, {"result": {"memories": self.memory_hits, "total": len(self.memory_hits)}})
            else:
                self._json(200, {"result": {"sources": self.search_sources}})
        elif self.path == "/api/v1/search/find":
            self._json(200, {"result": {"sources": self.find_sources}})
        elif self.path == "/api/v1/sessions":
            session_id = str(payload.get("session_id") or "")
            if session_id in self.created_sessions:
                self._json(409, {"error": {"code": "ALREADY_EXISTS"}})
            else:
                self.created_sessions.add(session_id)
                self._json(200, {"result": {"session_id": session_id, "uri": f"viking://user/{self.headers.get('X-OpenViking-User')}/sessions/{session_id}"}})
        elif self.path == "/api/v1/content/write":
            self.written_files.append(payload.get("uri"))
            self._json(200, {"result": {"uri": payload.get("uri")}})
        elif "/messages/batch" in self.path:
            messages = payload.get("messages") or []
            self._json(200, {"result": {"added": len(messages)}})
        elif self.path.endswith("/commit"):
            session_id = self.path.split("/")[-2]
            user = self.headers.get("X-OpenViking-User")
            self._json(200, {"result": {
                "status": "accepted",
                "task_id": self.commit_task_id,
                "archive_uri": f"viking://user/{user}/sessions/{session_id}/archives/archive_1",
            }})
        elif self.path.endswith("/retry"):
            self._json(200, {"result": {"task_id": self.retry_task_id}})
        else:
            self._json(404, {"error": "not found"})

    def do_PATCH(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        self._record("PATCH", self.path, body)
        self._json(200, {"result": {"session_id": self.path.split("/")[-2]}})

    def do_GET(self):  # noqa: N802 - http.server API
        self._record("GET", self.path, b"")
        from urllib.parse import parse_qs, urlparse

        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if parsed.path.startswith("/api/v1/tasks/"):
            self._json(200, {"result": {"status": self.task_status}})
        elif parsed.path == "/api/v1/content/read":
            uri = (query.get("uri") or [""])[0]
            if uri.endswith("memory_diff.json"):
                self._json(200, {"status": "ok", "result": self.memory_diff_doc})
            else:
                self._json(200, {"status": "ok", "result": self.bodies.get("read", "")})
        elif parsed.path == "/api/v1/content/overview":
            self._json(200, {"status": "ok", "result": self.bodies.get("overview", "")})
        elif parsed.path == "/api/v1/fs/ls":
            self._json(200, {"status": "ok", "result": self.shelf_entries})
        elif parsed.path == "/api/v1/fs/stat":
            self._json(200, {"result": {"name": "profile.md", "size": 120,
                                        "modTime": self.profile_mod_time, "isDir": False}})
        elif "/archives/" in parsed.path and not parsed.path.endswith("/retry"):
            self._json(200, {"result": {"archive_id": parsed.path.rstrip("/").split("/")[-1],
                                        "status": "failed",
                                        "messages_sha256": self.archive_sha256}})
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
        elif urlparse(self.path).path == "/api/v1/fs" and query.get("uri"):
            self.seen_fs_deletes.append(query["uri"][0])
            self._json(200, {"result": {"uri": query["uri"][0], "estimated_deleted_count": 1}})
        elif urlparse(self.path).path.startswith("/api/v1/sessions/"):
            self.deleted_sessions.append(urlparse(self.path).path.rsplit("/", 1)[-1])
            self._json(200, {"result": {"session_id": urlparse(self.path).path.rsplit("/", 1)[-1]}})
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

    # --- Phase 2 session/memory plane canned payloads ---
    # task_status: terminal state a poll sees (a test may set "running" first).
    task_status = "completed"
    commit_task_id = "task_mem1"
    retry_task_id = "task_mem2"
    archive_sha256 = "a" * 64
    profile_mod_time = "2026-12-10T09:30:00Z"
    # memory_diff.json body: counts + memory types only ever leave the diff.
    memory_diff_doc = json.dumps({
        "summary": {"adds": 1, "updates": 1},
        "operations": {
            "adds": [{"memory_type": "profile", "uri": "viking://user/p/memories/profile.md"}],
            "updates": [{"memory_type": "events", "uri": "viking://user/p/memories/events/e1"}],
        },
    }, ensure_ascii=False)
    # profile.md as the committed facts document (what read returns for it).
    memory_hits = [
        {
            "uri": "viking://user/p/memories/events/e1.md",
            "score": 0.78,
            "memory_type": "events",
            "abstract": "上次聊过孩子不肯睡觉，讲道理没用。",
            "content": "上次聊过孩子不肯睡觉，讲道理没用。",
        },
        {
            "uri": "viking://user/p/memories/events/e2.md",
            "score": 0.21,
            "memory_type": "events",
            "abstract": "低分记忆，应被阈值过滤。",
            "content": "低分记忆。",
        },
    ]
    written_files: list = []
    deleted_sessions: list = []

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
_FAKE_OV_PAYLOAD_ATTRS = (
    "search_sources", "find_sources", "bodies", "shelf_entries",
    "task_status", "commit_task_id", "retry_task_id", "archive_sha256",
    "profile_mod_time", "memory_diff_doc", "memory_hits",
)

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
    _FakeOVUpstreamHandler.seen_fs_deletes = []
    _FakeOVUpstreamHandler.created_sessions = set()
    _FakeOVUpstreamHandler.written_files = []
    _FakeOVUpstreamHandler.deleted_sessions = []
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
        "fs": _FakeOVUpstreamHandler.seen_fs_deletes,
        "written": _FakeOVUpstreamHandler.written_files,
        "deleted_sessions": _FakeOVUpstreamHandler.deleted_sessions,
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
