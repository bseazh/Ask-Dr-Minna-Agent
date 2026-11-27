from __future__ import annotations

# ruff: noqa: I001

import asyncio
import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import Settings
from app.models import ContentItem
from app.services.answers import AnswerService
from app.services.input_gate import InputGate
from app.services.rag import FastEmbedAdapter, RetrievalIndex
from app.services.routing import IntentRouter
from app.services.safety import SafetyService


async def main() -> int:
    settings = Settings(
        _env_file=ROOT / ".env",
        rag_embedding_cache_dir=str(ROOT / "backend/data/fastembed-cache"),
    )
    if not settings.llm_api_key:
        print("SKIP: LLM_API_KEY is not configured")
        return 2

    question = "My child can't fall asleep at night. What should I try?"
    gate = InputGate()
    if gate.inspect(question).should_ignore:
        print("FAIL: valid question was rejected by the input gate")
        return 1

    router = IntentRouter(settings)
    try:
        route = await router._provider_route(question, [])
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
        print(f"FAIL: DeepSeek intent tool call raised {type(error).__name__}: {error}")
        if isinstance(error, httpx.HTTPStatusError):
            print(f"provider_response={error.response.text[:500]}")
        return 1
    print(f"intent={route.intent} provider_used={route.provider_used}")
    if route.intent != "parenting" or not route.provider_used:
        print("FAIL: DeepSeek did not select approved knowledge search")
        return 1

    records = json.loads((ROOT / "backend/app/data/approved_knowledge.json").read_text())
    items = [
        ContentItem(**{key: value for key, value in record.items() if key != "source_document"})
        for record in records
    ]
    index = RetrievalIndex(
        settings.rag_top_k,
        settings.rag_min_score,
        min_margin=settings.rag_min_margin,
        semantic_weight=settings.rag_semantic_weight,
        embedder=FastEmbedAdapter(settings.rag_embedding_model, settings.rag_embedding_cache_dir),
    )
    index.rebuild(items)
    retrieved = index.search(route.search_query or question)
    print("candidates=" + " | ".join(result.item.title for result in retrieved))
    if not retrieved:
        print("FAIL: retrieval returned no approved candidates")
        return 1

    safety = SafetyService()
    answer = await AnswerService(settings, safety).compose(question, retrieved, [])
    print(f"selected_source_ids={list(answer.source_ids)}")
    print(f"answer={answer.text}")
    if not answer.source_ids or answer.provider_fallback:
        print("FAIL: grounded DeepSeek answer was not produced")
        return 1
    print("PASS: controlled agentic RAG flow completed")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
