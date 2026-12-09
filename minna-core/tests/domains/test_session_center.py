"""Session center (Phase 5 / FR-019~FR-023): conversation issuance, durable
memory, server-side archive and retention.

Covers the plan's 5.1-5.6 acceptance points that can be verified without a
real phone call:

- FR-019  conversation ids come from the center; a live conversation is
  REUSED within the 2-hour window (cross-channel switch = channel moves on
  the same row); an ended or idled-out conversation never continues; the
  brain mints ONE-OFF ids for keyless requests and never guesses.
- FR-020  the internal owner endpoint returns the trusted parent identity
  bound to a session id.
- FR-021  the brain's dialogue stage + facts survive a simulated brain
  restart (process state wiped, memory re-read from session_memory); memory
  expires on the 2-hour window.
- FR-022  the internal messages endpoint archives turns server-side
  (parent allocates the turn number, minna repeats it) and the retention
  purge deletes archive turns past 90 days and expired memory.
- FR-023  withdrawing consent purges session_memory together with the rest.

The fake minna-core for the brain-side tests is a local HTTPServer — the
brain talks to it over the same internal interfaces production uses.
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from minna.brain import app as brain_mod
from minna.brain import state_machine as sm
from minna.db.session import get_engine
from minna.domains.session_center import service as center
from minna.domains.sessions_ledger import persistence as pg
from tests.conftest import login_and_consent


def _sql(sql: str, params: dict | None = None):
    with get_engine().begin() as conn:
        return conn.execute(text(sql), params or {})


# ---------------------------------------------------------------------------
# FR-019 · conversation issuance and the 2-hour window
# ---------------------------------------------------------------------------


def test_text_admit_issues_a_center_conversation(client):
    user_id, headers = login_and_consent(client, phone="+8613700002001")
    res = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers)
    assert res.status_code == 200
    body = res.json()
    sid = body["session_id"]
    assert body["status"] == "ready"
    row = pg.fetch_session(sid)
    assert row is not None and row["user_id"] == user_id
    assert row["channel"] == center.CHANNEL_TEXT
    assert row["last_active_at"] is not None
    assert row["end_reason"] is None


def test_live_conversation_is_reused_within_the_window(client):
    _, headers = login_and_consent(client, phone="+8613700002002")
    first = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers).json()
    second = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers).json()
    # FR-019 / D-06: the ongoing conversation continues — same id, channel
    # re-pinned, last_active refreshed.
    assert second["session_id"] == first["session_id"]
    assert second["status"] == "ready"
    # A different mode is a different conversation (mode-scoped reuse).
    voice = client.post("/api/v1/sessions/admit", json={"mode": "audio_only"}, headers=headers).json()
    assert voice["session_id"] != first["session_id"]
    assert pg.fetch_session(voice["session_id"])["channel"] == center.CHANNEL_VOICE


def test_ended_conversation_never_continues(client):
    _, headers = login_and_consent(client, phone="+8613700002003")
    first = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers).json()
    client.post(
        f"/api/v1/sessions/{first['session_id']}/finish",
        json={"billable_seconds": 0, "end_reason": "user_hangup"},
        headers=headers,
    )
    row = pg.fetch_session(first["session_id"])
    assert row["status"] == "ended" and row["end_reason"] == "user_hangup"
    second = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers).json()
    assert second["session_id"] != first["session_id"]


def test_idle_conversation_expires_after_two_hours(client):
    _, headers = login_and_consent(client, phone="+8613700002004")
    first = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers).json()
    _sql(
        "UPDATE chat_sessions SET last_active_at = now() - interval '3 hours' "
        "WHERE id = :sid",
        {"sid": first["session_id"]},
    )
    second = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers).json()
    assert second["session_id"] != first["session_id"]
    row = pg.fetch_session(first["session_id"])
    assert row["status"] == "ended"
    assert row["end_reason"] == "idle_timeout"
    assert row["ended_at"] is not None


def test_avatar_admissions_bypass_the_conversation_reuse(client):
    _, headers = login_and_consent(client, phone="+8613700002005")
    # Give the parent billable seconds so the L3 admit passes the balance gate.
    _sql(
        "INSERT INTO minute_ledger (id, school_id, user_id, delta_seconds, "
        "balance_after_seconds, event_type, ref_id, idempotency_key) "
        "VALUES ('lg-p5-1', 'sz_pilot', (SELECT id FROM users WHERE phone_e164 = '+8613700002005'), "
        "600, 600, 'purchase', 'p5', 'p5:purchase:1')"
    )
    first = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers)
    assert first.status_code == 200
    assert first.json()["status"] == "ready"
    # The M9 machinery owns avatar rows: a second live avatar session is a
    # duplicate, never a conversation reuse.
    second = client.post("/api/v1/sessions/admit", json={"mode": "avatar_video"}, headers=headers)
    assert second.status_code == 409
    assert second.json()["detail"]["code"] == "DUPLICATE_ACTIVE_SESSION"
    row = pg.fetch_session(first.json()["session_id"])
    assert row["channel"] == center.CHANNEL_AVATAR


# ---------------------------------------------------------------------------
# FR-019 · the brain mints one-off ids and never guesses
# ---------------------------------------------------------------------------


class _FakeRequest:
    def __init__(self, headers: dict[str, str]):
        self.headers = headers


def test_keyless_requests_get_one_off_ids_never_shared():
    messages = [{"role": "user", "content": "孩子不爱吃饭怎么办"}]
    request = _FakeRequest({})
    first = brain_mod._resolve_session_id(request, {}, "parent-1", messages)
    second = brain_mod._resolve_session_id(request, {}, "parent-1", messages)
    # FR-019: no derived key any more — every keyless request is one-off, so
    # dialogue state can never bleed between conversations.
    assert first.startswith("oneoff-") and second.startswith("oneoff-")
    assert first != second
    assert brain_mod._is_oneoff_session(first)


def test_header_and_body_session_ids_still_win():
    request = _FakeRequest({"x-minna-session-id": "ses_center"})
    assert brain_mod._resolve_session_id(request, {}, "parent-1", []) == "ses_center"
    request = _FakeRequest({"x-minna-session-id": "../../nope"})
    assert brain_mod._resolve_session_id(request, {"session_id": "ses_body"}, "parent-1", []) == "ses_body"


# ---------------------------------------------------------------------------
# internal endpoints · archive / memory / owner (FR-020~FR-022)
# ---------------------------------------------------------------------------


@pytest.fixture()
def internal_token(monkeypatch):
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "center-token")
    return "center-token"


def _internal_headers(token: str) -> dict[str, str]:
    return {"X-Internal-Token": token}


def test_internal_surface_disabled_without_token(client, monkeypatch):
    monkeypatch.delenv("MINNA_CORE_INTERNAL_TOKEN", raising=False)
    res = client.get("/api/v1/internal/sessions/whatever/memory")
    assert res.status_code == 503
    assert res.json()["detail"]["code"] == "INTERNAL_AUTH_DISABLED"


def test_internal_surface_rejects_wrong_token(client, internal_token):
    res = client.get(
        "/api/v1/internal/sessions/whatever/memory",
        headers={"X-Internal-Token": "nope"},
    )
    assert res.status_code == 401


def test_archive_turns_are_written_server_side(client, internal_token):
    _, headers = login_and_consent(client, phone="+8613700002006")
    sid = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers).json()["session_id"]
    h = _internal_headers(internal_token)
    parent1 = client.post(
        f"/api/v1/internal/sessions/{sid}/messages",
        json={"role": "parent", "content": "孩子不爱吃饭", "total_ms": 1200, "language": "zh-CN"},
        headers=h,
    )
    assert parent1.status_code == 200
    assert parent1.json()["turn_no"] == 1
    minna1 = client.post(
        f"/api/v1/internal/sessions/{sid}/messages",
        json={"role": "minna", "content": "我理解，喂饭确实磨人", "turn_no": 1,
              "model_version": "qwen-plus", "language": "zh-CN",
              "citations": {"citations": []}},
        headers=h,
    )
    assert minna1.status_code == 200
    parent2 = client.post(
        f"/api/v1/internal/sessions/{sid}/messages",
        json={"role": "parent", "content": "试过讲道理没用"},
        headers=h,
    )
    assert parent2.json()["turn_no"] == 2
    rows = _sql(
        "SELECT role, content, turn_no, total_ms, model_version, language FROM chat_messages "
        "WHERE session_id = :sid ORDER BY created_at, id",
        {"sid": sid},
    ).mappings().all()
    assert [(r["role"], r["turn_no"]) for r in rows] == [("parent", 1), ("minna", 1), ("parent", 2)]
    assert rows[0]["total_ms"] == 1200
    assert rows[1]["model_version"] == "qwen-plus"
    # An archived turn keeps the conversation alive.
    assert pg.fetch_session(sid)["last_active_at"] is not None


def test_archive_rejects_unknown_session(client, internal_token):
    res = client.post(
        "/api/v1/internal/sessions/ses_missing/messages",
        json={"role": "parent", "content": "hello"},
        headers=_internal_headers(internal_token),
    )
    assert res.status_code == 404
    assert res.json()["detail"]["code"] == "SESSION_NOT_FOUND"


def test_memory_roundtrip_and_expiry(client, internal_token):
    _, headers = login_and_consent(client, phone="+8613700002007")
    sid = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers).json()["session_id"]
    h = _internal_headers(internal_token)
    put = client.put(
        f"/api/v1/internal/sessions/{sid}/memory",
        json={"stage": "stage_2_discovery",
              "facts": {"core_topic": "孩子厌食", "key_facts": ["孩子年龄:三岁"],
                        "has_real_concern": True, "slots": {"child_age": "三岁"}},
              "summary": "聊到孩子挑食"},
        headers=h,
    )
    assert put.status_code == 200
    got = client.get(f"/api/v1/internal/sessions/{sid}/memory", headers=h).json()
    assert got["found"] is True
    assert got["stage"] == "stage_2_discovery"
    assert got["facts"]["core_topic"] == "孩子厌食"
    assert got["summary"] == "聊到孩子挑食"
    # Expired memory reads as absent.
    _sql("UPDATE session_memory SET expires_at = now() - interval '1 minute' WHERE session_id = :sid", {"sid": sid})
    assert client.get(f"/api/v1/internal/sessions/{sid}/memory", headers=h).json()["found"] is False


def test_memory_write_on_unknown_session_404s(client, internal_token):
    res = client.put(
        "/api/v1/internal/sessions/ses_missing/memory",
        json={"stage": "stage_1_empathy", "facts": {}},
        headers=_internal_headers(internal_token),
    )
    assert res.status_code == 404


def test_owner_endpoint_returns_trusted_identity(client, internal_token):
    user_id, headers = login_and_consent(client, phone="+8613700002008")
    sid = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers).json()["session_id"]
    res = client.get(
        f"/api/v1/internal/sessions/{sid}/owner",
        headers=_internal_headers(internal_token),
    )
    assert res.status_code == 200
    body = res.json()
    assert body["user_id"] == user_id
    assert body["channel"] == center.CHANNEL_TEXT
    missing = client.get(
        "/api/v1/internal/sessions/ses_missing/owner",
        headers=_internal_headers(internal_token),
    )
    assert missing.status_code == 404


# ---------------------------------------------------------------------------
# FR-021 · dialogue memory survives a brain restart
# ---------------------------------------------------------------------------


class _FakeCoreHandler(BaseHTTPRequestHandler):
    """Minimal minna-core internal surface: memory GET/PUT + archive POST.

    GET /api/v1/internal/sessions/{id}/memory replays the latest PUT; POST
    .../messages allocates parent turn numbers like the real endpoint; the
    M8 return-greeting probe answers "no saved plan". Everything is recorded
    for assertions.
    """

    memory_puts: dict[str, dict] = {}
    archive_posts: list[tuple[str, dict]] = []
    lock = threading.Lock()

    def do_GET(self):  # noqa: N802 - http.server API
        if self.path.endswith("/memory"):
            sid = self.path.rsplit("/", 2)[-2]
            with _FakeCoreHandler.lock:
                payload = _FakeCoreHandler.memory_puts.get(sid)
            body = json.dumps(
                {"session_id": sid, "found": payload is not None,
                 **(payload or {"stage": None, "facts": {}, "summary": ""})},
                ensure_ascii=False,
            ).encode()
            self._json(200, body)
            return
        if "return-greeting" in self.path:
            self._json(200, json.dumps({"has_saved_plan": False}).encode())
            return
        self._json(404, b'{"error": "not found"}')

    def do_PUT(self):  # noqa: N802 - http.server API
        if self.path.endswith("/memory"):
            sid = self.path.rsplit("/", 2)[-2]
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            with _FakeCoreHandler.lock:
                _FakeCoreHandler.memory_puts[sid] = payload
            self._json(200, json.dumps({"session_id": sid, "persisted": True}).encode())
            return
        self._json(404, b'{"error": "not found"}')

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        if self.path.endswith("/messages"):
            sid = self.path.rsplit("/", 2)[-2]
            with _FakeCoreHandler.lock:
                turn_no = 1 + sum(
                    1 for s, p in _FakeCoreHandler.archive_posts if s == sid and p.get("role") == "parent"
                )
                _FakeCoreHandler.archive_posts.append((sid, payload))
            self._json(200, json.dumps({"message_id": "msg_fake", "session_id": sid,
                                        "turn_no": turn_no, "persisted": True}).encode())
            return
        self._json(404, b'{"error": "not found"}')

    def _json(self, code: int, body: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence the test console
        pass


@pytest.fixture()
def fake_core(monkeypatch):
    _FakeCoreHandler.memory_puts = {}
    _FakeCoreHandler.archive_posts = []
    monkeypatch.setenv("MINNA_CORE_INTERNAL_TOKEN", "center-token")
    server = HTTPServer(("127.0.0.1", 0), _FakeCoreHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(brain_mod, "CORE_BASE", f"http://127.0.0.1:{server.server_address[1]}")
    yield _FakeCoreHandler
    server.shutdown()
    thread.join(timeout=5)


def _post_brain(monkeypatch, tmp_path, messages, session_id):
    """One brain turn with the fire-and-forget persistence given time to land.

    The persistence tasks run on the TestClient's portal loop, which lives
    for the lifetime of the context manager — so the caller posts INSIDE the
    with-block and polls the fake centre afterwards (in production the
    server loop is long-lived; only tests must keep it alive).
    """
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "test-token")
    monkeypatch.setenv("DASHSCOPE_BASE_URL", "http://127.0.0.1:1")  # unreachable -> degraded line
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    headers = {"Authorization": "Bearer test-token", "X-Minna-Session-ID": session_id,
               "X-Parent-User-Id": "parent-x", "X-Minna-Channel": "text"}
    payload = {"messages": messages, "stream": False}


    class _Turn:
        status_code = 0

        def __enter__(self):
            self._client = TestClient(brain_mod.app)
            self._ctx = self._client.__enter__()
            return self

        def post(self):
            res = self._ctx.post("/v1/chat/completions", headers=headers, json=payload)
            self.status_code = res.status_code
            return res

        def __exit__(self, *exc):
            return self._client.__exit__(*exc)


    return _Turn()


def _wait_for(predicate, timeout: float = 5.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_brain_persists_memory_and_archive_after_a_turn(monkeypatch, tmp_path, fake_core):
    session = "ses_center_persist"
    sm.reset_all()
    try:
        with _post_brain(monkeypatch, tmp_path,
                         [{"role": "user", "content": "孩子不爱吃饭，我很着急"}], session) as turn:
            res = turn.post()
            assert res.status_code == 200
            assert _wait_for(lambda: fake_core.memory_puts.get(session) is not None)
            assert _wait_for(lambda: len(fake_core.archive_posts) >= 2)
        memory = fake_core.memory_puts[session]
        # The snapshot runs after the machine advanced: the persisted stage
        # is the one the NEXT turn will be answered under (FR-021).
        assert memory["stage"] == "stage_2_discovery"
        assert memory["facts"]["has_real_concern"] is True
        roles = [p.get("role") for _, p in fake_core.archive_posts[:2]]
        assert roles == ["parent", "minna"]
        assert fake_core.archive_posts[0][1]["content"] == "孩子不爱吃饭，我很着急"
    finally:
        sm.reset_all()


def test_brain_restores_stage_and_facts_after_restart(monkeypatch, tmp_path, fake_core):
    session = "ses_center_restore"
    sm.reset_all()
    try:
        # Turn 1: a real concern -> the machine lands in empathy and stores
        # the durable memory via the fake centre.
        with _post_brain(monkeypatch, tmp_path,
                         [{"role": "user", "content": "孩子不爱吃饭，我很着急"}], session) as turn:
            res1 = turn.post()
            assert res1.status_code == 200
            assert _wait_for(lambda: fake_core.memory_puts.get(session) is not None)
        # "Restart": wipe every in-process state; the durable copy is all
        # that is left.
        sm.reset_all()
        monkeypatch.setenv("DASHSCOPE_BASE_URL", "http://127.0.0.1:1")
        monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
        headers = {"Authorization": "Bearer test-token", "X-Minna-Session-ID": session,
                   "X-Minna-Channel": "text"}
        res2 = TestClient(brain_mod.app).post(
            "/v1/chat/completions", headers=headers,
            json={"messages": [{"role": "user", "content": "后来他肯吃一点了"}], "stream": False})
        assert res2.status_code == 200
        # The restored state kept the concern and the persisted stage (the
        # next-turn stage from turn 1): the machine continues, it does not
        # restart the consultation.
        state = sm.get_or_create(session)
        assert state.memory.has_real_concern is True
        assert state.stage == sm.STAGE_2
        assert state.memory.core_topic or state.memory.key_facts
    finally:
        sm.reset_all()


def test_one_off_sessions_never_persist(monkeypatch, tmp_path, fake_core):
    sm.reset_all()
    try:
        with _post_brain(monkeypatch, tmp_path,
                         [{"role": "user", "content": "你好呀"}],
                         brain_mod._ONEOFF_SESSION_PREFIX + "abc") as turn:
            res = turn.post()
            assert res.status_code == 200
            time.sleep(0.2)
        assert fake_core.memory_puts == {}
        assert fake_core.archive_posts == []
    finally:
        sm.reset_all()


def test_snapshot_and_restore_roundtrip():
    session = "ses_snap"
    state = sm.get_or_create(session)
    sm.record_user_turn(state, "孩子三岁了，不爱吃饭")
    state.stage = sm.STAGE_2
    payload = sm.snapshot_memory(state)
    assert payload["stage"] == sm.STAGE_2
    assert payload["facts"]["slots"].get("child_age") == "三岁"
    # A fresh state (post-restart) rebuilds stage + facts from the payload.
    sm.reset_all()
    fresh = sm.get_or_create(session)
    assert sm.restore_memory(fresh, payload) is True
    assert fresh.stage == sm.STAGE_2
    assert fresh.child_age == "三岁"
    assert fresh.memory.has_real_concern is True
    # Unknown stage values and junk payloads are refused, not applied.
    junk = sm.get_or_create("ses_snap_junk")
    assert sm.restore_memory(junk, {"stage": "stage_99"}) is False
    assert sm.restore_memory(junk, "not-a-dict") is False


# ---------------------------------------------------------------------------
# FR-022/FR-023 · retention purge + withdrawal purge
# ---------------------------------------------------------------------------


def test_retention_purge_deletes_expired_memory_and_old_archive(client, internal_token):
    _, headers = login_and_consent(client, phone="+8613700002009")
    sid = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers).json()["session_id"]
    h = _internal_headers(internal_token)
    client.post(f"/api/v1/internal/sessions/{sid}/messages",
                json={"role": "parent", "content": "新的记录"}, headers=h)
    # An archive turn past the 90-day retention + an expired memory row.
    _sql("INSERT INTO chat_messages (id, school_id, session_id, user_id, role, content, created_at) "
         "SELECT 'msg_old_p5', school_id, id, user_id, 'parent', '九十天前的话', "
         "now() - interval '91 days' FROM chat_sessions WHERE id = :sid", {"sid": sid})
    _sql("INSERT INTO session_memory (session_id, school_id, stage, facts, expires_at) "
         "SELECT id, school_id, 'stage_1_empathy', '{}'::jsonb, now() - interval '1 hour' "
         "FROM chat_sessions WHERE id = :sid", {"sid": sid})
    counts = center.purge_expired_records()
    assert counts["expired_session_memory"] >= 1
    assert counts["archived_messages_over_retention"] >= 1
    remaining = _sql("SELECT COUNT(*) AS n FROM chat_messages WHERE session_id = :sid",
                     {"sid": sid}).scalar()
    assert remaining == 1  # the fresh turn survives
    assert center.get_memory(sid) is None


def test_withdrawal_purge_includes_session_memory(client):
    from minna.worker import data_purge

    user_id, headers = login_and_consent(client, phone="+8613700002010")
    sid = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=headers).json()["session_id"]
    center.put_memory(session_id=sid, stage="stage_2_discovery",
                      facts={"core_topic": "孩子睡觉难"}, summary="聊到睡眠")
    center.append_archive_message(session_id=sid, role="parent", content="孩子睡觉太难哄")
    # FR-023: the purge list itself now carries the memory table.
    assert data_purge.PURGE_TABLES[0] == "session_memory"
    res = client.post("/api/v1/consent/withdraw", json={}, headers=headers)
    assert res.status_code == 200
    summary = data_purge.process_pending_once()
    processed = [p for p in summary["processed"] if p.get("purged_rows", {}).get("session_memory")]
    assert processed, f"session_memory rows must be purged on withdrawal: {summary}"
    assert center.get_memory(sid) is None
    assert pg.fetch_session(sid) is None


def test_purge_summary_reports_retention_counts(client):
    from minna.worker import data_purge

    summary = data_purge.process_pending_once()
    assert "retention_purge" in summary
    assert set(summary["retention_purge"]) == {
        "expired_session_memory", "archived_messages_over_retention",
    }
