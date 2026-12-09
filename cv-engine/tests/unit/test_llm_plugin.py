import pytest

from inference.plugins.llm.openai_plugin import OpenAILLMPlugin


class _EmptyStream:
    def __aiter__(self):
        return self

    async def __anext__(self):
        raise StopAsyncIteration


class _FakeCompletions:
    def __init__(self):
        self.kwargs = None

    async def create(self, **kwargs):
        self.kwargs = kwargs
        return _EmptyStream()


class _FakeChat:
    def __init__(self):
        self.completions = _FakeCompletions()


class _FakeClient:
    def __init__(self):
        self.chat = _FakeChat()


@pytest.mark.asyncio
async def test_openai_plugin_does_not_prepend_default_when_system_message_exists():
    plugin = OpenAILLMPlugin()
    plugin.client = _FakeClient()
    plugin.system_prompt = "plugin default"

    chunks = [
        chunk
        async for chunk in plugin.generate_stream(
            [
                {"role": "system", "content": "request system"},
                {"role": "user", "content": "hello"},
            ]
        )
    ]

    assert chunks[-1].is_final is True
    messages = plugin.client.chat.completions.kwargs["messages"]
    assert [message["content"] for message in messages if message["role"] == "system"] == [
        "request system"
    ]


@pytest.mark.asyncio
async def test_openai_plugin_forwards_session_id_as_minna_header():
    plugin = OpenAILLMPlugin()
    plugin.client = _FakeClient()

    async for _ in plugin.generate_stream(
        [{"role": "user", "content": "hello"}], "yue", "0b1c2d3e-4f50-4a6b-8c7d-9e0f1a2b3c4d"
    ):
        pass

    headers = plugin.client.chat.completions.kwargs["extra_headers"]
    assert headers["X-Minna-Session-ID"] == "0b1c2d3e-4f50-4a6b-8c7d-9e0f1a2b3c4d"
    assert headers["X-Minna-Language"] == "yue"


@pytest.mark.asyncio
async def test_openai_plugin_omits_minna_session_header_without_session_id():
    plugin = OpenAILLMPlugin()
    plugin.client = _FakeClient()

    async for _ in plugin.generate_stream([{"role": "user", "content": "hello"}], "zh", "   "):
        pass

    headers = plugin.client.chat.completions.kwargs["extra_headers"]
    assert "X-Minna-Session-ID" not in headers
    assert headers["X-Minna-Language"] == "zh"
