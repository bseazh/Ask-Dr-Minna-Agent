"""Phase 5 session-center contract pins (FR-019~FR-024).

This file froze the PRE-refactor behaviour first (commit 78924e9) and was
then deliberately updated to the POST-refactor contracts, one marked diff
per change. It stays as the cheap unit-level pin of each changed contract;
``test_session_center.py`` covers the same contracts end to end.

Deliberate diffs against the frozen baseline:

- brain session-key resolution no longer derives a key (``derived-<sha1>``):
  FR-019 replaced it with one-off ids (``oneoff-<uuid>``);
- the state machine asks for ONE empathy turn now (FR-024, was 3) and keeps
  a 2-hour idle TTL (FR-021, was 30 minutes);
- consecutive admits REUSE the parent's live conversation inside the 2-hour
  window (FR-019; every admit used to mint a brand-new row);
- the withdrawal purge list now leads with ``session_memory`` (FR-023) and
  the retention sweep exists (FR-022);
- the models carry the session-center columns and the ``session_memory``
  table (FR-019/FR-021/FR-022);
- the text proxy parent-identity relay is UNCHANGED (FR-020 never touched
  it) — kept here as the standing pin.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from fastapi.testclient import TestClient

from minna.brain import state_machine as sm
from minna.brain.app import _resolve_session_id
from minna.worker import data_purge


# ---------------------------------------------------------------------------
# brain session-key resolution (FR-019 contract)
# ---------------------------------------------------------------------------


class _FakeRequest:
    def __init__(self, headers: dict[str, str]):
        self.headers = headers


def test_session_key_header_wins_over_body():
    request = _FakeRequest({'x-minna-session-id': 'header-key'})
    key = _resolve_session_id(request, {'session_id': 'body-key'}, 'parent-1', [])
    assert key == 'header-key'


def test_session_key_body_fallback_when_header_invalid():
    request = _FakeRequest({'x-minna-session-id': '../../etc/passwd'})
    key = _resolve_session_id(request, {'session_id': 'body-key-1'}, 'parent-1', [])
    assert key == 'body-key-1'


def test_session_key_keyless_requests_get_one_off_ids():
    # Phase 5 (FR-019): the derived key is GONE. A request without a usable
    # session id gets a one-off number so dialogue state can never bleed
    # between conversations.
    messages = [{'role': 'user', 'content': '孩子不爱吃饭怎么办'}]
    request = _FakeRequest({})
    first = _resolve_session_id(request, {}, 'parent-1', messages)
    second = _resolve_session_id(request, {}, 'parent-1', messages)
    assert first.startswith('oneoff-')
    assert second.startswith('oneoff-')
    assert first != second


# ---------------------------------------------------------------------------
# state machine pacing + TTL (FR-021 / FR-024)
# ---------------------------------------------------------------------------


def test_empathy_budget_is_one_turn_then_probing():
    # Phase 5 (FR-024): the customer-confirmed pacing — 共情一句后即可提问
    # (was: 3 strict empathy turns before any probing).
    assert sm.EMPATHY_TURNS_REQUIRED == 1
    state = sm.get_or_create('baseline-empathy-budget')
    state.stage = sm.STAGE_1
    sm.record_user_turn(state, '孩子最近不爱吃饭，很让人操心')
    sm.advance(state)
    assert state.stage == sm.STAGE_2  # probing starts on turn 2


def test_session_ttl_is_two_hours():
    # Phase 5 (FR-021 / D-06): a parent coming back within 2 hours continues
    # the conversation (was: 30 minutes).
    assert sm.SESSION_TTL_SECONDS == 2 * 60 * 60


# ---------------------------------------------------------------------------
# text proxy carries parent identity (text channel already does — FR-020)
# ---------------------------------------------------------------------------


class _RecordingBrainHandler(BaseHTTPRequestHandler):
    seen_headers: list[dict] = []
    lock = threading.Lock()

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get('Content-Length') or 0)
        self.rfile.read(length)
        with _RecordingBrainHandler.lock:
            _RecordingBrainHandler.seen_headers.append(dict(self.headers))
        event = {'choices': [{'index': 0, 'delta': {'content': '好的'}, 'finish_reason': None}]}
        body = ('data: ' + json.dumps(event, ensure_ascii=False) + '\n\n'
                + 'data: [DONE]\n\n').encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence the test console
        pass


def _login_parent(client: TestClient) -> dict:
    res = client.post('/api/v1/auth/sms/verify',
                      json={'phone_e164': '+8613800138000', 'otp_code': '123456',
                            'school_id': 'sz_pilot', 'role': 'parent'})
    assert res.status_code == 200
    headers = {'Authorization': f"Bearer {res.json()['access_token']}"}
    consent = client.post('/api/v1/consent/accept', json={}, headers=headers)
    assert consent.status_code == 200
    return headers


def test_text_proxy_forwards_parent_identity(monkeypatch):
    import minna.api.app as api_app
    from minna.api.app import create_app

    server = HTTPServer(('127.0.0.1', 0), _RecordingBrainHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setattr(api_app, 'BRAIN_BASE',
                            f'http://127.0.0.1:{server.server_address[1]}')
        monkeypatch.setenv('BRAIN_INTERNAL_TOKEN', 'test-token')
        client = TestClient(create_app())
        headers = _login_parent(client)
        res = client.post('/api/v1/chat/text',
                          json={'message': '孩子不爱吃饭', 'session_id': 'baseline-key'},
                          headers=headers)
        assert res.status_code == 200
        seen = _RecordingBrainHandler.seen_headers[-1]
        assert seen.get('X-Parent-User-Id')
        assert seen.get('X-Minna-Channel') == 'text'
        assert seen.get('X-Minna-Session-ID') == 'baseline-key'
        # G-16 (WP6.2b): the school id rides along so a guardrail alert the
        # brain files for this turn lands on the right school.
        assert seen.get('X-School-Id')
    finally:
        server.shutdown()
        thread.join(timeout=5)


# ---------------------------------------------------------------------------
# admission mints center conversations (FR-019 conversation reuse)
# ---------------------------------------------------------------------------


def test_consecutive_admits_continue_the_live_conversation():
    # Phase 5 (FR-019 / D-06): within the 2-hour window the parent's live
    # conversation is CONTINUED — same id across admits (was: always fresh).
    from minna.api.app import create_app

    client = TestClient(create_app())
    headers = _login_parent(client)
    first = client.post('/api/v1/sessions/admit', json={'mode': 'text'}, headers=headers)
    second = client.post('/api/v1/sessions/admit', json={'mode': 'text'}, headers=headers)
    assert first.status_code == 200 and second.status_code == 200
    id_a = first.json()['session_id']
    id_b = second.json()['session_id']
    assert id_a and id_b and id_a == id_b
    # An ended conversation never continues (fresh id after hangup).
    client.post(f'/api/v1/sessions/{id_b}/finish',
                json={'billable_seconds': 0, 'end_reason': 'user_hangup'}, headers=headers)
    third = client.post('/api/v1/sessions/admit', json={'mode': 'text'}, headers=headers)
    assert third.json()['session_id'] != id_b


# ---------------------------------------------------------------------------
# withdrawal purge + retention sweep (FR-022 / FR-023)
# ---------------------------------------------------------------------------


def test_purge_list_leads_with_session_memory():
    # Phase 5 (FR-023): the durable dialogue memory is purged with the rest
    # of the conversation, first (FK order: it references chat_sessions).
    # Phase 2: the OpenViking commit-state tables join the purge; the
    # deferred kind='purge' upstream-deletion queue is deliberately absent.
    # F11 (D-F11-1): the parent's switch-off periods go with the parent.
    assert data_purge.PURGE_TABLES == (
        'session_memory', 'memory_commit_jobs', 'parent_memory_settings', 'chat_messages',
        'chat_sessions', 'action_plans', 'session_reports', 'payment_proofs',
        'parent_memory_off_periods',
    )


def test_purge_removes_the_parent_memory_off_periods(client):
    # F11 (D-F11-1): the switch-off periods are the parent's own record; they
    # go with the parent on withdrawal (FK -> users), and the count is
    # reported like every other bucket.
    from db_helpers import db_rows
    from tests.conftest import login_and_consent

    uid, headers = login_and_consent(client, phone="+8613800177713")
    for enabled in (False, True, False):  # one period per "off" => two rows
        res = client.put("/api/v1/memory/setting", json={"memory_enabled": enabled}, headers=headers)
        assert res.status_code == 200
    assert len(db_rows("parent_memory_off_periods", where="user_id = :uid", params={"uid": uid})) == 2

    assert client.post("/api/v1/consent/withdraw", json={}, headers=headers).status_code == 200
    summary = data_purge.process_pending_once()

    mine = [row for row in summary["processed"] if row["purged_rows"].get("parent_memory_off_periods")]
    assert mine, f"the switch-off periods must be purged on withdrawal: {summary}"
    assert mine[0]["purged_rows"]["parent_memory_off_periods"] == 2
    assert db_rows("parent_memory_off_periods", where="user_id = :uid", params={"uid": uid}) == []


def test_retention_purge_sweep_exists():
    # Phase 5 (FR-022 / D-11): archive turns past 90 days and expired
    # dialogue memory are swept by the worker every tick (the behavioural
    # proof lives in test_session_center.py; this pins the wiring).
    from minna.domains.session_center.service import ARCHIVE_RETENTION_DAYS, purge_expired_records

    assert callable(purge_expired_records)
    assert ARCHIVE_RETENTION_DAYS == 90
    assert data_purge.session_center.purge_expired_records is purge_expired_records


# ---------------------------------------------------------------------------
# data model (FR-019/FR-021/FR-022)
# ---------------------------------------------------------------------------


def test_chat_models_carry_the_session_center_columns():
    from minna.db.models import Base, ChatMessage, ChatSession, SessionMemory

    assert {'channel', 'last_active_at', 'end_reason'} <= set(ChatSession.__table__.columns.keys())
    assert {'turn_no', 'asr_ms', 'first_token_ms', 'tts_first_chunk_ms',
            'total_ms', 'citations', 'model_version', 'language'} <= set(ChatMessage.__table__.columns.keys())
    assert 'session_memory' in Base.metadata.tables
    assert {'session_id', 'school_id', 'stage', 'facts', 'summary',
            'updated_at', 'expires_at'} <= set(SessionMemory.__table__.columns.keys())
