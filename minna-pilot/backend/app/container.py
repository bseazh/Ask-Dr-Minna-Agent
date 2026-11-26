from __future__ import annotations

from pathlib import Path

from app.core.config import Settings
from app.core.database import Database
from app.core.event_log import EventLog
from app.core.rate_limit import RateLimiter
from app.core.raw_turn_log import RawTurnLog
from app.core.session_store import SessionStore
from app.providers import AnamProvider
from app.providers.minimax import MinimaxTtsProvider
from app.providers.livekit import LiveKitTokenProvider
from app.repository import ContentRepository
from app.services.answers import AnswerService
from app.services.empathy import EmpathyService
from app.services.input_gate import InputGate
from app.services.rag import FastEmbedAdapter, HashEmbeddingAdapter, RetrievalIndex
from app.services.recommendations import RecommendationService
from app.services.routing import IntentRouter
from app.services.safety import SafetyService
from app.services.turns import TurnService


class Container:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._prepare_local_paths()
        self.database = Database(settings)
        self.repository = ContentRepository()
        self.sessions = SessionStore(
            conversation_ttl_minutes=settings.session_ttl_minutes,
            admin_ttl_minutes=settings.admin_session_ttl_minutes,
            round_duration_seconds=settings.round_duration_seconds,
        )
        self.rate_limiter = RateLimiter()
        self.event_log = EventLog(settings.log_path)
        self.raw_turn_log = RawTurnLog(
            enabled=settings.dev_raw_turn_log_enabled,
            path=settings.dev_raw_turn_log_path,
            max_bytes=settings.dev_raw_turn_log_max_bytes,
            backup_count=settings.dev_raw_turn_log_backup_count,
        )
        self.safety = SafetyService()
        self.input_gate = InputGate()
        self.router = IntentRouter(settings)
        embedder = (
            FastEmbedAdapter(settings.rag_embedding_model, settings.rag_embedding_cache_dir)
            if settings.rag_embedding_mode == "fastembed"
            else HashEmbeddingAdapter()
        )
        self.retrieval = RetrievalIndex(
            settings.rag_top_k,
            settings.rag_min_score,
            min_margin=settings.rag_min_margin,
            semantic_weight=settings.rag_semantic_weight,
            embedder=embedder,
        )
        self.video_retrieval = RetrievalIndex(
            settings.rag_top_k,
            settings.rag_min_score,
            min_margin=settings.rag_min_margin,
            semantic_weight=settings.rag_semantic_weight,
            embedder=embedder,
            eligible_kind="video",
        )
        self.answers = AnswerService(settings, self.safety)
        self.empathy = EmpathyService(settings)
        self.recommendations = RecommendationService(settings, self.video_retrieval)
        self.turns = TurnService(
            self.repository,
            self.input_gate,
            self.safety,
            self.router,
            self.retrieval,
            self.answers,
        )
        self.anam = AnamProvider(settings)
        self.livekit = LiveKitTokenProvider(settings)
        self.minimax = MinimaxTtsProvider(settings)

    def _prepare_local_paths(self) -> None:
        prefix = "sqlite:///"
        if self.settings.database_url.startswith(prefix):
            path = self.settings.database_url.removeprefix(prefix)
            if path and path != ":memory:":
                Path(path).parent.mkdir(parents=True, exist_ok=True)

    def rebuild_index(self) -> None:
        with self.database.session_factory() as session:
            items = self.repository.list(session, kind="guidance")
            videos = self.repository.list_videos(session, active_only=True)
        approved_videos = [video for video in videos if not video.placeholder]
        if approved_videos or self.settings.app_env == "production":
            videos = approved_videos
        self.retrieval.rebuild(items)
        self.video_retrieval.rebuild(videos)
