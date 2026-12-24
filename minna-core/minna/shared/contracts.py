"""Shared contracts, enums, and privacy helpers across all minna-core domains."""
from __future__ import annotations

import hashlib
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class InteractionStage(str, Enum):
    """Progressive integration ladder: L1 text -> L2 web voice -> L3 digital human."""

    L1_TEXT = "text"
    L2_WEB_VOICE = "audio_only"
    L3_DIGITAL_HUMAN = "avatar_video"


class UserRole(str, Enum):
    PARENT = "parent"
    UPLOADER = "uploader"
    REVIEWER = "reviewer"
    OPS = "ops"


class PublishStatus(str, Enum):
    DRAFT = "draft"
    PARSING = "parsing"
    PENDING_REVIEW = "pending_review"
    PUBLISHED = "published"
    REJECTED = "rejected"
    UNPUBLISHED = "unpublished"


class SessionStatus(str, Enum):
    QUEUED = "queued"
    READY = "ready"
    ACTIVE = "active"
    PAUSED = "paused"
    DEGRADED_AUDIO = "degraded_audio"
    ENDED = "ended"


class AlertStatus(str, Enum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


class ActorContext(BaseModel):
    """Authenticated caller context injected into domain handlers."""

    user_id: str
    school_id: str = "sz_pilot"
    role: UserRole = UserRole.PARENT
    phone_e164: Optional[str] = None
    consent_version: Optional[str] = None
    # B3 (UI 对齐 2026-12-24): 「你希望 AI 分身怎么称呼你？」 — optional, ≤12 chars.
    nickname: Optional[str] = None


def hash_text(value: str) -> str:
    """Return a short non-reversible hash for safe telemetry logging."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


# WP7 (A12, 2026-12-13): wording now matches the actual retrieval behaviour
# ("answers mainly from the library, falls back to general parenting knowledge
# and reminds to consult a professional"). Bumping the version forces every
# existing parent through the consent page once (403 CONSENT_REQUIRED gate).
CURRENT_CONSENT_VERSION = "2026.12-v1"
MONTHLY_DEFAULT_SECONDS = 20 * 60
TWO_MINUTE_WARNING_SECONDS = 120
TWO_MINUTE_REMINDER_COPY = (
    "这个月我们还能面对面聊两分钟。你可以慢慢说，之后我们还可以用语音接着聊。"
)
AUDIO_CONTINUE_COPY = "我还在听，你可以接着说。"
RETURN_GREETING_TEMPLATE = "今天你想接着聊上次的{plan_title}，还是有别的事更想先聊？"
EMERGENCY_COPY = (
    "谢谢你告诉我。你现在的安全，还有孩子的安全，是最重要的。"
    "我是 AI，没办法在紧急情况下帮到你。请现在就联系能马上帮你的人。"
)
