from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from threading import Lock

from app.core.security import random_token


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(slots=True)
class ConversationSession:
    id: str
    mode: str
    expires_at: datetime
    language: str = "en"
    history: list[dict[str, str]] = field(default_factory=list)
    round_started_at: datetime = field(default_factory=utc_now)
    round_deadline: datetime = field(default_factory=lambda: utc_now() + timedelta(minutes=5))
    phase: str = "voice"
    search_query: str = ""
    recommended_video_id: str | None = None
    recommendation_reason: str = "context_ready"

    def seconds_remaining(self) -> int:
        return max(0, int((self.round_deadline - utc_now()).total_seconds()))


@dataclass(slots=True)
class AdminSession:
    token: str
    csrf_token: str
    expires_at: datetime


class SessionStore:
    def __init__(
        self,
        conversation_ttl_minutes: int,
        admin_ttl_minutes: int,
        round_duration_seconds: int = 300,
    ) -> None:
        self.conversation_ttl = timedelta(minutes=conversation_ttl_minutes)
        self.admin_ttl = timedelta(minutes=admin_ttl_minutes)
        self.round_duration = timedelta(seconds=round_duration_seconds)
        self._conversations: dict[str, ConversationSession] = {}
        self._admins: dict[str, AdminSession] = {}
        self._lock = Lock()

    def create_conversation(self, mode: str, language: str = "en") -> ConversationSession:
        self.purge_expired()
        now = utc_now()
        session = ConversationSession(
            id=random_token(),
            mode=mode,
            expires_at=now + self.conversation_ttl,
            language=language,
            round_started_at=now,
            round_deadline=now + self.round_duration,
        )
        with self._lock:
            self._conversations[session.id] = session
        return session

    def start_round(self, session_id: str) -> ConversationSession | None:
        session = self.conversation(session_id)
        if not session:
            return None
        now = utc_now()
        with self._lock:
            session.history.clear()
            session.round_started_at = now
            session.round_deadline = now + self.round_duration
            session.phase = "voice"
            session.search_query = ""
            session.recommended_video_id = None
            session.recommendation_reason = "context_ready"
        return session

    def conversation(self, session_id: str) -> ConversationSession | None:
        with self._lock:
            session = self._conversations.get(session_id)
            if session and session.expires_at > utc_now():
                session.expires_at = utc_now() + self.conversation_ttl
                return session
            self._conversations.pop(session_id, None)
        return None

    def end_conversation(self, session_id: str) -> None:
        with self._lock:
            self._conversations.pop(session_id, None)

    def create_admin(self) -> AdminSession:
        self.purge_expired()
        token = random_token()
        session = AdminSession(
            token=token,
            csrf_token=random_token(),
            expires_at=utc_now() + self.admin_ttl,
        )
        with self._lock:
            self._admins[token] = session
        return session

    def admin(self, token: str | None) -> AdminSession | None:
        if not token:
            return None
        with self._lock:
            session = self._admins.get(token)
            if session and session.expires_at > utc_now():
                session.expires_at = utc_now() + self.admin_ttl
                return session
            self._admins.pop(token, None)
        return None

    def end_admin(self, token: str | None) -> None:
        if token:
            with self._lock:
                self._admins.pop(token, None)

    def purge_expired(self) -> None:
        now = utc_now()
        with self._lock:
            self._conversations = {
                key: value for key, value in self._conversations.items() if value.expires_at > now
            }
            self._admins = {
                key: value for key, value in self._admins.items() if value.expires_at > now
            }
