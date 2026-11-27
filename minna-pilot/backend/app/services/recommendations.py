from __future__ import annotations

import json
import re
from dataclasses import dataclass

import httpx

from app.core.config import Settings
from app.models import VideoItem
from app.services.rag import RetrievalIndex, RetrievedItem

HANDOFF_TEXT = {
    "en": "This video may help you.",
    "zh": "这段视频也许能帮到你。",
    "yue": "呢段视频或者帮到你。",
}
HANDOFF_FALLBACK_ACKNOWLEDGEMENT = {
    "en": "Thank you for sharing what has been happening.",
    "zh": "谢谢你告诉我现在的情况。",
    "yue": "多谢你话俾我听而家嘅情况。",
}
NO_MATCH_TEXT = {
    "en": (
        "That’s a great question, let me add it to the list so you can find "
        "the answers later."
    ),
    "zh": "这个问题很好，我先把它记下来，方便你之后找到答案。",
    "yue": "呢条问题好好，我帮你记低，等你之后揾到答案。",
}

def handoff_text(language: str) -> str:
    return HANDOFF_TEXT.get(language, HANDOFF_TEXT["en"])

def no_match_text(language: str) -> str:
    return NO_MATCH_TEXT.get(language, NO_MATCH_TEXT["en"])

def fallback_acknowledgement(language: str) -> str:
    return HANDOFF_FALLBACK_ACKNOWLEDGEMENT.get(
        language, HANDOFF_FALLBACK_ACKNOWLEDGEMENT["en"]
    )

HANDOFF_PROHIBITED_PATTERNS = (
    r"\byou should\b",
    r"\byou (?:must|need to|could|can)\b",
    r"\byour child (?:must|needs to|could|can)\b",
    r"\byour child (?:is|has|seems|appears)\b",
    r"\btry\b",
    r"\bconsider\b",
    r"\bmake sure\b",
    r"\brecommend\w*\b",
    r"\bdiagnos\w*\b",
    r"\btreat(?:ment|ing)?\b",
    r"\btherap\w*\b",
    r"\bmedication\b",
    r"\bbecause\b",
    r"\bcaus(?:e|ed|es|ing)\b",
    r"\bemergency\b",
    r"\b(?:adhd|anxiety|anxious|autis\w*|depress\w*|disorder|trauma\w*)\b",
    r"\bnormal\b",
    r"你(?:们)?(?:应该|需要|可以|要|试|考虑)",
    r"你嘅小朋友(?:要|需要|可以|试)",
    r"试下|考虑下|记住要",
    r"建议|诊断|治疗|药物|心理",
    r"因为|所以导致|成因",
    r"紧急|急救",
    r"(?:过度活跃|焦虑|抑郁|自闭|创伤|障碍)",
    r"正常",
)
PRIVATE_DETAIL_PATTERNS = (
    r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
    r"https?://\S+|www\.\S+",
    r"(?<!\w)(?:\+?\d[\d ()-]{6,}\d)(?!\w)",
)

LATIN_WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")
CJK_CHAR = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


@dataclass(frozen=True, slots=True)
class RecommendationResult:
    video: VideoItem | None
    candidates: tuple[RetrievedItem, ...] = ()
    provider_used: bool = False
    provider_fallback: bool = False
    handoff_text: str = ""
    handoff_contextual: bool = False


@dataclass(frozen=True, slots=True)
class ProviderSelection:
    video: VideoItem | None
    acknowledgement: str = ""


def _redact_private_details(text: str) -> str:
    clean = " ".join(text.split()).strip()
    for pattern in PRIVATE_DETAIL_PATTERNS:
        clean = re.sub(pattern, "[private detail]", clean, flags=re.IGNORECASE)
    return clean[:1000]


def _speech_units(text: str) -> int:
    """Approximate spoken length: one latin word or one CJK character each."""
    return len(LATIN_WORD.findall(text)) + len(CJK_CHAR.findall(text))


def _sentence_count(text: str) -> int:
    parts = [part for part in re.split(r"[.?!。？！;；]+", text) if part.strip()]
    return len(parts)


def _safe_acknowledgement(text: str, language: str = "en") -> str | None:
    clean = " ".join(text.split()).strip().strip('"“”')
    if not clean or "?" in clean or "！" in clean or "!" in clean or len(clean) > 180:
        return None
    closing = handoff_text(language)
    if clean.lower().endswith(closing.lower()):
        return None
    units = _speech_units(clean)
    # Latin acknowledgements are 5-18 words; CJK ones run 4-28 characters.
    unit_range = (4, 28) if CJK_CHAR.search(clean) else (5, 18)
    if not unit_range[0] <= units <= unit_range[1]:
        return None
    if _sentence_count(clean) != 1:
        return None
    lower = clean.lower()
    if any(re.search(pattern, lower) for pattern in HANDOFF_PROHIBITED_PATTERNS):
        return None
    if any(re.search(pattern, clean, flags=re.IGNORECASE) for pattern in PRIVATE_DETAIL_PATTERNS):
        return None
    return clean if clean.endswith((".", "。", "！")) else f"{clean}。"


def _bridge(video: VideoItem, language: str, reason: str, doctor_name: str) -> str:
    doctor = doctor_name
    topic = re.sub(r"[^A-Za-z0-9\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff &'/-]+", " ", video.category)
    topic = " ".join(topic.split()).strip()
    if language == "zh":
        return (
            f"我们五分钟的对话时间到了，我找到了一段{doctor}关于{topic}的视频。"
            if reason == "time_limit"
            else f"我已经了解你的情况，找到了一段{doctor}关于{topic}的视频。"
        )
    if language == "yue":
        return (
            f"我哋五分钟嘅对话时间到喇，我搵到一段{doctor}讲{topic}嘅视频。"
            if reason == "time_limit"
            else f"我已经清楚你嘅情况，搵到一段{doctor}讲{topic}嘅视频。"
        )
    topic_en = topic.lower() or "this parenting topic"
    return (
        f"We have reached the end of our five-minute conversation, and I found a "
        f"{doctor} video that focuses on {topic_en}."
        if reason == "time_limit"
        else f"I have enough context, and I found a {doctor} video that focuses on {topic_en}."
    )


def build_contextual_handoff(
    video: VideoItem,
    acknowledgement: str = "",
    reason: str = "context_ready",
    language: str = "en",
    doctor_name: str = "Dr. Minna",
) -> tuple[str, bool]:
    safe_acknowledgement = _safe_acknowledgement(acknowledgement, language)
    bridge = _bridge(video, language, reason, doctor_name)
    return (
        f"{safe_acknowledgement or fallback_acknowledgement(language)} "
        f"{bridge} {handoff_text(language)}",
        safe_acknowledgement is not None,
    )


class RecommendationService:
    def __init__(self, settings: Settings, retrieval: RetrievalIndex) -> None:
        self.settings = settings
        self.retrieval = retrieval

    async def recommend(
        self,
        query: str,
        reason: str = "context_ready",
        language: str = "en",
    ) -> RecommendationResult:
        candidates = self.retrieval.search(query, language=language)
        if not candidates:
            return RecommendationResult(None)
        if not self.settings.llm_api_key:
            video = candidates[0].item
            text, contextual = build_contextual_handoff(
                video, reason=reason, language=language,
                doctor_name=self.settings.doctor_name,
            )
            return RecommendationResult(
                video,
                tuple(candidates),
                handoff_text=text,
                handoff_contextual=contextual,
            )
        try:
            selection = await self._select_with_provider(query, candidates, language)
            if selection.video is None:
                return RecommendationResult(None, tuple(candidates), provider_used=True)
            text, contextual = build_contextual_handoff(
                selection.video,
                selection.acknowledgement,
                reason,
                language=language,
                doctor_name=self.settings.doctor_name,
            )
            return RecommendationResult(
                selection.video,
                tuple(candidates),
                provider_used=True,
                handoff_text=text,
                handoff_contextual=contextual,
            )
        except httpx.HTTPError:
            video = candidates[0].item
            text, contextual = build_contextual_handoff(
                video, reason=reason, language=language,
                doctor_name=self.settings.doctor_name,
            )
            return RecommendationResult(
                video,
                tuple(candidates),
                provider_used=True,
                provider_fallback=True,
                handoff_text=text,
                handoff_contextual=contextual,
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            return RecommendationResult(None, tuple(candidates), provider_used=True)

    async def _select_with_provider(
        self,
        query: str,
        candidates: list[RetrievedItem],
        language: str = "en",
    ) -> ProviderSelection:
        approved_ids = {candidate.item.id for candidate in candidates}
        context = "\n\n".join(
            (
                f"VIDEO_ID: {candidate.item.id}\n"
                f"Title: {candidate.item.title}\n"
                f"Category: {candidate.item.category}\n"
                f"Summary: {candidate.item.summary}\n"
                f"When to use: {candidate.item.when_to_use}\n"
                f"Age range: {candidate.item.age_range}\n"
                f"Limitations: {candidate.item.limitations}"
            )
            for candidate in candidates
        )
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "select_video",
                    "description": "Select one directly relevant approved video.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "video_id": {"type": "string"},
                            "acknowledgement": {
                                "type": "string",
                                "description": (
                                    "One neutral empathy sentence (5-18 English words, or 4-28 "
                                    "Chinese characters) reflecting only the broad parent concern. "
                                    "No advice, explanation or personal details."
                                ),
                            },
                        },
                        "required": ["video_id", "acknowledgement"],
                        "additionalProperties": False,
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "report_no_match",
                    "description": "Use when none of the candidates directly fits the concern.",
                    "parameters": {
                        "type": "object",
                        "properties": {"reason": {"type": "string"}},
                        "required": ["reason"],
                        "additionalProperties": False,
                    },
                },
            },
        ]
        payload = {
            "model": self.settings.llm_model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Select exactly one function. Recommend a video only when its approved "
                        "metadata directly fits the parent's concern. Do not use general knowledge "
                        "and do not choose a merely adjacent topic. When selecting a video, write "
                        "one neutral acknowledgement sentence in the parent's language. It may "
                        "reflect the broad situation or feeling, but must not give advice, explain "
                        "causes, ask a question, diagnose, predict an outcome, mention personal "
                        "details, or mention the video.\n\nAPPROVED VIDEOS\n" + context
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Parent language: {language}. Parent concern: "
                        + _redact_private_details(query)
                    ),
                },
            ],
            "tools": tools,
            "tool_choice": "required",
            **self.settings.llm_thinking_body,
            "temperature": 0,
            "max_tokens": 160,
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
            raise ValueError("Video selection must choose exactly one tool")
        function = tool_calls[0]["function"]
        arguments = json.loads(function.get("arguments") or "{}")
        if function.get("name") == "report_no_match":
            return ProviderSelection(None)
        if function.get("name") != "select_video":
            raise ValueError("Unsupported recommendation tool")
        video_id = str(arguments.get("video_id") or "")
        if video_id not in approved_ids:
            raise ValueError("Recommendation referenced an unknown video")
        video = next(candidate.item for candidate in candidates if candidate.item.id == video_id)
        return ProviderSelection(video, str(arguments.get("acknowledgement") or ""))
