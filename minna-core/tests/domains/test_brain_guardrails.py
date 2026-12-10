"""Standalone tests for brain guardrails and privacy-safe latency logging."""
from __future__ import annotations

import json
import os

from fastapi.testclient import TestClient

from minna.brain import app as brain_mod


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
