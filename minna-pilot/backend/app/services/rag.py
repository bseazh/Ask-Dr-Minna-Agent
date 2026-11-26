from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Protocol

from app.models import ContentItem, VideoItem

SearchItem = ContentItem | VideoItem

TOKEN_PATTERN = re.compile(r"[a-z0-9']+|[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
CJK_TOKEN = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
VECTOR_SIZE = 384
STOPWORDS = {
    "a",
    "about",
    "after",
    "an",
    "and",
    "are",
    "always",
    "at",
    "be",
    "can",
    "could",
    "did",
    "do",
    "does",
    "during",
    "for",
    "from",
    "get",
    "gets",
    "getting",
    "has",
    "have",
    "how",
    "i",
    "if",
    "in",
    "is",
    "it",
    "me",
    "my",
    "of",
    "on",
    "or",
    "should",
    "that",
    "the",
    "their",
    "them",
    "there",
    "this",
    "to",
    "was",
    "we",
    "what",
    "when",
    "where",
    "which",
    "who",
    "why",
    "will",
    "with",
    "would",
    "you",
    "your",
    "name",
}
NON_PARENTING_PATTERNS = (
    r"\bwhat(?:'s| is) your name\b",
    r"\bwho are you\b",
    r"\bwhat can you help me with\b",
    r"\bwhat would you like help with\b",
    r"\bhow can you help\b",
    r"\btell me about yourself\b",
    r"\bi['’]?m dr\.?\s*(?:chau|minna)\b",
    r"\bit sounds as though\b",
    r"你叫(?:什么|咩)名",
    r"你(?:是|係)(?:谁|邊個|谁个)",
    r"你能(?:帮|帮到)(?:什么|咩|我什么)",
    r"介绍(?:下|一下)你自己",
    r"讲(?:下|吓)你自己",
)


def is_non_parenting_prompt(query: str) -> bool:
    return any(re.search(pattern, query.lower()) for pattern in NON_PARENTING_PATTERNS)


def tokens(text: str) -> list[str]:
    return TOKEN_PATTERN.findall(text.lower())


def meaningful_tokens(text: str) -> set[str]:
    return {
        token
        for token in tokens(text)
        if CJK_TOKEN.fullmatch(token) or (token not in STOPWORDS and len(token) > 2)
    }


def vectorise(text: str) -> list[float]:
    """Deterministic fallback used by tests and explicit offline configuration."""
    vector = [0.0] * VECTOR_SIZE
    for token in tokens(text):
        digest = hashlib.blake2b(token.encode(), digest_size=8).digest()
        raw = int.from_bytes(digest, "big")
        index = raw % VECTOR_SIZE
        sign = -1.0 if raw & 1 else 1.0
        vector[index] += sign
    magnitude = math.sqrt(sum(value * value for value in vector))
    return [value / magnitude for value in vector] if magnitude else vector


def cosine(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


class EmbeddingAdapter(Protocol):
    name: str

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class HashEmbeddingAdapter:
    name = "hash"

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [vectorise(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return vectorise(text)


class FastEmbedAdapter:
    def __init__(self, model_name: str, cache_dir: str) -> None:
        from fastembed import TextEmbedding

        Path(cache_dir).mkdir(parents=True, exist_ok=True)
        self._model = TextEmbedding(model_name=model_name, cache_dir=cache_dir)
        self.name = model_name

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._model.passage_embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        vectors = list(self._model.query_embed(text))
        return vectors[0].tolist() if vectors else []


def retrieval_text(item: SearchItem) -> str:
    # Retrieval cues stay concise. The full guidance and limitations are supplied
    # only after a document has been selected.
    parts = [
        getattr(item, "title", ""),
        getattr(item, "category", ""),
        getattr(item, "when_to_use", ""),
    ]
    if getattr(item, "kind", "") == "video":
        parts.extend(
            (
                getattr(item, "summary", ""),
                getattr(item, "example_questions", ""),
                getattr(item, "age_range", ""),
            )
        )
    text = " ".join(part.strip() for part in parts if part.strip())
    return text or item.search_text


@dataclass(frozen=True, slots=True)
class RetrievedItem:
    item: SearchItem
    score: float
    semantic_score: float = 0.0
    lexical_score: float = 0.0


@dataclass(frozen=True, slots=True)
class _Entry:
    item: SearchItem
    text: str
    vector: list[float]
    token_counts: Counter[str]


class RetrievalIndex:
    def __init__(
        self,
        top_k: int,
        min_score: float,
        *,
        min_margin: float = 0.0,
        semantic_weight: float = 0.72,
        embedder: EmbeddingAdapter | None = None,
        eligible_kind: str = "guidance",
        language_fallback: bool = True,
    ) -> None:
        self.top_k = top_k
        self.min_score = min_score
        self.min_margin = min_margin
        self.semantic_weight = semantic_weight
        self.embedder = embedder or HashEmbeddingAdapter()
        self.eligible_kind = eligible_kind
        self.language_fallback = language_fallback
        self._entries: list[_Entry] = []
        self._document_frequency: Counter[str] = Counter()
        self._average_document_length = 0.0
        self._lock = Lock()

    def rebuild(self, items: list[SearchItem]) -> None:
        eligible = [item for item in items if item.kind == self.eligible_kind]
        texts = [retrieval_text(item) for item in eligible]
        vectors = self.embedder.embed_documents(texts) if texts else []
        entries = [
            _Entry(
                item=item,
                text=text,
                vector=vector,
                token_counts=Counter(meaningful_tokens(text)),
            )
            for item, text, vector in zip(eligible, texts, vectors, strict=True)
        ]
        document_frequency: Counter[str] = Counter()
        for entry in entries:
            document_frequency.update(entry.token_counts.keys())
        average_length = (
            sum(sum(entry.token_counts.values()) for entry in entries) / len(entries)
            if entries
            else 0.0
        )
        with self._lock:
            self._entries = entries
            self._document_frequency = document_frequency
            self._average_document_length = average_length

    def search(self, query: str, language: str | None = None) -> list[RetrievedItem]:
        if is_non_parenting_prompt(query):
            return []
        query_terms = meaningful_tokens(query)
        if not query_terms:
            return []
        query_vector = self.embedder.embed_query(query)
        if not query_vector:
            return []
        with self._lock:
            entries = list(self._entries)
        if language is not None:
            scoped = [
                entry
                for entry in entries
                if getattr(entry.item, "language", None) == language
            ]
            # An empty language catalogue falls back to the whole corpus so a
            # zh/yue parent still gets honest retrieval against en videos
            # (and no-match handling when the score is below threshold).
            if scoped or self.language_fallback is False:
                entries = scoped
        if not entries:
            return []
        document_frequency: Counter[str] = Counter()
        total_length = 0
        for entry in entries:
            document_frequency.update(entry.token_counts.keys())
            total_length += sum(entry.token_counts.values())
        average_length = total_length / len(entries)

        lexical_raw = [
            self._bm25(entry, query_terms, document_frequency, len(entries), average_length)
            for entry in entries
        ]
        lexical_max = max(lexical_raw, default=0.0)
        scored: list[RetrievedItem] = []
        for entry, lexical in zip(entries, lexical_raw, strict=True):
            semantic = max(0.0, cosine(query_vector, entry.vector))
            lexical_normalised = lexical / lexical_max if lexical_max else 0.0
            score = self.semantic_weight * semantic + (1 - self.semantic_weight) * lexical_normalised
            scored.append(
                RetrievedItem(
                    item=entry.item,
                    score=score,
                    semantic_score=semantic,
                    lexical_score=lexical_normalised,
                )
            )

        ranked = sorted(scored, key=lambda value: value.score, reverse=True)
        if not ranked or ranked[0].score < self.min_score:
            return []
        if (
            self.min_margin > 0
            and len(ranked) > 1
            and ranked[0].score - ranked[1].score < self.min_margin
            and ranked[0].lexical_score == 0
        ):
            return []
        return [result for result in ranked[: self.top_k] if result.score >= self.min_score]

    @staticmethod
    def _bm25(
        entry: _Entry,
        query_terms: set[str],
        document_frequency: Counter[str],
        document_count: int,
        average_length: float,
    ) -> float:
        if not average_length:
            return 0.0
        k1 = 1.5
        b = 0.75
        document_length = sum(entry.token_counts.values())
        score = 0.0
        for term in query_terms:
            frequency = entry.token_counts.get(term, 0)
            if not frequency:
                continue
            occurrences = document_frequency.get(term, 0)
            inverse_document_frequency = math.log(
                1 + (document_count - occurrences + 0.5) / (occurrences + 0.5)
            )
            denominator = frequency + k1 * (
                1 - b + b * document_length / average_length
            )
            score += inverse_document_frequency * frequency * (k1 + 1) / denominator
        return score
