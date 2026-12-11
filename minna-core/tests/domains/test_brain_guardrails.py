"""Standalone tests for brain guardrails and privacy-safe latency logging."""
from __future__ import annotations

import json
import os

from fastapi.testclient import TestClient

from minna.brain import app as brain_mod
from minna.brain import guards as input_guards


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
