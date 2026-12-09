"""Phase 5 baseline (FR-019~FR-024): pre-refactor behaviour of every touchpoint
the session-center refactor will change.

Frozen BEFORE the Phase 5 refactor lands, so each contract change is a
deliberate diff against this file:

- brain session-key resolution still falls back to the derived key
  (``derived-<sha1>``) — FR-019 replaces it with one-off ids;
- the state machine still demands 3 empathy turns (FR-024 lowers to 1) and
  keeps a 30-minute idle TTL (FR-021 raises it to 2 hours);
- consecutive admits always mint brand-new ``chat_sessions`` rows with no
  conversation reuse — FR-019 adds the session-center conversation key;
- the withdrawal purge list still misses ``session_memory`` (FR-023 adds it);
- only the text channel carries parent identity to the brain (FR-020 makes
  the voice agent forward it too);
- the ``chat_sessions`` / ``chat_messages`` models still lack every
  session-center column and the ``session_memory`` table does not exist
  (FR-019/FR-021/FR-022 add them).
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
# brain session-key resolution (Spec 19 contract, pre-FR-019)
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


def test_session_key_derived_fallback_is_stable_and_scoped():
    messages = [{'role': 'user', 'content': '孩子不爱吃饭怎么办'}]
    request = _FakeRequest({})
    first = _resolve_session_id(request, {}, 'parent-1', messages)
    second = _resolve_session_id(request, {}, 'parent-1', messages)
    assert first == second
    assert first.startswith('derived-')
    # A different first message or a different parent gets a different key.
    other_topic = _resolve_session_id(request, {}, 'parent-1',
                                      [{'role': 'user', 'content': '我最近失眠'}])
    other_parent = _resolve_session_id(request, {}, 'parent-2', messages)
    assert other_topic != first
    assert other_parent != first


def test_session_key_empty_history_still_derives():
    request = _FakeRequest({})
    key = _resolve_session_id(request, {}, 'parent-1', [])
    assert key.startswith('derived-')


# ---------------------------------------------------------------------------
# state machine pacing + TTL (pre-FR-021 / FR-024)
# ---------------------------------------------------------------------------


def test_empathy_budget_is_three_turns():
    assert sm.EMPATHY_TURNS_REQUIRED == 3
    state = sm.get_or_create('baseline-empathy-budget')
    state.stage = sm.STAGE_1
    sm.record_user_turn(state, '孩子最近不爱吃饭，很让人操心')
    sm.advance(state)
    assert state.stage == sm.STAGE_1  # probing must NOT start on turn 2
    sm.advance(state)
    assert state.stage == sm.STAGE_1  # nor on turn 3
    sm.advance(state)
    assert state.stage == sm.STAGE_2  # probing starts on turn 4


def test_session_ttl_is_thirty_minutes():
    assert sm.SESSION_TTL_SECONDS == 30 * 60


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
    finally:
        server.shutdown()
        thread.join(timeout=5)


# ---------------------------------------------------------------------------
# admission mints fresh ids only (pre-FR-019 conversation reuse)
# ---------------------------------------------------------------------------


def test_consecutive_admits_mint_fresh_session_ids():
    from minna.api.app import create_app

    client = TestClient(create_app())
    headers = _login_parent(client)
    first = client.post('/api/v1/sessions/admit', json={'mode': 'text'}, headers=headers)
    second = client.post('/api/v1/sessions/admit', json={'mode': 'text'}, headers=headers)
    assert first.status_code == 200 and second.status_code == 200
    id_a = first.json()['session_id']
    id_b = second.json()['session_id']
    assert id_a and id_b and id_a != id_b


# ---------------------------------------------------------------------------
# withdrawal purge list (pre-FR-023)
# ---------------------------------------------------------------------------


def test_purge_list_covers_exactly_five_tables_without_session_memory():
    assert data_purge.PURGE_TABLES == (
        'chat_messages', 'chat_sessions', 'action_plans', 'session_reports', 'payment_proofs',
    )
    assert 'session_memory' not in data_purge.PURGE_TABLES


def test_no_ninety_day_retention_purge_yet():
    assert not hasattr(data_purge, 'purge_expired_records')


# ---------------------------------------------------------------------------
# data model starting point (pre-FR-019/021/022)
# ---------------------------------------------------------------------------


def test_chat_models_lack_every_session_center_column_yet():
    from minna.db.models import Base, ChatMessage, ChatSession

    assert not {'channel', 'last_active_at', 'end_reason'} & set(ChatSession.__table__.columns)
    assert not ({
        'turn_no', 'asr_ms', 'first_token_ms', 'tts_first_chunk_ms',
        'total_ms', 'citations', 'model_version', 'language',
    } & set(ChatMessage.__table__.columns))
    assert 'session_memory' not in Base.metadata.tables
