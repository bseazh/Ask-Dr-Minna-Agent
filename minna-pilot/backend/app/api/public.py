from __future__ import annotations

import asyncio
import json

from time import perf_counter
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_container, get_db
from app.api.schemas import (
    ContinueTextRequest,
    ContinueTextView,
    FollowupView,
    MockRespondRequest,
    MockRespondView,
    PublicVideoView,
    RecommendationRequest,
    RecommendationView,
    RoundRespondRequest,
    RoundRespondView,
    RuntimeView,
    SessionCreateRequest,
    SessionView,
    AnamTokenView,
    TtsRequest,
    TtsView,
)
from app.container import Container
from app.providers import ProviderError
from app.providers.asr_relay import AsrRelaySession
from app.services.rag import RetrievedItem
from app.services.recommendations import no_match_text

router = APIRouter(prefix="/api", tags=["public"])


def client_key(request: Request, suffix: str) -> str:
    host = request.client.host if request.client else "unknown"
    return f"{host}:{suffix}"


@router.get("/runtime", response_model=RuntimeView)
def runtime(container: Container = Depends(get_container)) -> RuntimeView:
    settings = container.settings
    return RuntimeView(
        avatarMode=settings.avatar_mode,
        requestedMode=settings.provider_mode,
        liveReady=settings.anam_ready,
        missingConfiguration=settings.anam_missing,
        llmMode="external" if settings.llm_api_key else "mock",
        conversationTextRecorded=settings.dev_raw_turn_log_enabled,
    )


@router.post("/sessions", response_model=SessionView)
async def create_session(
    request: Request,
    payload: SessionCreateRequest | None = None,
    container: Container = Depends(get_container),
) -> SessionView:
    if not container.rate_limiter.allow(client_key(request, "session"), limit=8, window_seconds=60):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Please wait before retrying"
        )

    settings = container.settings
    language = payload.language if payload else "en"
    if settings.avatar_mode == "anam":
        # Browser-direct: the page fetches its Anam session token from
        # /api/voice/anam-token; no SFU room is involved.
        session = container.sessions.create_conversation("anam", language)
        container.event_log.write(
            "session_created", request_id=session.id, mode="anam", language=language
        )
        return SessionView(
            sessionId=session.id,
            mode="anam",
            language=language,
            roundEndsAt=session.round_deadline,
            roundDurationSeconds=settings.round_duration_seconds,
        )

    session = container.sessions.create_conversation("mock", language)
    notice = None
    if settings.provider_mode == "auto" and settings.voice_ready:
        notice = "Live connection was unavailable; this session is using the local fallback."
    container.event_log.write(
        "session_created", request_id=session.id, mode="mock", language=language
    )
    return SessionView(
        sessionId=session.id,
        mode="mock",
        language=language,
        notice=notice,
        roundEndsAt=session.round_deadline,
        roundDurationSeconds=settings.round_duration_seconds,
    )


@router.post("/sessions/{session_id}/rounds", response_model=SessionView)
async def start_round(
    session_id: str,
    container: Container = Depends(get_container),
) -> SessionView:
    conversation = container.sessions.start_round(session_id)
    if not conversation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation has ended")
    token = None
    livekit_url = None
    room_name = None
    if conversation.mode == "anam":
        grant = container.livekit.parent_token(conversation.id, conversation.language)
        token = grant.token
        livekit_url = grant.url
        room_name = grant.room_name
    container.event_log.write("round_started", request_id=conversation.id)
    return SessionView(
        sessionId=conversation.id,
        mode=conversation.mode,
        language=conversation.language,
        sessionToken=token,
        livekitUrl=livekit_url,
        roomName=room_name,
        roundEndsAt=conversation.round_deadline,
        roundDurationSeconds=container.settings.round_duration_seconds,
    )


async def voice_asr_relay(websocket: WebSocket) -> None:
    """Browser mic PCM (binary frames) in → DashScope ASR JSON events out.

    One relay session per browser connection; the DashScope key never leaves
    the server. Language is not sent to the engine — qwen3-asr auto-detects
    zh/yue/en. NOTE: no Request-typed Depends here — WebSocket routes cannot
    resolve Request dependencies and would reject before accept.
    """
    container = websocket.scope["app"].state.container
    await websocket.accept()
    settings = container.settings
    if not settings.dashscope_api_key:
        await websocket.close(code=4503, reason="ASR not configured")
        return
    relay = AsrRelaySession(settings.dashscope_api_key, settings.asr_silence_ms)
    try:
        await relay.open_dash()
    except Exception:
        await websocket.close(code=4502, reason="ASR upstream unavailable")
        return

    async def browser_to_dash() -> None:
        while True:
            msg = await websocket.receive()
            if msg["type"] == "websocket.disconnect":
                return
            data = msg.get("bytes")
            if data:
                await relay.feed_audio(data)

    async def dash_to_browser() -> None:
        while True:
            event = await relay.recv_event(timeout=30.0)
            if event is None:
                continue
            et = event.get("type", "")
            if et == "conversation.item.input_audio_transcription.completed":
                text = (event.get("transcript") or "").strip()
                if text:
                    await websocket.send_text(json.dumps(
                        {"type": "asr_final", "text": text}, ensure_ascii=False))
            elif et == "conversation.item.input_audio_transcription.text":
                stash = (event.get("stash") or "").strip()
                if stash:
                    await websocket.send_text(json.dumps(
                        {"type": "asr_interim", "text": stash}, ensure_ascii=False))
            elif et == "session.finished":
                return

    try:
        async with asyncio.timeout(None):
            await asyncio.gather(browser_to_dash(), dash_to_browser())
    except Exception:
        pass
    finally:
        await relay.close()
        try:
            await websocket.close()
        except Exception:
            pass


@router.post("/voice/anam-token", response_model=AnamTokenView)
async def anam_session_token(
    request: Request,
    container: Container = Depends(get_container),
) -> AnamTokenView:
    if not container.rate_limiter.allow(client_key(request, "anam-token"), limit=10, window_seconds=60):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Please wait before retrying"
        )
    settings = container.settings
    if settings.provider_mode == "mock" or not settings.anam_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Live voice is not configured",
        )
    try:
        token = await container.anam.create_session_token()
    except ProviderError:
        container.event_log.write("provider_session_failed", provider="anam")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The conversation service is unavailable",
        ) from None
    return AnamTokenView(sessionToken=token)


@router.post("/voice/tts", response_model=TtsView)
async def voice_tts(
    payload: TtsRequest,
    request: Request,
    container: Container = Depends(get_container),
) -> TtsView:
    if not container.rate_limiter.allow(client_key(request, "voice-tts"), limit=30, window_seconds=60):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Please wait before retrying"
        )
    try:
        audio = await container.minimax.synthesize(payload.text, payload.language)
    except Exception as exc:
        container.event_log.write("tts_failed", reason=str(exc)[:200])
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Speech synthesis is unavailable",
        ) from None
    return TtsView(audio=audio)


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def end_session(session_id: str, container: Container = Depends(get_container)) -> None:
    container.sessions.end_conversation(session_id)
    # Free the Anam concurrent-session slot right away instead of waiting for
    # the LiveKit room's empty timeout.
    container.livekit.delete_room(session_id)
    container.event_log.write("session_ended", request_id=session_id)


@router.post("/rounds/respond", response_model=RoundRespondView)
async def round_respond(
    payload: RoundRespondRequest,
    request: Request,
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> RoundRespondView:
    if not container.rate_limiter.allow(
        client_key(request, "round-respond"), limit=30, window_seconds=60
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Please wait before retrying"
        )
    conversation = container.sessions.conversation(payload.sessionId)
    if not conversation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation has ended")
    if conversation.phase != "voice":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Start another question before sending more text",
        )
    if conversation.seconds_remaining() <= 0:
        conversation.phase = "recommendation"
        conversation.recommendation_reason = "time_limit"
        return RoundRespondView(
            response="I have enough context to look for one of Dr. Chau’s videos that may fit.",
            readyForRecommendation=True,
            secondsRemaining=0,
        )

    clean = " ".join(payload.message.split()).strip()
    trace_id = uuid4().hex
    language = conversation.language
    gate = container.input_gate.inspect(clean)
    if gate.should_ignore:
        return RoundRespondView(
            response="",
            readyForRecommendation=False,
            ignored=True,
            secondsRemaining=conversation.seconds_remaining(),
        )

    safety = container.safety.classify_input(clean)
    if safety.risk:
        fixed = container.safety.approved_response(
            container.repository.list(db), safety.risk, language
        )
        conversation.history.extend(
            ({"role": "user", "content": clean}, {"role": "assistant", "content": fixed})
        )
        conversation.phase = "complete"
        container.event_log.write("hybrid_round_safety_stopped", trace_id=trace_id, risk=safety.risk)
        return RoundRespondView(
            response=fixed,
            readyForRecommendation=False,
            risk=safety.risk,
            secondsRemaining=conversation.seconds_remaining(),
        )

    valid_history = container.input_gate.valid_history(conversation.history)
    result = await container.empathy.respond(clean, valid_history, language)
    conversation.history.extend(
        ({"role": "user", "content": clean}, {"role": "assistant", "content": result.text})
    )
    conversation.history[:] = conversation.history[-10:]
    if result.search_query:
        conversation.search_query = result.search_query
    if result.ready:
        conversation.phase = "recommendation"
        conversation.recommendation_reason = "context_ready"
    container.raw_turn_log.write(
        trace_id=trace_id, channel="hybrid_text", role="user", content=clean
    )
    container.raw_turn_log.write(
        trace_id=trace_id, channel="hybrid_text", role="assistant", content=result.text
    )
    container.event_log.write(
        "hybrid_empathy_completed",
        trace_id=trace_id,
        ready=result.ready,
        provider_used=result.provider_used,
        provider_fallback=result.provider_fallback,
        seconds_remaining=conversation.seconds_remaining(),
    )
    return RoundRespondView(
        response=result.text,
        readyForRecommendation=result.ready,
        secondsRemaining=conversation.seconds_remaining(),
    )


@router.post("/rounds/recommend", response_model=RecommendationView)
async def recommend_video(
    payload: RecommendationRequest,
    request: Request,
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> RecommendationView:
    if not container.rate_limiter.allow(
        client_key(request, "recommend"), limit=12, window_seconds=60
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Please wait before retrying"
        )
    conversation = container.sessions.conversation(payload.sessionId)
    if not conversation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation has ended")
    user_messages = [
        item["content"]
        for item in container.input_gate.valid_history(conversation.history)
        if item.get("role") == "user"
    ]
    if not user_messages:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Share one parenting concern before looking for a video",
        )
    reason = (
        "time_limit"
        if payload.reason == "time_limit" or conversation.seconds_remaining() <= 0
        else conversation.recommendation_reason
    )
    conversation.recommendation_reason = reason
    language = conversation.language
    query = conversation.search_query or " ".join(user_messages)
    result = await container.recommendations.recommend(query, reason, language)
    trace_id = uuid4().hex
    if result.video is None:
        unanswered = container.repository.record_unanswered(db, user_messages[0])
        conversation.phase = "complete"
        container.event_log.write(
            "hybrid_video_no_match",
            trace_id=trace_id,
            candidate_ids=[item.item.id for item in result.candidates],
            question_id=unanswered.id,
        )
        return RecommendationView(
            matched=False,
            handoffText=no_match_text(language),
            completionReason=reason,
        )

    video = result.video
    conversation.phase = "handoff"
    conversation.recommended_video_id = video.id
    container.event_log.write(
        "hybrid_video_selected",
        trace_id=trace_id,
        selected_video_id=video.id,
        candidate_ids=[item.item.id for item in result.candidates],
        provider_used=result.provider_used,
        provider_fallback=result.provider_fallback,
        handoff_contextual=result.handoff_contextual,
    )
    return RecommendationView(
        matched=True,
        handoffText=result.handoff_text,
        completionReason=reason,
        video=PublicVideoView(
            id=video.id,
            title=video.title,
            category=video.category,
            videoUrl=video.video_url,
            thumbnailUrl=video.thumbnail_url,
            captionUrl=video.caption_url,
            durationSeconds=video.duration_seconds,
        ),
    )


@router.post("/rounds/continue-text", response_model=ContinueTextView)
def continue_in_text(
    payload: ContinueTextRequest,
    container: Container = Depends(get_container),
) -> ContinueTextView:
    conversation = container.sessions.conversation(payload.sessionId)
    if not conversation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation has ended")
    if not conversation.recommended_video_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Watch one recommended video before continuing in text",
        )
    conversation.phase = "post_video_text"
    response = "Welcome back. What stood out to you, or what would you like to clarify?"
    conversation.history.append({"role": "assistant", "content": response})
    conversation.history[:] = conversation.history[-16:]
    container.event_log.write(
        "post_video_text_started",
        selected_video_id=conversation.recommended_video_id,
    )
    return ContinueTextView(response=response)


@router.post("/rounds/follow-up", response_model=FollowupView)
async def post_video_follow_up(
    payload: RoundRespondRequest,
    request: Request,
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> FollowupView:
    if not container.rate_limiter.allow(
        client_key(request, "post-video-follow-up"), limit=30, window_seconds=60
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Please wait before retrying"
        )
    conversation = container.sessions.conversation(payload.sessionId)
    if not conversation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation has ended")
    if conversation.phase != "post_video_text" or not conversation.recommended_video_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Return from the recommended video before continuing in text",
        )

    clean = " ".join(payload.message.split()).strip()
    language = conversation.language
    gate = container.input_gate.inspect(clean)
    if gate.should_ignore:
        return FollowupView(response="", ignored=True)

    safety = container.safety.classify_input(clean)
    if safety.risk:
        fixed = container.safety.approved_response(
            container.repository.list(db), safety.risk, language
        )
        conversation.history.extend(
            ({"role": "user", "content": clean}, {"role": "assistant", "content": fixed})
        )
        conversation.history[:] = conversation.history[-16:]
        return FollowupView(response=fixed, risk=safety.risk)

    video = container.repository.get_video(db, conversation.recommended_video_id)
    if not video or not video.active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The recommended video is no longer available",
        )
    valid_history = container.input_gate.valid_history(conversation.history)
    composed = await container.answers.compose(
        clean,
        [RetrievedItem(item=video, score=1.0, semantic_score=1.0, lexical_score=1.0)],
        valid_history,
        language,
    )
    approved = container.answers.approved_sentences(composed.text)
    response = " ".join(approved) or container.safety.insufficient_guidance_response(language)
    if not composed.source_ids:
        container.repository.record_unanswered(db, clean)
    conversation.history.extend(
        ({"role": "user", "content": clean}, {"role": "assistant", "content": response})
    )
    conversation.history[:] = conversation.history[-16:]
    trace_id = uuid4().hex
    container.raw_turn_log.write(
        trace_id=trace_id, channel="post_video_text", role="user", content=clean
    )
    container.raw_turn_log.write(
        trace_id=trace_id, channel="post_video_text", role="assistant", content=response
    )
    container.event_log.write(
        "post_video_follow_up_completed",
        trace_id=trace_id,
        selected_video_id=video.id,
        source_ids=list(composed.source_ids),
        provider_used=composed.provider_used,
        provider_fallback=composed.provider_fallback,
    )
    return FollowupView(
        response=response,
        sources=list(composed.source_ids),
    )


@router.post("/mock/respond", response_model=MockRespondView)
async def mock_respond(
    payload: MockRespondRequest,
    request: Request,
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> MockRespondView:
    if not container.rate_limiter.allow(
        client_key(request, "respond"), limit=24, window_seconds=60
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Please wait before retrying"
        )
    conversation = container.sessions.conversation(payload.sessionId)
    if not conversation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation has ended")

    started = perf_counter()
    trace_id = uuid4().hex
    container.event_log.write(
        "llm_request_received",
        trace_id=trace_id,
        channel="mock_text_fallback",
        message_count=len(conversation.history) + 1,
        question_chars=len(payload.message.strip()),
    )
    container.raw_turn_log.write(
        trace_id=trace_id,
        channel="mock_text_fallback",
        role="user",
        content=payload.message.strip(),
    )
    turn = await container.turns.process(db, payload.message, conversation.history)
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
        return MockRespondView(response="", risk=None, sources=[], ignored=True)
    sources = [
        result.item.title for result in turn.retrieved if result.item.id in turn.source_ids
    ]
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

    all_items = container.repository.list(db)
    approved = container.answers.approved_sentences(turn.answer)
    if not approved:
        fallback = (
            container.safety.approved_response(all_items, turn.risk)
            if turn.risk
            else container.safety.insufficient_guidance_response()
        )
        approved = [fallback]
    final_answer = " ".join(approved)
    container.raw_turn_log.write(
        trace_id=trace_id,
        channel="mock_text_fallback",
        role="assistant",
        content=final_answer,
    )
    container.event_log.write(
        "output_safety_checked",
        trace_id=trace_id,
        approved_sentence_count=len(approved),
    )
    container.event_log.write(
        "llm_response_completed",
        trace_id=trace_id,
        answer_chars=len(final_answer),
        latency_ms=round((perf_counter() - started) * 1000),
    )
    conversation.history.extend(
        (
            {"role": "user", "content": payload.message},
            {"role": "assistant", "content": final_answer},
        )
    )
    conversation.history[:] = conversation.history[-6:]
    container.event_log.write(
        "answer_completed",
        request_id=conversation.id,
        mode="mock",
        risk=turn.risk,
        intent=turn.intent,
        source_count=len(sources),
        latency_ms=round((perf_counter() - started) * 1000),
    )
    return MockRespondView(response=final_answer, risk=turn.risk, sources=sources, ignored=False)
