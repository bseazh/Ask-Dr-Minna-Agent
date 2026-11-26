from __future__ import annotations

import json
import re
from dataclasses import dataclass

import httpx

from app.core.config import Settings

ADVICE_PATTERNS = (
    r"\byou should\b",
    r"\byou need to\b",
    r"\btry (?:to|using|doing)\b",
    r"\bstart by\b",
    r"\bmake sure\b",
    r"\bthe best (?:way|thing)\b",
    r"\bi recommend\b",
    r"你应该",
    r"你需要",
    r"建议你",
    r"你可以尝试",
    r"最好的办法",
    r"你不妨",
    r"试下",
    r"你试吓",
    r"你最好係",
)

LANGUAGE_NAMES = {"en": "English", "zh": "Mandarin Chinese", "yue": "Cantonese"}

FALLBACK_FIRST = {
    "en": (
        "Thank you for sharing that. What part of this situation feels most "
        "difficult right now?"
    ),
    "zh": "谢谢你跟我说这些。你觉得现在最难受的是哪一个部分？",
    "yue": "多谢你话俾我知。你觉得而家最难受嘅系边一部分？",
}
FALLBACK_READY = {
    "en": (
        "I can hear how much this has been on your mind. I have enough context "
        "to look for one of {doctor}’s videos that may fit."
    ),
    "zh": "我听得出这件事一直放在你心上。我已经有足够的背景，去找一段{doctor}的视频看看是否合适。",
    "yue": "我知呢件事一直放喺你心度。我已经有足够背景，去搵段{doctor}嘅视频睇下啱唔啱。",
}


@dataclass(frozen=True, slots=True)
class EmpathyResult:
    text: str
    ready: bool
    search_query: str = ""
    provider_used: bool = False
    provider_fallback: bool = False


def _question_marks(text: str) -> int:
    return text.count("?") + text.count("？")


class EmpathyService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def respond(
        self,
        message: str,
        history: list[dict[str, str]],
        language: str = "en",
    ) -> EmpathyResult:
        if not self.settings.llm_api_key:
            return self._fallback(message, history, language)
        try:
            return await self._provider_response(message, history, language)
        except (httpx.HTTPError, KeyError, TypeError, ValueError, json.JSONDecodeError):
            fallback = self._fallback(message, history, language)
            return EmpathyResult(
                fallback.text,
                fallback.ready,
                fallback.search_query,
                provider_used=True,
                provider_fallback=True,
            )

    def _fallback(
        self,
        message: str,
        history: list[dict[str, str]],
        language: str,
    ) -> EmpathyResult:
        language = language if language in FALLBACK_FIRST else "en"
        prior_user_turns = sum(item.get("role") == "user" for item in history)
        context = " ".join(
            item.get("content", "")
            for item in (*history, {"role": "user", "content": message})
            if item.get("role") == "user"
        ).strip()
        if prior_user_turns == 0:
            return EmpathyResult(FALLBACK_FIRST[language], False)
        return EmpathyResult(
            FALLBACK_READY[language].format(doctor=self.settings.doctor_name),
            True,
            context,
        )

    async def _provider_response(
        self,
        message: str,
        history: list[dict[str, str]],
        language: str,
    ) -> EmpathyResult:
        language = language if language in LANGUAGE_NAMES else "en"
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "continue_empathy",
                    "description": (
                        "Acknowledge the parent's experience and ask exactly one concise clarifying "
                        "question because more context is needed."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {"response": {"type": "string"}},
                        "required": ["response"],
                        "additionalProperties": False,
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "context_ready",
                    "description": (
                        "Use when the concern, situation and main difficulty are clear enough to "
                        "search an approved video."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "response": {"type": "string"},
                            "search_query": {"type": "string"},
                        },
                        "required": ["response", "search_query"],
                        "additionalProperties": False,
                    },
                },
            },
        ]
        messages = [
            {
                "role": "system",
                "content": (
                    f"You are the text receptionist for {self.settings.doctor_name}'s parenting video "
                    "library. Select exactly one function. Be warm and concise. You may acknowledge "
                    "feelings and ask one clarifying question. Do not give parenting advice, "
                    "techniques, action steps, diagnosis, treatment, reassurance about outcomes, or "
                    "answer the concern. The approved video will carry all substantive guidance. Use "
                    "context_ready once the parenting concern, situation and main difficulty are "
                    "clear. The search query must be a standalone description of what kind of "
                    "approved video would fit. Omit names, contact information and other identifying "
                    f"details. Always reply in {LANGUAGE_NAMES[language]}."
                ),
            },
            *history[-6:],
            {"role": "user", "content": message},
        ]
        payload = {
            "model": self.settings.llm_model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "required",
            **self.settings.llm_thinking_body,
            "temperature": 0.2,
            "max_tokens": 180,
            "stream": False,
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{self.settings.llm_base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {self.settings.llm_api_key}"},
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

        tool_calls = data["choices"][0]["message"].get("tool_calls") or []
        if len(tool_calls) != 1:
            raise ValueError("Empathy step must select exactly one tool")
        function = tool_calls[0]["function"]
        arguments = json.loads(function.get("arguments") or "{}")
        text = " ".join(str(arguments.get("response") or "").split()).strip()
        if not text or len(text) > 420 or any(
            re.search(pattern, text.lower()) for pattern in ADVICE_PATTERNS
        ):
            raise ValueError("Empathy response exceeded the allowed scope")
        if function.get("name") == "continue_empathy":
            if _question_marks(text) != 1:
                raise ValueError("Clarification must contain one question")
            return EmpathyResult(text, False, provider_used=True)
        if function.get("name") != "context_ready":
            raise ValueError("Unsupported empathy tool")
        search_query = " ".join(str(arguments.get("search_query") or "").split()).strip()
        if not search_query or len(search_query) > 500:
            raise ValueError("Missing search query")
        return EmpathyResult(text, True, search_query, provider_used=True)
