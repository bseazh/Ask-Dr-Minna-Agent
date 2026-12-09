import base64
import json
import os
from typing import AsyncIterator

from inference.core.types import LLMResponseChunk, PluginConfig
from inference.plugins.llm.base import LLMPlugin

SENTENCE_ENDERS = {"。", "！", "？", ".", "!", "?", "；", ";", "\n"}


class OpenAILLMPlugin(LLMPlugin):
    name = "llm.openai"
    supports_images = True

    def __init__(self) -> None:
        self.client = None
        self.model = "gpt-4o"
        self.temperature = 0.7
        self.system_prompt = ""
        self.extra_body: dict = {}

    async def initialize(self, config: PluginConfig) -> None:
        from openai import AsyncOpenAI

        env_base_url = (
            os.environ.get("OPENAI_BASE_URL")
            if config.plugin_name == "llm.openai"
            else ""
        )
        base_url = env_base_url or config.params.get("base_url")
        client_kwargs = {"api_key": config.params.get("api_key")}
        if base_url:
            client_kwargs["base_url"] = base_url
        self.client = AsyncOpenAI(**client_kwargs)
        self.model = config.params.get("model", "gpt-4o")
        self.temperature = float(config.params.get("temperature", 0.7))
        self.system_prompt = config.params.get("system_prompt", "")
        extra_body = config.params.get("extra_body", {})
        self.extra_body = extra_body if isinstance(extra_body, dict) else {}

    @staticmethod
    def _format_message(message: dict) -> dict:
        images = message.get("images") or []
        content = message.get("content", "")
        if not images:
            return {"role": message["role"], "content": content}

        parts = []
        if content:
            parts.append({"type": "text", "text": content})
        for image in images:
            raw = image.get("data", b"")
            if isinstance(raw, str):
                encoded = raw
            else:
                encoded = base64.b64encode(raw).decode("ascii")
            mime_type = image.get("mime_type") or "image/jpeg"
            parts.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime_type};base64,{encoded}"},
                }
            )
        return {"role": message["role"], "content": parts}

    async def generate_stream(
        self, messages: list[dict], language: str = "", session_id: str = ""
    ) -> AsyncIterator[LLMResponseChunk]:
        full_messages = [self._format_message(message) for message in messages]
        has_system_message = any(message.get("role") == "system" for message in full_messages)
        if self.system_prompt and not has_system_message:
            full_messages = [{"role": "system", "content": self.system_prompt}] + full_messages

        accumulated = ""
        create_kwargs = {
            "model": self.model,
            "messages": full_messages,
            "temperature": self.temperature,
            "stream": True,
        }
        extra_body = dict(self.extra_body) if self.extra_body else {}
        extra_headers: dict = {}
        if language:
            # Spec 17 BE-2: the Minna Brain pins the trilingual reply standard
            # on both the X-Minna-Language header and the body field.
            language = language.strip()
            extra_headers["X-Minna-Language"] = language
            extra_body.setdefault("language", language)
        session_id = (session_id or "").strip()
        if session_id:
            # Spec 19: the Brain keys its dialogue state on this header. Without
            # it every standard-pipeline call of the same hour shares one state.
            extra_headers["X-Minna-Session-ID"] = session_id
        if extra_body:
            create_kwargs["extra_body"] = extra_body
        if extra_headers:
            create_kwargs["extra_headers"] = extra_headers
        stream = await self.client.chat.completions.create(**create_kwargs)
        async for chunk in stream:
            # Spec 18 BE-3: the Minna Brain interleaves `minna_meta` frames
            # (stage=searching / stage=citations) with the OpenAI chunks. They
            # arrive as benign no-content choices (empty delta), so they must
            # never be treated as reply text: forward the serialized meta as a
            # metadata-only chunk and keep accumulating nothing.
            meta = getattr(chunk, "minna_meta", None)
            if meta is None:
                extra = getattr(chunk, "model_extra", None)
                if isinstance(extra, dict):
                    meta = extra.get("minna_meta")
            choices = getattr(chunk, "choices", None) or []
            if meta is not None:
                yield LLMResponseChunk(
                    token="",
                    accumulated_text=accumulated,
                    is_sentence_end=False,
                    is_final=False,
                    metadata_json=json.dumps(meta, ensure_ascii=False),
                )
                continue
            if choices and choices[0].delta.content:
                token = choices[0].delta.content
                accumulated += token
                is_sentence_end = any(token.endswith(p) for p in SENTENCE_ENDERS)
                yield LLMResponseChunk(
                    token=token,
                    accumulated_text=accumulated,
                    is_sentence_end=is_sentence_end,
                    is_final=False,
                )

        yield LLMResponseChunk(
            token="",
            accumulated_text=accumulated,
            is_sentence_end=True,
            is_final=True,
        )

    async def shutdown(self) -> None:
        self.client = None
