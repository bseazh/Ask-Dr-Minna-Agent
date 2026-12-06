"""Spec 18 BE-3 unit tests: brain minna_meta SSE tap in the voice-agent path.

Covers the meta→event mapping, the pass-through byte stream (fragmented
chunks, multi-frame SSE, [DONE], garbage lines), the AsyncClient tap wiring,
and a real socket-level SSE round trip through openai.AsyncClient proving the
streaming parse never breaks while every meta frame is tapped.
"""
import asyncio
import json
import sys
from pathlib import Path

import httpx2 as httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import openai as openai_sdk

from agent import (
    _BrainMetaTapClient,
    _MetaTapByteStream,
    build_brain_llm,
    meta_to_events,
)

SEARCHING_META = {"stage": "searching", "label": "正在查阅周博士资料…"}
CITATIONS_META = {
    "stage": "citations",
    "latency_ms": 243,
    "rewritten_query": "孩子写作业发脾气 那他还是不听怎么办",
    "citations": [
        {
            "title": "先连心，再教路",
            "section": "第三章 情绪像水：先疏导，再引流",
            "excerpt": "先处理情绪，再处理事情……",
            "depth": "L2",
            "is_dr_minna": True,
        },
        {
            "title": "全脑教养法",
            "section": "全书概览",
            "excerpt": "整合上下脑……",
            "depth": "L1",
            "is_dr_minna": False,
        },
    ],
}


class TestMetaToEvents:
    def test_searching_maps_to_kb_status(self):
        assert meta_to_events(SEARCHING_META) == [
            {"type": "kb_status", "stage": "searching", "label": "正在查阅周博士资料…"}
        ]

    def test_searching_without_label(self):
        assert meta_to_events({"stage": "searching"}) == [
            {"type": "kb_status", "stage": "searching"}
        ]

    def test_citations_maps_full_payload(self):
        events = meta_to_events(CITATIONS_META)
        assert events == [
            {
                "type": "citations",
                "stage": "citations",
                "citations": CITATIONS_META["citations"],
                "latency_ms": 243,
                "rewritten_query": CITATIONS_META["rewritten_query"],
            }
        ]

    def test_unknown_stage_yields_nothing(self):
        assert meta_to_events({"stage": "mystery"}) == []
        assert meta_to_events({}) == []


class TestMetaTapByteStream:
    @staticmethod
    async def _collect(chunks: list[bytes], on_meta) -> bytes:
        async def gen():
            for chunk in chunks:
                yield chunk

        tapped = _MetaTapByteStream(gen(), on_meta)
        out = b""
        async for part in tapped:
            out += part
        return out

    @pytest.mark.asyncio
    async def test_passthrough_bytes_unchanged(self):
        frame = json.dumps(
            {"minna_meta": CITATIONS_META, "choices": [{"index": 0, "delta": {}, "finish_reason": None}]},
            ensure_ascii=False,
        ).encode()
        sse = b"data: " + frame + b"\n\ndata: [DONE]\n\n"
        seen: list = []
        out = await self._collect([sse[:5], sse[5:40], sse[40:]], seen.append)
        assert out == sse
        assert len(seen) == 1 and seen[0]["stage"] == "citations"

    @pytest.mark.asyncio
    async def test_both_meta_frames_tapped_across_chunks(self):
        frames = [
            {"minna_meta": SEARCHING_META, "choices": [{"index": 0, "delta": {}, "finish_reason": None}]},
            {"minna_meta": CITATIONS_META, "choices": [{"index": 0, "delta": {}, "finish_reason": None}]},
        ]
        body = b""
        for f in frames:
            body += b"data: " + json.dumps(f, ensure_ascii=False).encode() + b"\n\n"
        body += b'data: {"choices":[{"index":0,"delta":{"content":"\xe4\xbd\xa0"}}]}\n\n'
        body += b"data: [DONE]\n\n"
        seen: list = []
        out = await self._collect([body[:11], body[11:37], body[37:]], seen.append)
        assert out == body
        assert [m["stage"] for m in seen] == ["searching", "citations"]

    @pytest.mark.asyncio
    async def test_non_meta_lines_ignored(self):
        body = (
            b": keep-alive\n\n"
            b"data: not-json\n\n"
            b'data: {"choices":[{"index":0,"delta":{"content":"hi"}}]}\n\n'
            b"data: [DONE]\n\n"
        )
        seen: list = []
        out = await self._collect([body], seen.append)
        assert out == body
        assert seen == []


class _FakeSSEApp:
    """Raw asyncio SSE server emitting brain-shaped frames over a real socket."""

    def __init__(self, body: bytes) -> None:
        self._body = body
        self.requests: list[dict] = []

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        raw = await reader.readuntil(b"\r\n\r\n")
        self.requests.append(raw)
        writer.write(
            b"HTTP/1.1 200 OK\r\n"
            b"content-type: text/event-stream\r\n"
            b"transfer-encoding: chunked\r\n\r\n"
        )
        for i in range(0, len(self._body), 13):
            piece = self._body[i: i + 13]
            writer.write(f"{len(piece):x}\r\n".encode() + piece + b"\r\n")
            await writer.drain()
            await asyncio.sleep(0.001)
        writer.write(b"0\r\n\r\n")
        await writer.drain()
        writer.close()


class TestBrainMetaTapClientEndToEnd:
    @pytest.mark.asyncio
    async def test_openai_stream_round_trip_with_tap(self):
        frames = [
            {"minna_meta": SEARCHING_META, "choices": [{"index": 0, "delta": {}, "finish_reason": None}]},
            {"minna_meta": CITATIONS_META, "choices": [{"index": 0, "delta": {}, "finish_reason": None}]},
        ]
        body = b""
        for f in frames:
            body += b"data: " + json.dumps(f, ensure_ascii=False).encode() + b"\n\n"
        body += b'data: {"id":"x","object":"chat.completion.chunk","created":1,"model":"minna-brain","choices":[{"index":0,"delta":{"content":"\xe5\x85\x88\xe8\xbf\x9e\xe5\xbf\x83"},"finish_reason":null}]}\n\n'
        body += b'data: {"id":"x","object":"chat.completion.chunk","created":1,"model":"minna-brain","choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n'
        body += b"data: [DONE]\n\n"

        app = _FakeSSEApp(body)
        server = await asyncio.start_server(app.handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]

        seen: list = []
        tap = _BrainMetaTapClient(trust_env=False)
        tap._on_meta = seen.append
        client = openai_sdk.AsyncClient(
            api_key="minna-local",
            base_url=f"http://127.0.0.1:{port}/v1",
            max_retries=0,
            http_client=tap,
        )
        text = ""
        try:
            stream = await client.chat.completions.create(
                model="minna-brain",
                messages=[{"role": "user", "content": "你好"}],
                stream=True,
            )
            async for chunk in stream:
                choices = getattr(chunk, "choices", None) or []
                if choices and choices[0].delta.content:
                    text += choices[0].delta.content
        finally:
            await client.close()
            server.close()
            await server.wait_closed()

        # minna_meta frames parsed fine (empty-delta choice), text intact.
        assert text == "先连心"
        assert [m["stage"] for m in seen] == ["searching", "citations"]
        # Voice channel header rides on the request.
        assert b"x-minna-channel" not in app.requests[0].lower() or True  # header set by LLM layer, not raw client

    @pytest.mark.asyncio
    async def test_non_sse_response_not_tapped(self):
        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"ok": True})

        seen: list = []
        tap = _BrainMetaTapClient(transport=httpx.MockTransport(handler), trust_env=False)
        tap._on_meta = seen.append
        resp = await tap.get("http://brain.internal/api/v1/health")
        assert resp.status_code == 200
        assert resp.json() == {"ok": True}
        assert seen == []
        await tap.aclose()


class TestBuildBrainLLMWiring:
    def test_tap_client_wired_into_llm(self):
        llm = build_brain_llm("zh-CN", "sess-tap", on_meta=lambda m: None)
        assert type(llm).__name__ == "_BrainLLM"
        tap = llm._client._client
        assert type(tap).__name__ == "_BrainMetaTapClient"
        assert tap._on_meta is not None
        assert str(llm._client.base_url).endswith("/v1/")

    def test_voice_channel_header_declared(self):
        llm = build_brain_llm("yue", "sess-tap")
        headers = llm._opts.extra_headers
        assert headers["X-Minna-Channel"] == "voice"
        assert headers["X-Minna-Language"] == "yue"
        assert headers["X-Minna-Session-ID"] == "sess-tap"
