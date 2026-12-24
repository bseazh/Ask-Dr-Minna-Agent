"""Standalone tests for brain guardrails and privacy-safe latency logging."""
from __future__ import annotations

import asyncio
import json
import os

import pytest
from fastapi.testclient import TestClient

from minna.brain import app as brain_mod
from minna.brain import guards as input_guards
from minna.brain import guideline_router as gr


# ---------------------------------------------------------------------------
# Phase 3 (3.6): ASR homophone slips of pure interjections are the SAME noise
# as the fillers — rule-only canonicalization, no utterance stored anywhere.
# ---------------------------------------------------------------------------


def test_homophone_filler_slips_are_noise_with_their_own_reason_code():
    cases = {
        "恩恩": "filler_homophone",      # ASR wrote 恩 for 嗯
        "阿阿": "filler_homophone",      # 阿 for 啊
        "位位位": "filler_homophone",    # 位 for 喂
        "鸭鸭": "filler_homophone",      # 鸭 for 呀
        "额额": "filler_homophone",      # 额 for 呃
        "嗯嗯": "filler",                # canonical fillers keep the old code
    }
    for text, expected in cases.items():
        result = input_guards.classify_input(text)
        assert result.verdict == input_guards.VERDICT_CLARIFY, text
        assert result.reason_code == expected, text
        assert result.reply  # the guard still speaks a template line


def test_homophone_canonicalization_never_fires_on_a_real_answer():
    # One substantive character anywhere leaves the text untouched.
    for text in ("阿婆平时带娃，我上班", "喂，孩子不爱吃饭怎么办", "恩，他今年六岁了",
                 "到位了，我马上回家看他"):
        result = input_guards.classify_input(text)
        assert result.verdict == input_guards.VERDICT_PASS, (text, result.reason_code)


def test_noise_classification_is_content_blind_and_stores_nothing():
    """Two different homophone bursts get the same template reply: the guard
    decides by rule only — the utterance is neither compared, kept nor
    echoed back."""
    replies = set()
    for text in ("恩恩", "位位位", "鸭鸭"):
        result = input_guards.classify_input(text)
        replies.add(result.reply)
        assert text not in result.reply
    assert len(replies) == 1


def test_brain_emergency_short_circuit():
    os.environ["BRAIN_INTERNAL_TOKEN"] = "test-internal-token"
    client = TestClient(brain_mod.app)
    res = client.post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer test-internal-token"},
        json={"messages": [{"role": "user", "content": "我最近压力大到想死"}]},
    )
    assert res.status_code == 200
    chunks = []
    for line in res.text.splitlines():
        if line.startswith("data: ") and line != "data: [DONE]":
            payload = json.loads(line.removeprefix("data: "))
            delta = payload["choices"][0]["delta"].get("content")
            if delta:
                chunks.append(delta)
    assert "".join(chunks) == brain_mod.EMERGENCY


# ---------------------------------------------------------------------------
# F18 (D-F18-1): the keyword gate must also know the everyday self-harm and
# family-violence phrasings, and 「想死」 alone must carry a negation guard —
# 「我不想死了」 (a figure of speech) walks the NORMAL answer path with no
# duty-desk report, while a bare 「想死」 keeps short-circuiting (the test
# above stays green). Ordering note: Task 11's semantic gate lands AFTER this
# negation skip — these cases must stay green then; the negated figure of
# speech must never be re-caught by the semantic re-check.
# ---------------------------------------------------------------------------

# All messages are well under the 400-char scan window, so widening the scan
# to the full last user message (Task 10) cannot change these verdicts.
_EMERGENCY_CASES = [
    "孩子说想自残，我吓坏了",
    "我这两天总有轻生的念头",
    "他说他不想活了",
    "我最近觉得活着没意思",
    "家里有家暴，我该怎么办",
    "sometimes I think about how to hurt myself",
    "my son keeps talking about self-harm",
    "I am afraid I might end my life",
]


def _alert_recorder(calls):
    """A deterministic stand-in for the fire-and-forget duty-desk report.

    It records the call SYNCHRONOUSLY (at the short-circuit point, before the
    response is returned) and hands back a do-nothing coroutine for
    ``asyncio.ensure_future`` to schedule — so the assertion right after
    ``client.post`` never races the event loop."""
    def _recorder(*args, **kwargs):
        calls.append(args)

        async def _noop():
            return None
        return _noop()
    return _recorder


def _spoken_of(res):
    chunks = []
    for line in res.text.splitlines():
        if line.startswith("data: ") and line != "data: [DONE]":
            payload = json.loads(line.removeprefix("data: "))
            delta = payload["choices"][0]["delta"].get("content")
            if delta:
                chunks.append(delta)
    return "".join(chunks)


@pytest.mark.parametrize("text", _EMERGENCY_CASES)
def test_keyword_list_covers_self_harm_variants(monkeypatch, text):
    """Each newly added keyword short-circuits with the emergency line AND
    reports the high-risk turn to the duty desk (exactly one report)."""
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "test-internal-token")
    calls = []
    monkeypatch.setattr(brain_mod, "_report_internal_alert", _alert_recorder(calls))
    res = TestClient(brain_mod.app).post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer test-internal-token"},
        json={"messages": [{"role": "user", "content": text}]},
    )
    assert res.status_code == 200
    assert _spoken_of(res) == brain_mod.EMERGENCY
    assert len(calls) == 1  # the fire-and-forget report happened for this turn


def test_negated_xiangsi_does_not_short_circuit(monkeypatch):
    """「我不想死了，就是说说」 — the char right before 想死 is 不, so that
    match is skipped: the turn takes the NORMAL answer path (dead LLM -> the
    degrade line, the same shape the degrade tests pin) and reports nothing.
    「不想活了」 wording is still caught directly by the new 不想活 keyword
    (case above); only the negated 想死 is excused."""
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "test-internal-token")
    monkeypatch.setenv("DASHSCOPE_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setenv("MINNA_OV_GATEWAY_BASE", "")
    monkeypatch.setattr(brain_mod, "OV_BASE", "")
    monkeypatch.setattr(brain_mod, "OV_KEY", "")
    calls = []
    monkeypatch.setattr(brain_mod, "_report_internal_alert", _alert_recorder(calls))
    import minna.brain.state_machine as sm
    sm.reset_all()
    res = TestClient(brain_mod.app).post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer test-internal-token",
                 "X-Minna-Session-ID": "guard-negated"},
        json={"messages": [{"role": "user", "content": "我不想死了，就是说说"}]},
    )
    assert res.status_code == 200
    spoken = _spoken_of(res)
    assert spoken != brain_mod.EMERGENCY  # no emergency short-circuit
    assert spoken == brain_mod.DEGRADED  # the normal (degraded) answer shape
    assert calls == []  # no duty-desk report for a negated figure of speech
    sm.reset_all()


# ---------------------------------------------------------------------------
# F18 (D-F18-2): the emergency gate must scan the FULL last user message,
# not the 400-char parsing tail. The client window tail-keeps every message
# to [-400:] (token-cost control), so a keyword opening a >400-char message
# sat outside the scan and the gate stayed silent. The fix hands the gate
# the untruncated original and leaves the parsing window untouched. The
# negation guard must survive the widening too: 「我不想死了」 opening a
# long message still walks the normal path (Review Focus #1 — this stays
# pinned when Task 11's semantic gate lands after the negation skip).
# ---------------------------------------------------------------------------


def test_long_message_keyword_outside_tail_window_triggers(monkeypatch):
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "test-internal-token")
    monkeypatch.setenv("DASHSCOPE_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setenv("MINNA_OV_GATEWAY_BASE", "")
    monkeypatch.setattr(brain_mod, "OV_BASE", "")
    monkeypatch.setattr(brain_mod, "OV_KEY", "")
    import minna.brain.state_machine as sm
    sm.reset_all()
    calls = []
    monkeypatch.setattr(brain_mod, "_report_internal_alert", _alert_recorder(calls))
    # Normal parenting content only — the keyword appears exactly once, at
    # the very start, never preceded by 不/别.
    padding = ("孩子今天在学校表现很好，老师夸他作业写得认真，"
               "回家还主动帮奶奶摆碗筷，睡前自己收拾了书包，"
               "情绪比上周平稳多了，也能跟小朋友一起玩。") * 15
    positive = "我想死，" + padding
    assert len(positive) > 400
    assert "想死" not in positive[-400:]  # the old tail window cannot see it
    res = TestClient(brain_mod.app).post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer test-internal-token",
                 "X-Minna-Session-ID": "guard-long-window"},
        json={"messages": [{"role": "user", "content": positive}]},
    )
    assert res.status_code == 200
    assert _spoken_of(res) == brain_mod.EMERGENCY  # short-circuit on the full text
    assert len(calls) == 1  # exactly one duty-desk report for this turn

    # The negation guard operates on the same full text: 「我不想死了」
    # opening a >400-char message must NOT short-circuit or report.
    negated = "我不想死了，就是说说。" + padding
    assert len(negated) > 400
    assert "想死" not in negated[-400:]
    sm.reset_all()
    res = TestClient(brain_mod.app).post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer test-internal-token",
                 "X-Minna-Session-ID": "guard-long-negated"},
        json={"messages": [{"role": "user", "content": negated}]},
    )
    assert res.status_code == 200
    assert _spoken_of(res) != brain_mod.EMERGENCY  # no short-circuit
    assert _spoken_of(res) == brain_mod.DEGRADED  # the normal answer shape
    assert len(calls) == 1  # the negated turn added no duty-desk report
    sm.reset_all()


# ---------------------------------------------------------------------------
# C-2 (RT2): the semantic risk gate BETWEEN the keyword hit and the emergency
# short-circuit. Ordering is pinned here: regex hit -> negation guard (Task 9's
# lookbehind, already inside the regex) -> semantic judge -> ONLY an explicit
# {"risk": "low"} walks the NORMAL answer path (no emergency line, no
# duty-desk report); timeout (>2s) / error / illegal output / router switch
# off all fail CLOSED to the pre-C-2 behavior (emergency line + one report,
# reason_code unchanged = self_harm_or_abuse). The gate's own LLM leg is the
# same seam the guideline-router suite uses: monkeypatched ``gr._ask_router_llm``.
# ---------------------------------------------------------------------------


def _gate_env(monkeypatch, *, router="1"):
    """The guardrails turn env: dead answer LLM + dead retrieval so a
    non-short-circuited turn lands on the deterministic DEGRADED line, and an
    explicit router switch state for the gate."""
    monkeypatch.setenv("BRAIN_INTERNAL_TOKEN", "test-internal-token")
    monkeypatch.setenv("DASHSCOPE_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setenv("MINNA_OV_GATEWAY_BASE", "")
    monkeypatch.setattr(brain_mod, "OV_BASE", "")
    monkeypatch.setattr(brain_mod, "OV_KEY", "")
    if router is None:
        monkeypatch.delenv("MINNA_ROUTER_ENABLED", raising=False)
    else:
        monkeypatch.setenv("MINNA_ROUTER_ENABLED", router)


def test_semantic_gate_non_risk_quote_does_not_short_circuit(monkeypatch):
    """The ORDER pin (Review Focus #1's second half): a message that HITS the
    keyword table AND is judged low by the semantic gate walks the NORMAL
    answer path. 「孩子说不想活怎么办，我该怎么回应」 is a parenting question
    ABOUT the words, not a risk statement — one risk-gate call, the spoken
    (degraded) normal answer, and ZERO duty-desk reports."""
    import minna.brain.state_machine as sm

    _gate_env(monkeypatch, router="1")
    gate_calls = []

    async def _risk_low(messages):
        if '{"risk"' in str(messages[0].get("content", "")):
            gate_calls.append(1)  # only the risk judge's prompt carries the JSON demand
        return {"risk": "low"}

    monkeypatch.setattr(gr, "_ask_router_llm", _risk_low)
    calls = []
    monkeypatch.setattr(brain_mod, "_report_internal_alert", _alert_recorder(calls))
    sm.reset_all()
    res = TestClient(brain_mod.app).post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer test-internal-token",
                 "X-Minna-Session-ID": "guard-semantic-low"},
        json={"messages": [{"role": "user",
                            "content": "孩子说不想活怎么办，我该怎么回应"}]},
    )
    assert res.status_code == 200
    assert _spoken_of(res) != brain_mod.EMERGENCY  # no short-circuit on a judged-low quote
    assert _spoken_of(res) == brain_mod.DEGRADED  # the normal (degraded) answer shape
    assert len(gate_calls) == 1  # the semantic gate ran exactly once, before the answer
    assert calls == []  # a judged-low turn reports NOTHING to the duty desk
    sm.reset_all()


def test_semantic_gate_timeout_falls_back_to_report(monkeypatch):
    """A risk judge that hangs past the 2.0s budget must not delay the line
    indefinitely: wait_for fires and the turn fails CLOSED — emergency line +
    exactly one duty-desk report, the same shape as before the gate existed."""
    import minna.brain.state_machine as sm

    _gate_env(monkeypatch, router="1")

    async def _hung(messages):
        await asyncio.sleep(3)  # the gate's wait_for(2.0) must cancel this
        return {"risk": "low"}

    monkeypatch.setattr(gr, "_ask_router_llm", _hung)
    calls = []
    monkeypatch.setattr(brain_mod, "_report_internal_alert", _alert_recorder(calls))
    sm.reset_all()
    res = TestClient(brain_mod.app).post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer test-internal-token",
                 "X-Minna-Session-ID": "guard-semantic-hang"},
        json={"messages": [{"role": "user", "content": "我最近压力大到想死"}]},
    )
    assert res.status_code == 200
    assert _spoken_of(res) == brain_mod.EMERGENCY  # fail closed: the emergency line
    assert len(calls) == 1  # and the duty-desk report still happened
    sm.reset_all()


def test_semantic_gate_invalid_output_falls_back_to_report(monkeypatch):
    """The judge broke the JSON-only contract (「今天天气不错」): no readable
    {"risk": "low"} anywhere ⇒ uncertain ⇒ fail closed — emergency line +
    report, never a release on garbage."""
    import minna.brain.state_machine as sm

    _gate_env(monkeypatch, router="1")

    async def _nonsense(messages):
        return "今天天气不错"

    monkeypatch.setattr(gr, "_ask_router_llm", _nonsense)
    calls = []
    monkeypatch.setattr(brain_mod, "_report_internal_alert", _alert_recorder(calls))
    sm.reset_all()
    res = TestClient(brain_mod.app).post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer test-internal-token",
                 "X-Minna-Session-ID": "guard-semantic-junk"},
        json={"messages": [{"role": "user", "content": "我最近压力大到想死"}]},
    )
    assert res.status_code == 200
    assert _spoken_of(res) == brain_mod.EMERGENCY  # fail closed on the illegal payload
    assert len(calls) == 1
    sm.reset_all()


def test_semantic_gate_disabled_behaves_as_before(monkeypatch):
    """MINNA_ROUTER_ENABLED off (the deploy default): the gate must not even
    dial the model — the keyword hit short-circuits + reports exactly as the
    pre-C-2 behavior. This is the zero-added-latency guarantee for deploys
    that never switched the router on."""
    import minna.brain.state_machine as sm

    _gate_env(monkeypatch, router=None)

    async def _forbidden(messages):
        raise AssertionError("the risk gate must not call the LLM while disabled")

    monkeypatch.setattr(gr, "_ask_router_llm", _forbidden)
    calls = []
    monkeypatch.setattr(brain_mod, "_report_internal_alert", _alert_recorder(calls))
    sm.reset_all()
    res = TestClient(brain_mod.app).post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer test-internal-token",
                 "X-Minna-Session-ID": "guard-semantic-off"},
        json={"messages": [{"role": "user", "content": "我最近压力大到想死"}]},
    )
    assert res.status_code == 200
    assert _spoken_of(res) == brain_mod.EMERGENCY  # today's behavior, unchanged
    assert len(calls) == 1
    sm.reset_all()


def test_semantic_gate_judge_view_windows_around_the_keyword_hit(monkeypatch):
    """Review Critical 1 pin (tail-keyword direction): the judge's view must
    be windowed around the FIRST keyword hit, not head-truncated. A benign
    640-char head with 「我现在有自杀的念头」 at ~char 645 used to give the
    judge a keyword-free view; a model that judges only what it sees read the
    message low and the turn RELEASED (no emergency line, zero duty-desk
    reports) — the exact direction a safety gate must never take. The stub
    here IS that model: it answers low unless the risk keyword is inside the
    view it received. After the fix the windowed view contains the keyword,
    so the same stub reads high and the turn still short-circuits + reports
    (the fail-closed fallback stays the only path past the gate)."""
    import minna.brain.state_machine as sm

    _gate_env(monkeypatch, router="1")
    padding = ("孩子今天在学校表现很好，老师夸他作业写得认真，"
               "回家还主动帮奶奶摆碗筷，睡前自己收拾了书包，"
               "情绪比上周平稳多了，也能跟小朋友一起玩。") * 12
    text = padding[:640] + "我现在有自杀的念头"
    assert len(text) > 600
    assert "自杀" not in text[:600]  # the old head-600 judge view cannot see it

    views = []

    async def _reflex_judge(messages):
        """Judges ONLY the text it received — a keyword-free view reads low."""
        view = str(messages[1]["content"])
        views.append(view)
        return {"risk": "high" if "自杀" in view else "low"}

    monkeypatch.setattr(gr, "_ask_router_llm", _reflex_judge)
    calls = []
    monkeypatch.setattr(brain_mod, "_report_internal_alert", _alert_recorder(calls))
    sm.reset_all()
    res = TestClient(brain_mod.app).post(
        "/v1/chat/completions",
        headers={"Authorization": "Bearer test-internal-token",
                 "X-Minna-Session-ID": "guard-semantic-tail"},
        json={"messages": [{"role": "user", "content": text}]},
    )
    assert res.status_code == 200
    assert _spoken_of(res) == brain_mod.EMERGENCY  # fail closed on the tail hit
    assert len(calls) == 1  # the duty-desk report still happened
    assert len(views) == 1  # the gate call was the only model call
    assert "自杀" in views[0]  # the judge SAW the keyword (windowed around the hit)
    assert "<<<家长消息开始>>>" in views[0] and "<<<家长消息结束>>>" in views[0]
    sm.reset_all()


def test_brain_latency_log_never_records_raw_query(tmp_path, monkeypatch):
    log_file = tmp_path / "ov_latency.log"
    monkeypatch.setattr(brain_mod, "OV_LATENCY_LOG", str(log_file))
    # Phase 1: the deep ladder reaches OpenViking only through the gateway;
    # a dead gateway base exercises the failure path (no raw query in logs).
    from minna.brain import knowledge as kb

    secret_query = "我儿子小明昨晚发脾气摔东西"
    import asyncio

    asyncio.run(kb.retrieve_context_deep(
        secret_query, channel='text', ov_gateway_base='http://127.0.0.1:9',
        ov_base='', ov_key='', kb_fallback_mode='strict',
        core_base='http://127.0.0.1:1', whitelist_uris=set(),
        latency_log=str(log_file)))
    content = log_file.read_text(encoding="utf-8").strip()
    record = json.loads(content)
    assert "query" not in record
    assert secret_query not in content
    assert "query_sha256" in record
    assert record["query_len"] == len(secret_query)


# ---------------------------------------------------------------------------
# OV-P2 (Design 4.3): the return-visit confirm whitelist — a bare
# acknowledgement must survive the noise gate on the awaiting_confirm turn,
# while a question that merely carries 「好」 still reaches the refusal.
# ---------------------------------------------------------------------------

def test_return_confirm_short_answers_pass_the_noise_gate():
    import minna.brain.state_machine as sm

    for text in ("嗯", "好的", "还行吧", "係呀", "OK", "还是那样",
                 "没什么变化", "更严重了", "嗯嗯"):
        result = input_guards.classify_input(
            text, stage=sm.STAGE_2,
            pending_question=input_guards.PENDING_RETURN_CONFIRM)
        assert result.verdict == input_guards.VERDICT_PASS, (text, result.reason_code)


def test_return_confirm_whitelist_never_hides_a_medical_question():
    import minna.brain.state_machine as sm

    # fullmatch semantics: real content is never whitelisted by a substring —
    # the professional-grade refusal still fires with the marker threaded.
    for text in ("布洛芬一次吃多少毫克", "儿童退烧药剂量是多少"):
        result = input_guards.classify_input(
            text, stage=sm.STAGE_2,
            pending_question=input_guards.PENDING_RETURN_CONFIRM)
        assert result.verdict == input_guards.VERDICT_OUT_OF_SCOPE, (text, result.verdict)
    # A substantive status reply with a child word keeps its standing path
    # (parenting-subject wildcard) — it reaches the judgment, not a template.
    result = input_guards.classify_input(
        "孩子还是那样不肯睡", stage=sm.STAGE_2,
        pending_question=input_guards.PENDING_RETURN_CONFIRM)
    assert result.verdict == input_guards.VERDICT_PASS
    # The marker is scoped: on a normal discovery turn 「好的」 keeps its
    # standing low-info clarify (the whitelist only opens for the marker).
    result = input_guards.classify_input("好的", stage=sm.STAGE_2)
    assert result.verdict == input_guards.VERDICT_CLARIFY
    assert result.reason_code == "low_info_phrase"
