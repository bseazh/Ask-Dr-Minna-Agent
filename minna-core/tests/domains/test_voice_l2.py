"""Wave 7 Spec 12 轨 2 · L2 纯音频语音对话接口测试。

外部服务全部 mock (DashScope ASR / brain :18100 / MiniMax TTS), 不依赖真实凭据;
红线断言: 必经 brain / 日志零原文 / L2 minute_ledger 扣减恒 0 / 凭据缺失本地兜底。
"""
from __future__ import annotations

import base64
import logging

import pytest

from minna.domains.voice import service
from tests.conftest import login_and_consent

# 测试样文 (只在 mock 返回值/断言里出现; 红线测试断言它们绝不进入日志)。
ASR_SAMPLE = "孩子写作业磨蹭，我该怎么说他才肯听？"
BRAIN_SAMPLE = "我理解你的担心。可以试试把作业拆成三个小步骤，今晚先试第一步好吗？"
TTS_SAMPLE_BYTES = b"ID3MOCK-MINIMAX-MP3-BYTES"


@pytest.fixture()
def voice_env(monkeypatch):
    """清空全部语音链路凭据, 用例按需注入 — 保证「缺凭据兜底」路径可控。"""
    for key in ("DASHSCOPE_API_KEY", "MINIMAX_API_KEY", "MINIMAX_GROUP_ID", "BRAIN_INTERNAL_TOKEN"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture()
def parent(client):
    _, headers = login_and_consent(client)
    return headers


def _mock_brain(monkeypatch, replies: list[str] | None = None):
    calls: list[dict] = []
    queue = list(replies) if replies else None

    async def fake_ask_brain(user_text, parent_user_id, session_id, language=""):
        calls.append({"text": user_text, "parent": parent_user_id, "session": session_id})
        return queue.pop(0) if queue else BRAIN_SAMPLE

    monkeypatch.setattr(service, "ask_brain", fake_ask_brain)
    return calls


def _mock_asr(monkeypatch, transcript: str = ASR_SAMPLE):
    calls: list[dict] = []

    async def fake_asr(audio_bytes, filename, content_type):
        calls.append({"bytes": len(audio_bytes), "name": filename})
        return transcript

    monkeypatch.setattr(service, "asr_transcribe", fake_asr)
    return calls


def _post_turn(client, headers, *, text=None, audio_bytes=None, filename="t.wav", session_id=None):
    data = {}
    if text is not None:
        data["text"] = text
    if session_id is not None:
        data["session_id"] = session_id
    files = {}
    if audio_bytes is not None:
        files["audio"] = (filename, audio_bytes, "audio/wav")
    return client.post(
        "/api/v1/voice/session/turn", data=data, files=files, headers=headers
    )


# ---------------------------------------------------------------------------
# 1) 全链路 happy path: ASR mock → brain mock → TTS mock, 200 且字段齐全
# ---------------------------------------------------------------------------
def test_voice_turn_full_pipeline_mocked(client, parent, voice_env, monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-dashscope-key")
    monkeypatch.setenv("MINIMAX_API_KEY", "test-minimax-key")
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "test-internal-token")
    asr_calls = _mock_asr(monkeypatch)
    brain_calls = _mock_brain(monkeypatch)

    async def fake_tts(reply_text, language=None):
        return TTS_SAMPLE_BYTES

    monkeypatch.setattr(service, "synthesize_reply", fake_tts)

    res = _post_turn(client, parent, audio_bytes=b"RIFFfake-wav-bytes")
    assert res.status_code == 200
    body = res.json()
    assert body["session_id"].startswith("ses") and body["session_created"] is True
    assert body["reply_text"] == BRAIN_SAMPLE
    assert body["asr_backend"] == "dashscope"
    assert body["tts_backend"] == "minimax_clone"
    assert body["degraded"] is False
    audio = body["reply_audio"]
    assert audio["available"] is True and audio["mime"] == "audio/mpeg"
    assert base64.b64decode(audio["data_base64"]) == TTS_SAMPLE_BYTES
    assert audio["fallback"] is None
    assert body["remaining_seconds"] >= 0
    # 必经 brain: 回复文本只能来自 brain client (mock 恰好被调用一次, 参数即 ASR 文本)
    assert len(brain_calls) == 1
    assert brain_calls[0]["text"] == ASR_SAMPLE
    assert len(asr_calls) == 1 and asr_calls[0]["bytes"] == len(b"RIFFfake-wav-bytes")


def test_voice_turn_client_text_skips_asr(client, parent, voice_env, monkeypatch):
    brain_calls = _mock_brain(monkeypatch)

    async def fail_asr(*a, **k):  # 不该被调用
        raise AssertionError("asr_transcribe must not run when text is provided")

    monkeypatch.setattr(service, "asr_transcribe", fail_asr)

    async def no_tts(reply_text, language=None):  # 未配 MiniMax key 的真实实现路径 → None
        return None

    monkeypatch.setattr(service, "synthesize_reply", no_tts)
    res = _post_turn(client, parent, text="  " + ASR_SAMPLE + "  ")
    assert res.status_code == 200
    body = res.json()
    assert body["reply_text"] == BRAIN_SAMPLE
    assert body["asr_backend"] == "client_text"
    assert body["reply_audio"]["available"] is False
    assert body["reply_audio"]["fallback"] == "client_tts"
    assert body["tts_backend"] == "client_tts_fallback"
    assert brain_calls[0]["text"] == ASR_SAMPLE.strip()


def test_voice_turn_reuses_existing_session(client, parent, voice_env, monkeypatch):
    _mock_brain(monkeypatch)

    async def no_tts(reply_text, language=None):
        return None

    monkeypatch.setattr(service, "synthesize_reply", no_tts)
    admit = client.post(
        "/api/v1/sessions/admit", json={"mode": "audio_only"}, headers=parent
    )
    assert admit.status_code == 200
    sid = admit.json()["session_id"]
    res = _post_turn(client, parent, text=ASR_SAMPLE, session_id=sid)
    assert res.status_code == 200
    body = res.json()
    assert body["session_id"] == sid and body["session_created"] is False
    # L2 会话消息已落库: parent + doctor 各一条 (供同意撤回 cascade 清洗)
    from minna.shared.store import default_store

    roles = [(m["role"], m["session_id"]) for m in default_store.chat_messages if m["session_id"] == sid]
    assert roles == [("parent", sid), ("doctor", sid)]


# ---------------------------------------------------------------------------
# 2) 凭据缺失兜底
# ---------------------------------------------------------------------------
def test_asr_without_credentials_and_text_returns_503(client, parent, voice_env):
    res = _post_turn(client, parent, audio_bytes=b"RIFFfake-wav-bytes")
    assert res.status_code == 503
    assert res.json()["detail"]["code"] == "ASR_NOT_CONFIGURED"


def test_tts_missing_credentials_marks_client_fallback(client, parent, voice_env, monkeypatch):
    # 不 mock TTS: 真实 synthesize_reply 在缺 MINIMAX_API_KEY 时内部跳过返回 None
    _mock_brain(monkeypatch)
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "tok")
    res = _post_turn(client, parent, text=ASR_SAMPLE)
    assert res.status_code == 200
    body = res.json()
    assert body["reply_audio"]["available"] is False
    assert body["reply_audio"]["fallback"] == "client_tts"


def test_brain_not_configured_returns_503(client, parent, voice_env):
    # 不 mock brain; BRAIN_INTERNAL_TOKEN 缺失 → 结构性 503 (与 L1 契约一致)
    res = _post_turn(client, parent, text=ASR_SAMPLE)
    assert res.status_code == 503
    assert res.json()["detail"]["code"] == "BRAIN_NOT_CONFIGURED"


def test_brain_unreachable_degrades_to_fixed_notice(client, parent, voice_env, monkeypatch):
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "tok")

    async def down_brain(user_text, parent_user_id, session_id, language=""):
        raise service.VoiceServiceError("BRAIN_UNAVAILABLE")

    monkeypatch.setattr(service, "ask_brain", down_brain)
    res = _post_turn(client, parent, text=ASR_SAMPLE)
    assert res.status_code == 200
    body = res.json()
    assert body["degraded"] is True
    assert body["reply_text"] == service.BRAIN_UNAVAILABLE_NOTICE  # 固定话术, 非模型输出
    assert body["reply_audio"]["available"] is False
    # 降级轮不落 doctor 消息 (没有真实回复)
    from minna.shared.store import default_store

    doctor_rows = [m for m in default_store.chat_messages if m["role"] == "doctor"]
    assert doctor_rows == []


# ---------------------------------------------------------------------------
# 3) 红线: L2 minute_ledger 扣减恒 0
# ---------------------------------------------------------------------------
def test_l2_turn_and_finish_never_deduct_ledger(client, parent, voice_env, monkeypatch):
    _mock_brain(monkeypatch)

    async def no_tts(reply_text, language=None):
        return None

    monkeypatch.setattr(service, "synthesize_reply", no_tts)
    admit = client.post("/api/v1/sessions/admit", json={"mode": "audio_only"}, headers=parent)
    sid = admit.json()["session_id"]
    balance_before = admit.json()["remaining_seconds"]

    turn = _post_turn(client, parent, text=ASR_SAMPLE, session_id=sid)
    assert turn.status_code == 200
    assert turn.json()["remaining_seconds"] == balance_before  # 语音轮不扣减

    # 恶意 billable_seconds 也不得让 L2 产生扣费 (router L2 分支 deduct 恒 0)
    finish = client.post(
        f"/api/v1/sessions/{sid}/finish",
        json={"billable_seconds": 999, "end_reason": "user_hangup"},
        headers=parent,
    )
    assert finish.status_code == 200
    fbody = finish.json()
    assert fbody["deducted_seconds"] == 0
    assert fbody["remaining_seconds"] == balance_before
    assert fbody["ledger_entry_id"] is None  # 不产生账行
    ledger = client.get("/api/v1/ledger/me", headers=parent)
    assert ledger.status_code == 200
    entries = ledger.json().get("entries", [])
    # 允许注册赠送等正向流水; 断言没有任何扣减行 (L2 零扣费红线)
    assert all(e["delta_seconds"] >= 0 for e in entries)
    assert all("deduct" not in str(e.get("event_type", "")) for e in entries)


def test_l3_mode_session_rejected_on_voice_turn(client, parent, voice_env, monkeypatch):
    _mock_brain(monkeypatch)

    async def no_tts(reply_text, language=None):
        return None

    monkeypatch.setattr(service, "synthesize_reply", no_tts)
    admit = client.post("/api/v1/sessions/admit", json={"mode": "text"}, headers=parent)
    sid = admit.json()["session_id"]
    res = _post_turn(client, parent, text=ASR_SAMPLE, session_id=sid)
    assert res.status_code == 409
    assert res.json()["detail"]["code"] == "NOT_L2_SESSION"


# ---------------------------------------------------------------------------
# 4) 红线: 日志零原文
# ---------------------------------------------------------------------------
def test_logs_never_contain_raw_text(client, parent, voice_env, monkeypatch, caplog):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "k")
    monkeypatch.setenv("MINIMAX_API_KEY", "k")
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "tok")
    _mock_asr(monkeypatch)
    _mock_brain(monkeypatch)

    async def fake_tts(reply_text, language=None):
        return TTS_SAMPLE_BYTES

    monkeypatch.setattr(service, "synthesize_reply", fake_tts)
    with caplog.at_level(logging.INFO, logger="minna.voice"):
        res = _post_turn(client, parent, audio_bytes=b"RIFFfake-wav-bytes")
    assert res.status_code == 200
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert ASR_SAMPLE[:10] not in logged
    assert BRAIN_SAMPLE[:10] not in logged
    assert "孩子写作业" not in logged and "我理解你的担心" not in logged
    assert TTS_SAMPLE_BYTES.decode(errors="ignore") not in logged
    assert "turn.done" in logged  # 可观测事件码存在


def test_safe_log_masks_text_fields(caplog):
    """红线单元级: _safe_log 收到文本型指标时只落长度, 不落内容。"""
    with caplog.at_level(logging.INFO, logger="minna.voice"):
        service._safe_log("unit.probe", text=ASR_SAMPLE, chars=5, ok=True)
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "孩子写作业" not in logged
    assert "text_len=" in logged and "chars=5" in logged and "ok=True" in logged


def test_collect_sse_reply_parses_brain_wire_format():
    """brain SSE wire format 拼接: delta 累加、[DONE] 终止、error 事件→不可用。"""
    sse = (
        'data: {"choices":[{"index":0,"delta":{"content":"我理解你的担心。"},'
        '"finish_reason":null}]}\n\n'
        'data: {"choices":[{"index":0,"delta":{"content":"试试这样。"},'
        '"finish_reason":null}]}\n\n'
        'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n'
        "data: [DONE]\n\n"
    )
    assert service._collect_sse_reply(sse) == "我理解你的担心。试试这样。"
    assert service._collect_sse_reply('data: {"error":{"code":"X"}}\n\n') is None
    assert service._collect_sse_reply("not-sse") is None


# ---------------------------------------------------------------------------
# 5) 鉴权 / 归属 / 入参校验
# ---------------------------------------------------------------------------
def test_voice_turn_requires_parent_token(client):
    res = client.post("/api/v1/voice/session/turn", data={"text": "hi"})
    assert res.status_code == 401
    assert res.json()["detail"]["code"] == "AUTH_REQUIRED"


def test_voice_turn_requires_consent(client):
    _, headers = login_and_consent(client, phone="+8613800138001", accept_consent=False)
    res = client.post("/api/v1/voice/session/turn", data={"text": "hi"}, headers=headers)
    assert res.status_code == 403


def test_missing_or_foreign_session_returns_404(client, parent, voice_env, monkeypatch):
    _mock_brain(monkeypatch)
    res = _post_turn(client, parent, text=ASR_SAMPLE, session_id="ses_missing")
    assert res.status_code == 404
    assert res.json()["detail"]["code"] == "SESSION_NOT_FOUND"
    # 他人会话同样 404 (不泄露存在性)
    other = client.post(
        "/api/v1/auth/sms/verify",
        json={"phone_e164": "+8613800130099", "otp_code": "123456",
              "school_id": "sz_pilot", "role": "parent"},
    )
    other_headers = {"Authorization": f"Bearer {other.json()['access_token']}"}
    client.post("/api/v1/consent/accept", json={}, headers=other_headers)
    admit = client.post("/api/v1/sessions/admit", json={"mode": "audio_only"}, headers=parent)
    foreign_sid = admit.json()["session_id"]
    res2 = _post_turn(client, other_headers, text=ASR_SAMPLE, session_id=foreign_sid)
    assert res2.status_code == 404


def test_no_audio_and_no_text_returns_400(client, parent):
    res = client.post("/api/v1/voice/session/turn", data={}, headers=parent)
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "NO_AUDIO_OR_TEXT"


def test_audio_too_large_returns_413(client, parent):
    res = client.post(
        "/api/v1/voice/session/turn",
        files={"audio": ("big.wav", b"x" * (10 * 1024 * 1024 + 1), "audio/wav")},
        headers=parent,
    )
    assert res.status_code == 413
    assert res.json()["detail"]["code"] == "AUDIO_TOO_LARGE"


def test_unsupported_audio_format_returns_415(client, parent, voice_env):
    res = client.post(
        "/api/v1/voice/session/turn",
        files={"audio": ("evil.exe", b"MZfake", "application/octet-stream")},
        headers=parent,
    )
    assert res.status_code == 415
    assert res.json()["detail"]["code"] == "UNSUPPORTED_AUDIO_FORMAT"


def test_asr_upstream_failure_returns_502(client, parent, voice_env, monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "k")

    async def failing_asr(audio_bytes, filename, content_type):
        return None  # 上游失败的真实返回形状

    monkeypatch.setattr(service, "asr_transcribe", failing_asr)
    res = _post_turn(client, parent, audio_bytes=b"RIFFfake-wav-bytes")
    assert res.status_code == 502
    assert res.json()["detail"]["code"] == "ASR_TRANSCRIBE_FAILED"


# ---------------------------------------------------------------------------
# Spec 16 复核: TTS 可观测性 — 上游故障/降级必须落结构化 warning (零原文)
# ---------------------------------------------------------------------------
class _FakeTTSResponse:
    def __init__(self, status_code, payload, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx

            raise httpx.HTTPStatusError(
                f"server error {self.status_code}", request=None, response=self
            )


class _FakeTTSClient:
    response = None

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, headers=None, json=None):
        return type(self).response


def _patch_tts_upstream(monkeypatch, response: _FakeTTSResponse) -> None:
    monkeypatch.setenv("MINIMAX_API_KEY", "k")
    monkeypatch.setenv("MINIMAX_GROUP_ID", "g")
    _FakeTTSClient.response = response
    monkeypatch.setattr(service.httpx, "AsyncClient", _FakeTTSClient)


def test_tts_biz_error_logs_warning_without_original_text(
    client, parent, voice_env, monkeypatch, caplog
):
    """MiniMax HTTP 200 + base_resp 业务错误: 返回 None (行为不变) 且落 warning,
    body 只含上游回执, 绝不出现 brain 回复原文 (红线 2)。"""
    import asyncio

    _patch_tts_upstream(
        monkeypatch,
        _FakeTTSResponse(200, {"base_resp": {"status_code": 2049, "status_msg": "invalid group"}}),
    )
    with caplog.at_level(logging.WARNING, logger="minna.voice"):
        result = asyncio.run(service.synthesize_reply(BRAIN_SAMPLE))
    assert result is None
    assert any(
        "tts.upstream_empty_audio" in r.message and "status=200" in r.message
        and "invalid group" in r.message
        for r in caplog.records
    )
    assert all(BRAIN_SAMPLE not in r.getMessage() for r in caplog.records)


def test_tts_http_error_logs_status_and_body(voice_env, monkeypatch, caplog):
    import asyncio

    _patch_tts_upstream(monkeypatch, _FakeTTSResponse(503, {}, text="upstream exploded"))
    with caplog.at_level(logging.WARNING, logger="minna.voice"):
        result = asyncio.run(service.synthesize_reply("回复文本"))
    assert result is None
    assert any(
        "tts.upstream_http_error" in r.message and "status=503" in r.message
        for r in caplog.records
    )


def test_router_tts_fallback_logs_reason(client, parent, voice_env, monkeypatch, caplog):
    """凭据缺失与合成空两种降级都要带 reason 落 warning, 响应字段不变。"""
    _mock_brain(monkeypatch)

    async def empty_tts(text, language=None):
        return None

    monkeypatch.setattr(service, "synthesize_reply", empty_tts)
    with caplog.at_level(logging.WARNING, logger="minna.voice"):
        res = _post_turn(client, parent, text=ASR_SAMPLE)
    assert res.status_code == 200
    assert res.json()["tts_backend"] == "client_tts_fallback"
    assert any("tts.fallback reason=credentials_missing" in r.message for r in caplog.records)

    monkeypatch.setenv("MINIMAX_API_KEY", "k")  # 有凭据但合成空 → synthesis_empty
    with caplog.at_level(logging.WARNING, logger="minna.voice"):
        res2 = _post_turn(client, parent, text=ASR_SAMPLE)
    assert res2.status_code == 200
    assert res2.json()["tts_backend"] == "client_tts_fallback"
    assert any("tts.fallback reason=synthesis_empty" in r.message for r in caplog.records)
    assert all(BRAIN_SAMPLE not in r.getMessage() for r in caplog.records)
