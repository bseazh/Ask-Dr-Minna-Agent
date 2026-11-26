from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Literal

import httpx

from app.core.config import Settings

Intent = Literal["ignore", "social", "clarify", "off_topic", "parenting"]

PARENTING_TERMS = {
    "baby",
    "bedtime",
    "behaviour",
    "behavior",
    "child",
    "children",
    "daughter",
    "family",
    "homework",
    "kid",
    "kids",
    "parent",
    "parenting",
    "school",
    "sleep",
    "son",
    "tantrum",
    "teen",
    "teenager",
}

SOCIAL_PATTERNS = (
    r"^(?:hi|hello|hey|good (?:morning|afternoon|evening))[.!? ]*$",
    r"\bwhat(?:'s| is) your name\b",
    r"\bwho are you\b",
    r"\bwhat can you help me with\b",
    r"\bhow can you help\b",
    r"\btell me about yourself\b",
)

REFERENTIAL_PATTERNS = (
    r"\bwhat (?:should|can|could) i (?:do|try)\b",
    r"\bwhat (?:should|can|could) we (?:do|try)\b",
    r"\bwhat about (?:that|this)\b",
    r"\bhow (?:should|can|could) i handle (?:that|this|it)\b",
)


@dataclass(frozen=True, slots=True)
class RouteDecision:
    intent: Intent
    search_query: str = ""
    provider_used: bool = False
    provider_fallback: bool = False


class IntentRouter:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def route(self, question: str, history: list[dict[str, str]]) -> RouteDecision:
        if not self.settings.llm_api_key or not self.settings.intent_router_enabled:
            return self._local_route(question, history)
        try:
            return await self._provider_route(question, history)
        except (httpx.HTTPError, KeyError, TypeError, ValueError, json.JSONDecodeError):
            # A router outage must never authorize an ungrounded answer. The local
            # fallback either uses a fixed response or forces approved retrieval.
            fallback = self._local_route(question, history)
            return RouteDecision(
                fallback.intent,
                fallback.search_query,
                provider_used=False,
                provider_fallback=True,
            )

    def _local_route(self, question: str, history: list[dict[str, str]]) -> RouteDecision:
        clean = " ".join(question.split()).strip()
        lower = clean.lower()
        if any(re.search(pattern, lower) for pattern in SOCIAL_PATTERNS):
            return RouteDecision("social")

        words = set(re.findall(r"[a-z']+", lower))
        previous_user = next(
            (
                message["content"]
                for message in reversed(history)
                if message.get("role") == "user" and message.get("content", "").strip()
            ),
            "",
        )
        if any(re.search(pattern, lower) for pattern in REFERENTIAL_PATTERNS) and previous_user:
            return RouteDecision("parenting", f"{previous_user} {clean}".strip())
        if words.intersection(PARENTING_TERMS):
            return RouteDecision("parenting", clean)
        if clean.endswith("?"):
            return RouteDecision("off_topic")
        if len(words) < 4:
            return RouteDecision("clarify")
        return RouteDecision("ignore")

    async def _provider_route(
        self, question: str, history: list[dict[str, str]]
    ) -> RouteDecision:
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "search_approved_knowledge",
                    "description": (
                        "Choose this for a clear parenting, child development, family routine, "
                        "learning, behaviour, sleep, or emotional wellbeing question."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": (
                                    "A standalone English search query resolving references from "
                                    "the recent valid conversation."
                                ),
                            }
                        },
                        "required": ["query"],
                        "additionalProperties": False,
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "respond_without_knowledge",
                    "description": (
                        "Choose this only when no parenting knowledge search should run: greetings, "
                        "identity questions, unclear fragments, unrelated requests, lyrics, ambient "
                        "speech, or content with no clear request."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "intent": {
                                "type": "string",
                                "enum": ["ignore", "social", "clarify", "off_topic"],
                            }
                        },
                        "required": ["intent"],
                        "additionalProperties": False,
                    },
                },
            },
        ]
        messages = [
            {
                "role": "system",
                "content": (
                    "Route the latest user turn for a controlled parenting demo. Do not answer it. "
                    "Select exactly one function. Treat song lyrics, television audio, incomplete "
                    "background fragments, and content with no request as ignore. A parenting advice "
                    "request must use search_approved_knowledge."
                ),
            },
            *history[-4:],
            {"role": "user", "content": question},
        ]
        payload = {
            "model": self.settings.llm_model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "required",
            "thinking": {"type": "disabled"},
            "temperature": 0,
            "max_tokens": 120,
            "stream": False,
        }
        async with httpx.AsyncClient(timeout=8.0) as client:
            response = await client.post(
                f"{self.settings.llm_base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {self.settings.llm_api_key}"},
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

        tool_calls = data["choices"][0]["message"].get("tool_calls") or []
        if len(tool_calls) != 1:
            raise ValueError("Intent router must select exactly one tool")
        function = tool_calls[0]["function"]
        arguments = json.loads(function.get("arguments") or "{}")
        if function.get("name") == "search_approved_knowledge":
            query = " ".join(str(arguments.get("query") or "").split()).strip()
            if not query:
                raise ValueError("Knowledge search requires a query")
            return RouteDecision("parenting", query[:1200], provider_used=True)
        if function.get("name") == "respond_without_knowledge":
            intent = arguments.get("intent")
            if intent not in {"ignore", "social", "clarify", "off_topic"}:
                raise ValueError("Unsupported router intent")
            return RouteDecision(intent, provider_used=True)
        raise ValueError("Unsupported intent tool")

    @staticmethod
    def fixed_response(intent: Intent) -> str:
        responses = {
            "social": (
                "I’m Dr. Chau’s parenting education assistant. "
                "Tell me about one specific parenting situation you would like to think through."
            ),
            "clarify": (
                "Could you tell me a little more about what your child is doing and when it happens?"
            ),
            "off_topic": (
                "I can only help with parenting situations in this conversation. "
                "Please ask me about one specific moment involving your child."
            ),
            "ignore": "",
            "parenting": "",
        }
        return responses[intent]
