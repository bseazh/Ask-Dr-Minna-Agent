"""Wave 14 settlement: the brain spoken-shape gate vs the session-summary leg.

The summary card (``summarize_session_report`` -> brain with
``X-Minna-Channel: summary``) forbids asking the parent anything back, while
the spoken-dialogue gate forces an empathy opener plus a closing follow-up
question. Enforcing both dropped every real summary onto the spoken fallback
line ("现有资料还没有覆盖这个问题…"). These tests pin the settlement:

(a) the summary channel is exempt from the two spoken-shape rules and the
    spoken hard cap, using the wider summary budget instead;
(b) every safety/content rule (blacklist, medical, label, en pin, AI phrase)
    still kills a summary, and the spoken fallback still wins;
(c) the live conversation path (voice/text/no header) keeps the exact
    previous gate behaviour — the same card text still double-kills;
(d) ``summarize_session_report`` marks its brain call with the summary
    channel header and ``ask_brain`` never does.

The fake DashScope endpoint here is a local HTTPServer so no real service or
credential is needed; the loopback acceptance of this settlement is exercised
separately against a real brain + real LLM.
"""
from __future__ import annotations

import asyncio
import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from minna.brain import app as brain_mod
from minna.brain.prompts import (
    MAX_SUMMARY_EN_WORDS,
    MAX_SUMMARY_HAN_CHARS,
    style_check,
)
from minna.domains.plans_reports import summary_service as service

# A realistic three-line summary card: statement-only, no empathy opener in
# the first line, no question mark anywhere, 130+ han chars (over the spoken
# hard cap but inside the summary budget).
SUMMARY_CARD = (
    "核心困扰：家长最头疼的是孩子早上起床总是拖延，催了很多次都没用，早上经常闹得不愉快。\n"
    "建议：前一天晚上和孩子一起商量明早的穿衣顺序；把闹钟换成孩子选的音乐铃声；"
    "起床后先给一个拥抱再提醒流程，坚持一周固定节奏。\n"
    "沟通话术：宝贝，我们像小火箭一样倒数三个数再出发，妈妈在门口等你。"
)


# ---------------------------------------------------------------------------
# (a) prompts.style_check: exemption path vs the unchanged default path
# ---------------------------------------------------------------------------

def test_summary_channel_exempts_spoken_shape_rules():
    """The card shape (no empathy opener, no follow-up question, over the
    spoken cap) passes on the summary leg."""
    verdict = style_check(SUMMARY_CARD, "zh-CN", summary=True)
    assert verdict == {"passed": True, "reasons": []}
    # Same text without a language pin (legacy callers) also passes.
    assert style_check(SUMMARY_CARD, summary=True)["passed"] is True


def test_default_path_still_double_kills_the_card():
    """Non-exempt callers keep the exact previous behaviour: the same card
    text fails the spoken shape gate — the production double-kill
    (opening_empathy_missing + followup_question_missing) reproduced. The
    spoken-cap dimension is covered by the budget test below."""
    verdict = style_check(SUMMARY_CARD, "zh-CN")
    assert verdict["passed"] is False
    assert "opening_empathy_missing" in verdict["reasons"]
    assert "followup_question_missing" in verdict["reasons"]


def test_summary_budget_is_wider_than_the_spoken_cap():
    """A card inside the summary budget but over the spoken cap passes only on
    the summary leg; a runaway card fails both."""
    over_spoken = "核心困扰：" + "陪" * 131
    assert style_check(over_spoken, "zh-CN")["passed"] is False
    assert style_check(over_spoken, "zh-CN", summary=True)["passed"] is True
    runaway = "核心困扰：" + "拖" * (MAX_SUMMARY_HAN_CHARS + 1)
    verdict = style_check(runaway, "zh-CN", summary=True)
    assert verdict["passed"] is False
    assert "length_over_limit" in verdict["reasons"]
    assert MAX_SUMMARY_HAN_CHARS > 130 and MAX_SUMMARY_EN_WORDS > 75


# ---------------------------------------------------------------------------
# (b) safety/content rules stay enforced on the summary leg
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("rule", "card"),
    [
        ("blacklist_term", "核心困扰：孩子哭闹。建议：这个问题我可以保证治好。沟通话术：放心。"),
        ("medical_term", "核心困扰：孩子不专心。建议：这种情况确诊为注意力缺陷需就医。沟通话术：陪伴他。"),
        ("label_term", "核心困扰：孩子坐不住。建议：多陪伴。沟通话术：他是不是有点多动，别急。"),
    ],
    ids=["blacklist", "medical", "label"],
)
def test_summary_channel_still_enforces_safety_rules(rule: str, card: str):
    verdict = style_check(card, "zh-CN", summary=True)
    assert verdict["passed"] is False
    assert any(reason.startswith(rule) for reason in verdict["reasons"]), verdict


def test_summary_channel_keeps_the_en_pin_guard():
    """An en-pinned summary that came back in Mandarin is still a pinning
    failure — the exemption never lifts the language guard."""
    verdict = style_check(SUMMARY_CARD, "en", summary=True)
    assert verdict["passed"] is False
    assert "english_pin_violation" in verdict["reasons"]


# ---------------------------------------------------------------------------
# (c) brain app: the channel header routes the exemption, absence does not
# ---------------------------------------------------------------------------

class _FakeLLMHandler(BaseHTTPRequestHandler):
    """Fake DashScope chat endpoint echoing one canned answer."""

    answer = ""
    requests: list[dict] = []

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        type(self).requests.append(json.loads(self.rfile.read(length) or b"{}"))
        body = json.dumps({"choices": [{"message": {"content": type(self).answer}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence the test console
        pass


@contextmanager
def _fake_llm_server():
    _FakeLLMHandler.requests = []
    server = HTTPServer(("127.0.0.1", 0), _FakeLLMHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        thread.join(timeout=5)


def _sse_text(res) -> str:
    return "".join(
        json.loads(line.removeprefix("data: "))["choices"][0]["delta"].get("content", "")
        for line in res.text.splitlines()
        if line.startswith("data: {")
        and json.loads(line.removeprefix("data: "))["choices"][0]["delta"].get("content")
    )


def _post_chat(monkeypatch, llm_base: str, headers_extra: dict | None = None):
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "test-token")
    monkeypatch.setenv("DASHSCOPE_BASE_URL", llm_base)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    return TestClient(brain_mod.app).post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer test-token", **(headers_extra or {})},
        json={"messages": [{"role": "user", "content": "请根据通话记录出小结"}]},
    )


def test_summary_channel_emits_the_real_card(monkeypatch):
    """With X-Minna-Channel: summary the card flows through — no spoken
    fallback line, even though the card has no empathy opener and no question.
    Retrieval is skipped, so no knowledge context is requested."""
    _FakeLLMHandler.answer = SUMMARY_CARD
    with _fake_llm_server() as llm_base:
        monkeypatch.setenv("MINNA_OV_GATEWAY_BASE", "")  # gateway leg off
        monkeypatch.setattr(brain_mod, "OV_BASE", "")
        monkeypatch.setattr(brain_mod, "OV_KEY", "")
        res = _post_chat(monkeypatch, llm_base, {"X-Minna-Channel": "summary"})
    assert res.status_code == 200
    text = _sse_text(res)
    assert text == _FakeLLMHandler.answer  # the card itself, not the fallback
    assert not text.startswith("现有资料还没有覆盖这个问题")
    # The three-line layout survives: the card leaves as one scrubbed block,
    # not through the per-sentence TTS loop that would strip the newlines.
    assert text.count("\n") == 2
    # One LLM call: the card passed the gate on the first try, no shaped retry.
    assert len(_FakeLLMHandler.requests) == 1
    system_prompt = _FakeLLMHandler.requests[0]["messages"][0]["content"]
    assert "小结任务" in system_prompt
    assert "结尾自然抛 1 句轻追问" not in system_prompt  # spoken shape not taught


def test_live_conversation_path_still_kills_the_card(monkeypatch):
    """The very same card via the default (voice) channel never flows through —
    the exemption is channel-scoped. Spec 19: a fresh dialogue turn is an
    empathy turn, so the card (advice-shaped) is rejected by the stage gate
    and the turn lands on the natural empathy-stage spoken fallback instead
    of the old canned refusal line."""
    from minna.brain import state_machine as sm

    sm.reset_all()
    state = sm.get_or_create("summary-channel-live-conv")
    state.stage = sm.STAGE_1
    _FakeLLMHandler.answer = SUMMARY_CARD
    with _fake_llm_server() as llm_base:
        monkeypatch.setenv("MINNA_OV_GATEWAY_BASE", "")  # gateway leg off
        monkeypatch.setattr(brain_mod, "OV_BASE", "")
        monkeypatch.setattr(brain_mod, "OV_KEY", "")
        res = _post_chat(
            monkeypatch, llm_base, {"X-Minna-Session-ID": "summary-channel-live-conv"})
    text = _sse_text(res)
    assert text == brain_mod.stage_fallback(sm.STAGE_1, "zh-CN")
    assert SUMMARY_CARD not in text


def test_summary_channel_still_falls_back_on_blacklist_output(monkeypatch):
    """A summary that claims a guaranteed cure is still rejected — the safety
    rules are not lifted by the exemption."""
    _FakeLLMHandler.answer = "核心困扰：孩子哭闹。建议：这个问题我可以保证治好。沟通话术：放心。"
    with _fake_llm_server() as llm_base:
        monkeypatch.setenv("MINNA_OV_GATEWAY_BASE", "")  # gateway leg off
        monkeypatch.setattr(brain_mod, "OV_BASE", "")
        monkeypatch.setattr(brain_mod, "OV_KEY", "")
        res = _post_chat(monkeypatch, llm_base, {"X-Minna-Channel": "summary"})
    text = _sse_text(res)
    assert text.startswith("现有资料还没有覆盖这个问题")
    assert "保证治好" not in text


def test_normalize_channel_pins_unknown_to_voice():
    assert brain_mod._normalize_channel("summary") == "summary"
    assert brain_mod._normalize_channel("Summary") == "summary"
    assert brain_mod._normalize_channel("text") == "text"
    assert brain_mod._normalize_channel("voice") == "voice"
    assert brain_mod._normalize_channel("") == "voice"
    assert brain_mod._normalize_channel("anything-else") == "voice"


def test_summary_channel_degraded_line_never_says_voice_service(monkeypatch):
    """T-10 (Phase 1): a dead LLM on the summary leg lands on the TEXT-channel
    degrade line — Dr Minna is busy, never the voice service."""
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "test-token")
    monkeypatch.setenv("DASHSCOPE_BASE_URL", "http://127.0.0.1:1")  # dead port
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setenv("MINNA_OV_GATEWAY_BASE", "")
    monkeypatch.setattr(brain_mod, "OV_BASE", "")
    monkeypatch.setattr(brain_mod, "OV_KEY", "")
    res = _post_chat(monkeypatch, "http://127.0.0.1:1", {"X-Minna-Channel": "summary"})
    assert res.status_code == 200
    text = _sse_text(res)
    assert text == brain_mod.DEGRADES_BY_CHANNEL["text"]["zh-CN"]
    assert "语音" not in text and "周博士这会儿有点忙" in text


# ---------------------------------------------------------------------------
# (d) the summary leg marks its brain call; live conversation does not
# ---------------------------------------------------------------------------

class _FakeSSEResponse:
    status_code = 200

    def __init__(self, body: str):
        self._body = body

    def json(self) -> dict:
        return {}

    @property
    def text(self) -> str:
        return self._body

    def raise_for_status(self) -> None:
        return None


class _RecordingClient:
    """Stand-in httpx.AsyncClient recording the outgoing post."""

    posts: list[dict] = []
    response: _FakeSSEResponse | None = None

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, headers=None, json=None):
        type(self).posts.append({"url": url, "headers": headers or {}, "json": json or {}})
        return type(self).response


def _sse_body(text: str) -> str:
    event = {"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]}
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n" + "data: [DONE]\n\n"


def test_summarize_session_report_marks_the_summary_channel(monkeypatch):
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "tok")
    _RecordingClient.posts = []
    _RecordingClient.response = _FakeSSEResponse(_sse_body(SUMMARY_CARD))
    monkeypatch.setattr(service.httpx, "AsyncClient", _RecordingClient)

    report = asyncio.run(
        service.summarize_session_report(["家长: 孩子早上拖延", "周博士: 我们聊聊固定节奏"], "zh-CN", "ses_1", 600)
    )
    assert report == SUMMARY_CARD
    post = _RecordingClient.posts[0]
    assert post["headers"]["X-Minna-Channel"] == "summary"
    assert post["headers"]["X-Minna-Language"] == "zh-CN"
    assert "不要反问" in post["json"]["messages"][0]["content"]


def test_ask_brain_never_marks_the_summary_channel(monkeypatch):
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "tok")
    _RecordingClient.posts = []
    _RecordingClient.response = _FakeSSEResponse(_sse_body("我理解你的感受。你愿意试试吗？"))
    monkeypatch.setattr(service.httpx, "AsyncClient", _RecordingClient)

    asyncio.run(service.ask_brain("孩子发脾气", "usr_1", "ses_1", "yue"))
    post = _RecordingClient.posts[0]
    assert "X-Minna-Channel" not in post["headers"]
