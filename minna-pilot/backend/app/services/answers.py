from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx

from app.core.config import Settings
from app.models import ContentItem, VideoItem
from app.services.rag import RetrievedItem
from app.services.safety import SafetyService

SENTENCE_BOUNDARY = re.compile(
    r"(?<!\bDr\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bMrs\.)(?<=[.!?])\s+"
)


def split_sentences(text: str) -> list[str]:
    return [part.strip() for part in SENTENCE_BOUNDARY.split(text.strip()) if part.strip()]


@dataclass(frozen=True, slots=True)
class ComposedAnswer:
    text: str
    source_ids: tuple[str, ...]
    provider_used: bool = False
    provider_fallback: bool = False


class AnswerService:
    def __init__(self, settings: Settings, safety: SafetyService) -> None:
        self.settings = settings
        self.safety = safety

    async def compose(
        self,
        question: str,
        retrieved: list[RetrievedItem],
        history: list[dict[str, str]],
        language: str = "en",
    ) -> ComposedAnswer:
        if not retrieved:
            return ComposedAnswer(self.safety.insufficient_guidance_response(language), ())
        if self.settings.llm_api_key:
            try:
                return await self._compose_with_provider(question, retrieved, history, language)
            except httpx.HTTPError:
                fallback = self._compose_mock(retrieved[0])
                return ComposedAnswer(
                    fallback,
                    (retrieved[0].item.id,),
                    provider_used=True,
                    provider_fallback=True,
                )
            except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                return ComposedAnswer(
                    self.safety.insufficient_guidance_response(language),
                    (),
                    provider_used=True,
                )
        return ComposedAnswer(
            self._compose_mock(retrieved[0]),
            (retrieved[0].item.id,),
        )

    def approved_sentences(self, answer: str) -> list[str]:
        sentences = split_sentences(answer)[:3]
        return [sentence for sentence in sentences if self.safety.sentence_is_safe(sentence)]

    def _compose_mock(self, retrieved: RetrievedItem) -> str:
        guidance = self._approved_guidance(retrieved.item)
        guidance_sentences = split_sentences(guidance)
        first = "It sounds as though this has been tiring for both you and your child."
        practical = guidance_sentences[0] if guidance_sentences else guidance
        return f"{first} {practical}"

    @staticmethod
    def _approved_guidance(item: ContentItem | VideoItem) -> str:
        return item.summary if isinstance(item, VideoItem) else item.guidance

    async def _compose_with_provider(
        self,
        question: str,
        retrieved: list[RetrievedItem],
        history: list[dict[str, str]],
        language: str = "en",
    ) -> ComposedAnswer:
        approved_ids = {result.item.id for result in retrieved}
        context = "\n\n".join(
            (
                f"SOURCE_ID: {result.item.id}\n"
                f"Title: {result.item.title}\n"
                f"When to use: {result.item.when_to_use}\n"
                f"Approved guidance: {self._approved_guidance(result.item)}\n"
                f"Limitations: {result.item.limitations}"
            )
            for result in retrieved
        )
        system = (
            f"You are preparing a short spoken answer for {self.settings.doctor_name}'s controlled "
            "parenting demo. Select exactly one function. Use deliver_grounded_answer only when the "
            "approved material directly addresses the latest question. Every advice claim must be "
            "supported by the selected source IDs. Otherwise select report_insufficient_knowledge. "
            "Never use general model knowledge, diagnose, prescribe, guarantee an outcome, or claim "
            "to replace a professional. A grounded answer must contain one to three short "
            "conversational sentences: briefly acknowledge the parent, then offer one practical "
            "next step. Always reply in the parent's language."
        )
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "deliver_grounded_answer",
                    "description": "Return an answer supported only by the supplied approved sources.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "source_ids": {
                                "type": "array",
                                "items": {"type": "string"},
                                "minItems": 1,
                            },
                            "answer": {"type": "string"},
                        },
                        "required": ["source_ids", "answer"],
                        "additionalProperties": False,
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "report_insufficient_knowledge",
                    "description": (
                        "Use when the supplied sources do not directly answer the latest question."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {"reason": {"type": "string"}},
                        "required": ["reason"],
                        "additionalProperties": False,
                    },
                },
            },
        ]
        messages = [
            {"role": "system", "content": system + "\n\nAPPROVED MATERIAL\n" + context},
            *history[-4:],
            {"role": "user", "content": f"Parent language: {language}. Question: {question}"},
        ]
        payload = {
            "model": self.settings.llm_model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "required",
            **self.settings.llm_thinking_body,
            "temperature": 0.2,
            "max_tokens": 220,
            "stream": False,
        }
        async with httpx.AsyncClient(timeout=12.0) as client:
            response = await client.post(
                f"{self.settings.llm_base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {self.settings.llm_api_key}"},
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

        tool_calls = data["choices"][0]["message"].get("tool_calls") or []
        if len(tool_calls) != 1:
            raise ValueError("Grounding step must select exactly one tool")
        function = tool_calls[0]["function"]
        arguments = json.loads(function.get("arguments") or "{}")
        if function.get("name") == "report_insufficient_knowledge":
            return ComposedAnswer(
                self.safety.insufficient_guidance_response(), (), provider_used=True
            )
        if function.get("name") != "deliver_grounded_answer":
            raise ValueError("Unsupported answer tool")

        source_ids = tuple(dict.fromkeys(arguments.get("source_ids") or []))
        answer = " ".join(str(arguments.get("answer") or "").split()).strip()
        if not answer or not source_ids or any(source_id not in approved_ids for source_id in source_ids):
            raise ValueError("Grounded answer referenced invalid approved sources")
        return ComposedAnswer(answer, source_ids, provider_used=True)

    async def openai_sse(self, answer: str, *, model: str) -> AsyncIterator[str]:
        chunk_id = "chatcmpl-controlled-demo"
        approved = self.approved_sentences(answer)
        if not approved:
            approved = [
                "I cannot provide that answer safely. Please seek support from an appropriate qualified professional."
            ]
        for sentence in approved:
            payload = {
                "id": chunk_id,
                "object": "chat.completion.chunk",
                "model": model,
                "choices": [
                    {"index": 0, "delta": {"content": sentence + " "}, "finish_reason": None}
                ],
            }
            yield f"data: {json.dumps(payload)}\n\n"
        final = {
            "id": chunk_id,
            "object": "chat.completion.chunk",
            "model": model,
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
        }
        yield f"data: {json.dumps(final)}\n\n"
        yield "data: [DONE]\n\n"
