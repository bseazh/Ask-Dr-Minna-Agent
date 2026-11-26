from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RuntimeView(BaseModel):
    avatarMode: Literal["mock", "anam"]
    requestedMode: Literal["auto", "mock", "anam"]
    liveReady: bool
    missingConfiguration: list[str]
    llmMode: Literal["mock", "external"]
    conversationTextRecorded: bool


ConversationLanguage = Literal["zh", "en", "yue"]


class AnamTokenView(BaseModel):
    sessionToken: str


class TtsRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1200)
    language: ConversationLanguage = "zh"


class TtsView(BaseModel):
    audio: str


class SessionCreateRequest(BaseModel):
    language: ConversationLanguage = "en"


class SessionView(BaseModel):
    sessionId: str
    mode: Literal["mock", "anam"]
    language: ConversationLanguage = "en"
    sessionToken: str | None = None
    livekitUrl: str | None = None
    roomName: str | None = None
    notice: str | None = None
    roundEndsAt: datetime
    roundDurationSeconds: int


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class MockRespondRequest(BaseModel):
    sessionId: str
    message: str = Field(min_length=1, max_length=1200)


class MockRespondView(BaseModel):
    response: str
    risk: str | None
    sources: list[str]
    ignored: bool = False


class RoundRespondRequest(BaseModel):
    sessionId: str
    message: str = Field(min_length=1, max_length=1200)


class RoundRespondView(BaseModel):
    response: str
    readyForRecommendation: bool
    risk: str | None = None
    ignored: bool = False
    secondsRemaining: int


class RecommendationRequest(BaseModel):
    sessionId: str
    reason: Literal["context_ready", "time_limit"] = "context_ready"


class PublicVideoView(BaseModel):
    id: str
    title: str
    category: str
    videoUrl: str
    thumbnailUrl: str
    captionUrl: str
    durationSeconds: int | None


class RecommendationView(BaseModel):
    matched: bool
    handoffText: str
    completionReason: Literal["context_ready", "time_limit"] | None = None
    video: PublicVideoView | None = None


class ContinueTextRequest(BaseModel):
    sessionId: str


class ContinueTextView(BaseModel):
    response: str


class FollowupView(BaseModel):
    response: str
    risk: str | None = None
    ignored: bool = False
    sources: list[str] = Field(default_factory=list)


class LoginRequest(BaseModel):
    password: str = Field(min_length=1, max_length=256)


class LoginView(BaseModel):
    csrfToken: str


class GuidanceFields(BaseModel):
    title: str = Field(min_length=2, max_length=160)
    category: str = Field(min_length=2, max_length=80)
    guidance: str = Field(min_length=10, max_length=5000)
    when_to_use: str = Field(default="", max_length=1200)
    limitations: str = Field(default="", max_length=1200)

    @field_validator("title", "category", "guidance", "when_to_use", "limitations")
    @classmethod
    def trim(cls, value: str) -> str:
        return value.strip()


class ContentInput(GuidanceFields):
    kind: Literal["guidance", "safety"] = "guidance"


class ContentView(ContentInput):
    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime
    updated_at: datetime


class VideoFields(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    category: str = Field(min_length=2, max_length=100)
    video_url: str = Field(min_length=1, max_length=2000)
    thumbnail_url: str = Field(default="", max_length=2000)
    caption_url: str = Field(default="", max_length=2000)
    summary: str = Field(min_length=20, max_length=10000)
    transcript: str = Field(default="", max_length=100000)
    when_to_use: str = Field(default="", max_length=5000)
    example_questions: str = Field(default="", max_length=5000)
    age_range: str = Field(default="", max_length=100)
    limitations: str = Field(default="", max_length=5000)
    language: str = Field(default="en", min_length=2, max_length=20)
    duration_seconds: int | None = Field(default=None, ge=1, le=86400)
    active: bool = True
    placeholder: bool = False

    @field_validator(
        "title",
        "category",
        "video_url",
        "thumbnail_url",
        "caption_url",
        "summary",
        "transcript",
        "when_to_use",
        "example_questions",
        "age_range",
        "limitations",
        "language",
    )
    @classmethod
    def trim_video_text(cls, value: str) -> str:
        return value.strip()


class VideoInput(VideoFields):
    id: str | None = Field(default=None, min_length=1, max_length=80)


class VideoView(VideoFields):
    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime
    updated_at: datetime


class UnansweredQuestionStatusInput(BaseModel):
    status: Literal["open", "reviewed"]


class UnansweredQuestionView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    question: str
    occurrence_count: int
    status: Literal["open", "reviewed", "converted"]
    first_seen: datetime
    last_seen: datetime


class UnansweredQuestionConversionInput(GuidanceFields):
    pass


class UnansweredQuestionConversionView(BaseModel):
    content: ContentView
    question: UnansweredQuestionView


class OpenAIChatRequest(BaseModel):
    model: str = "controlled-parenting-demo"
    messages: list[ChatMessage]
    stream: bool = True
    temperature: float | None = None
