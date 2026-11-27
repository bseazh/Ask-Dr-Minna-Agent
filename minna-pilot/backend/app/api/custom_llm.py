from __future__ import annotations

from time import perf_counter
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.dependencies import get_container, get_db
from app.api.schemas import OpenAIChatRequest
from app.container import Container

router = APIRouter(tags=["custom-llm"])


def event_stream_headers(trace_id: str) -> dict[str, str]:
    return {"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "X-Trace-ID": trace_id}


@router.post("/v1/chat/completions")
async def chat_completions(
    payload: OpenAIChatRequest,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> StreamingResponse:
    trace_id = uuid4().hex
    started = perf_counter()
    secret = container.settings.anam_custom_llm_shared_secret
    if secret and authorization != f"Bearer {secret}":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    if not payload.messages:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="messages is required"
        )
    user_indexes = [index for index, message in enumerate(payload.messages) if message.role == "user"]
    if not user_indexes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="A user message is required"
        )

    latest_user_index = user_indexes[-1]
    question = payload.messages[latest_user_index].content.strip()
    history = [
        {"role": message.role, "content": message.content}
        for message in payload.messages[:latest_user_index]
        if message.role in {"user", "assistant"}
    ]
    container.event_log.write(
        "llm_request_received",
        trace_id=trace_id,
        channel="anam_custom_llm",
        message_count=len(payload.messages),
        question_chars=len(question),
    )
    if container.settings.anam_custom_llm_relay_only:
        container.event_log.write(
            "anam_transcript_relayed",
            trace_id=trace_id,
            question_chars=len(question),
        )

        async def relay_stream() -> object:
            yield "data: [DONE]\n\n"

        return StreamingResponse(
            relay_stream(),
            media_type="text/event-stream",
            headers=event_stream_headers(trace_id),
        )

    container.raw_turn_log.write(
        trace_id=trace_id,
        channel="anam_custom_llm",
        role="user",
        content=question,
    )

    try:
        turn = await container.turns.process(db, question, history)
    except Exception as error:
        container.event_log.write(
            "turn_processing_failed",
            trace_id=trace_id,
            error_type=type(error).__name__,
            latency_ms=round((perf_counter() - started) * 1000),
        )
        raise

    container.event_log.write("input_safety_checked", trace_id=trace_id, risk=turn.risk)
    container.event_log.write(
        "intent_routed",
        trace_id=trace_id,
        intent=turn.intent,
        provider_used=turn.route_provider_used,
        provider_fallback=turn.route_provider_fallback,
    )
    if turn.ignored:
        container.event_log.write(
            "turn_ignored", trace_id=trace_id, reason=turn.ignored_reason or "intent"
        )

        async def empty_stream() -> object:
            yield "data: [DONE]\n\n"
            container.event_log.write(
                "llm_response_stream_completed",
                trace_id=trace_id,
                emitted_chunks=0,
                total_latency_ms=round((perf_counter() - started) * 1000),
            )

        return StreamingResponse(
            empty_stream(), media_type="text/event-stream", headers=event_stream_headers(trace_id)
        )

    if turn.risk:
        container.event_log.write(
            "fixed_safety_response_selected", trace_id=trace_id, risk=turn.risk
        )
    if turn.retrieved:
        container.event_log.write(
            "knowledge_retrieved",
            trace_id=trace_id,
            source_count=len(turn.retrieved),
            source_ids=[result.item.id for result in turn.retrieved],
            scores=[round(result.score, 3) for result in turn.retrieved],
            semantic_scores=[round(result.semantic_score, 3) for result in turn.retrieved],
            lexical_scores=[round(result.lexical_score, 3) for result in turn.retrieved],
        )
    if turn.unanswered_id:
        container.event_log.write(
            "unanswered_question_recorded",
            trace_id=trace_id,
            question_id=turn.unanswered_id,
            occurrence_count=turn.unanswered_count,
        )
    if turn.answer_provider_used:
        container.event_log.write(
            "deepseek_response_received",
            trace_id=trace_id,
            answer_chars=len(turn.answer),
            selected_source_ids=list(turn.source_ids),
            deterministic_fallback=turn.answer_provider_fallback,
            latency_ms=round((perf_counter() - started) * 1000),
        )

    all_items = container.repository.list(db)
    approved = container.answers.approved_sentences(turn.answer)
    if not approved:
        fallback = (
            container.safety.approved_response(all_items, turn.risk)
            if turn.risk
            else container.safety.insufficient_guidance_response()
        )
        approved = [fallback]
        container.event_log.write("output_safety_fallback", trace_id=trace_id)
    container.event_log.write(
        "output_safety_checked",
        trace_id=trace_id,
        approved_sentence_count=len(approved),
        selected_source_ids=list(turn.source_ids),
    )
    final_answer = " ".join(approved)
    container.raw_turn_log.write(
        trace_id=trace_id,
        channel="anam_custom_llm",
        role="assistant",
        content=final_answer,
    )

    async def stream() -> object:
        emitted = 0
        async for chunk in container.answers.openai_sse(final_answer, model=payload.model):
            if "[DONE]" not in chunk:
                emitted += 1
            yield chunk
        container.event_log.write(
            "llm_response_stream_completed",
            trace_id=trace_id,
            emitted_chunks=emitted,
            total_latency_ms=round((perf_counter() - started) * 1000),
        )

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers=event_stream_headers(trace_id)
    )
