from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.repository import ContentRepository
from app.services.answers import AnswerService
from app.services.input_gate import InputGate
from app.services.rag import RetrievalIndex, RetrievedItem
from app.services.routing import Intent, IntentRouter
from app.services.safety import SafetyService


@dataclass(frozen=True, slots=True)
class TurnResult:
    answer: str
    risk: str | None
    intent: Intent
    route_provider_used: bool
    route_provider_fallback: bool = False
    retrieved: tuple[RetrievedItem, ...] = ()
    source_ids: tuple[str, ...] = ()
    ignored_reason: str | None = None
    unanswered_id: str | None = None
    unanswered_count: int = 0
    answer_provider_used: bool = False
    answer_provider_fallback: bool = False

    @property
    def ignored(self) -> bool:
        return self.intent == "ignore" and not self.answer


class TurnService:
    def __init__(
        self,
        repository: ContentRepository,
        input_gate: InputGate,
        safety: SafetyService,
        router: IntentRouter,
        retrieval: RetrievalIndex,
        answers: AnswerService,
    ) -> None:
        self.repository = repository
        self.input_gate = input_gate
        self.safety = safety
        self.router = router
        self.retrieval = retrieval
        self.answers = answers

    async def process(
        self,
        db: Session,
        question: str,
        history: list[dict[str, str]],
    ) -> TurnResult:
        clean = " ".join(question.split()).strip()
        gate = self.input_gate.inspect(clean)
        if gate.should_ignore:
            return TurnResult("", None, "ignore", False, ignored_reason=gate.reason)

        all_items = self.repository.list(db)
        safety = self.safety.classify_input(clean)
        if safety.risk:
            return TurnResult(
                self.safety.approved_response(all_items, safety.risk),
                safety.risk,
                "parenting",
                False,
            )

        valid_history = self.input_gate.valid_history(history)
        route = await self.router.route(clean, valid_history)
        if route.intent == "ignore":
            self.input_gate.mark_ignored(clean)
            return TurnResult(
                "",
                None,
                "ignore",
                route.provider_used,
                route.provider_fallback,
                ignored_reason="intent",
            )
        if route.intent != "parenting":
            return TurnResult(
                self.router.fixed_response(route.intent),
                None,
                route.intent,
                route.provider_used,
                route.provider_fallback,
            )

        retrieved = self.retrieval.search(route.search_query or clean)
        composed = await self.answers.compose(clean, retrieved, valid_history)
        unanswered_id: str | None = None
        unanswered_count = 0
        if not composed.source_ids:
            unanswered = self.repository.record_unanswered(db, clean)
            unanswered_id = unanswered.id
            unanswered_count = unanswered.occurrence_count
        return TurnResult(
            composed.text,
            None,
            "parenting",
            route.provider_used,
            route.provider_fallback,
            tuple(retrieved),
            composed.source_ids,
            unanswered_id=unanswered_id,
            unanswered_count=unanswered_count,
            answer_provider_used=composed.provider_used,
            answer_provider_fallback=composed.provider_fallback,
        )
