"""Tests for the OpenAI LLM plugin with a mocked OpenAI client.

The OpenAI TTS plugin tests were removed with the plugin itself in the
2026-11-20 vendor cleanup (pre-cleanup-20261120); keeping them here broke
`make test` at collection time."""
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pytest

from inference.core.types import PluginConfig
from inference.plugins.llm.openai_plugin import SENTENCE_ENDERS, OpenAILLMPlugin

# --- LLM Plugin Tests ---

class TestOpenAILLMPlugin:
    def test_name(self):
        assert OpenAILLMPlugin.name == "llm.openai"

    def test_sentence_enders(self):
        assert "." in SENTENCE_ENDERS
        assert "。" in SENTENCE_ENDERS
        assert "!" in SENTENCE_ENDERS

    @pytest.mark.asyncio
    async def test_initialize_openai_compatible_provider(self):
        plugin = OpenAILLMPlugin()
        config = PluginConfig(
            plugin_name="llm.atlas",
            params={
                "api_key": "test-key",
                "base_url": "https://api.atlascloud.ai/v1",
                "model": "deepseek-ai/deepseek-v4-flash",
            },
        )

        with patch("openai.AsyncOpenAI") as client:
            await plugin.initialize(config)

        client.assert_called_once_with(
            api_key="test-key",
            base_url="https://api.atlascloud.ai/v1",
        )
        assert plugin.model == "deepseek-ai/deepseek-v4-flash"

    @pytest.mark.asyncio
    async def test_generate_stream_with_mock(self):
        plugin = OpenAILLMPlugin()
        plugin.client = MagicMock()
        plugin.model = "gpt-4o"
        plugin.temperature = 0.7
        plugin.system_prompt = "You are helpful."

        # Mock streaming response. Real OpenAI SDK chunks carry no
        # ``minna_meta`` attribute at all, so pin it to None explicitly — a bare
        # MagicMock auto-creates one and would masquerade as a Minna meta frame.
        mock_chunk1 = MagicMock()
        mock_chunk1.minna_meta = None
        mock_chunk1.choices = [MagicMock()]
        mock_chunk1.choices[0].delta.content = "Hello"

        mock_chunk2 = MagicMock()
        mock_chunk2.minna_meta = None
        mock_chunk2.choices = [MagicMock()]
        mock_chunk2.choices[0].delta.content = " world."

        async def mock_stream():
            yield mock_chunk1
            yield mock_chunk2

        plugin.client.chat.completions.create = AsyncMock(return_value=mock_stream())

        messages = [{"role": "user", "content": "Hi"}]
        results = []
        async for chunk in plugin.generate_stream(messages):
            results.append(chunk)

        assert len(results) == 3  # 2 tokens + 1 final
        assert results[0].token == "Hello"
        assert results[0].is_sentence_end is False
        assert results[1].token == " world."
        assert results[1].is_sentence_end is True  # ends with "."
        assert results[2].is_final is True
        assert results[2].accumulated_text == "Hello world."

    @pytest.mark.asyncio
    async def test_system_prompt_prepended(self):
        plugin = OpenAILLMPlugin()
        plugin.client = MagicMock()
        plugin.system_prompt = "Be concise."

        async def empty_stream():
            return
            yield  # make it an async generator

        plugin.client.chat.completions.create = AsyncMock(return_value=empty_stream())

        messages = [{"role": "user", "content": "Hi"}]
        async for _ in plugin.generate_stream(messages):
            pass

        call_args = plugin.client.chat.completions.create.call_args
        sent_messages = call_args.kwargs["messages"]
        assert sent_messages[0]["role"] == "system"
        assert sent_messages[0]["content"] == "Be concise."

    def test_formats_image_messages_for_chat_completions(self):
        message = OpenAILLMPlugin._format_message({
            "role": "user",
            "content": "What is visible?",
            "images": [
                {
                    "data": b"\xff\xd8\xff",
                    "mime_type": "image/jpeg",
                }
            ],
        })

        assert message["role"] == "user"
        assert message["content"][0] == {"type": "text", "text": "What is visible?"}
        assert message["content"][1]["type"] == "image_url"
        assert message["content"][1]["image_url"]["url"] == "data:image/jpeg;base64,/9j/"

    @pytest.mark.asyncio
    async def test_shutdown(self):
        plugin = OpenAILLMPlugin()
        plugin.client = MagicMock()
        await plugin.shutdown()
        assert plugin.client is None


