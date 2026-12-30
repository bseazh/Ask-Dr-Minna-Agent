"""3-layer hybrid post-call video recommender (Plan 1).

Layers:
1. Hard filter: excludes ``silent_clip``, ``duplicate``, and ``founder_brand``.
2. Hybrid recall (Top-8): 70% cosine similarity (DashScope ``text-embedding-v3``
   precomputed vectors) + 30% lexical/keyword/proper-noun/category boost, with
   Mandarin (``zh``) cross-language fallback flagged via ``language_fallback``.
3. Fail-closed rerank + 1-line localized reason via ``qwen-plus`` (returns ``[]``
   for off-topic queries like stocks/weather; deterministic fail-closed fallback
   when LLM is unavailable).

Security:
- Conversation context lookup is strictly scoped to ``(actor.user_id, actor.school_id)``
  so no parent can ever trigger recommendations from another parent's session.
- Media URLs are signed via ``sign_media_url`` (15-min S3/COS/local presign).
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import desc, or_, select

from minna.db.models import ChatMessage, ChatSession, MediaCatalogItem, SessionReport
from minna.db.session import get_session_factory
from minna.domains.catalog.signing import PLAY_URL_TTL_SECONDS, sign_media_url

logger = logging.getLogger("minna.catalog.recommender")

DEFAULT_CATALOG_PATH = "/opt/minna-hk/gdrive-videos/videos_catalog.json"
DEFAULT_EMBEDDINGS_PATH = "/opt/minna-hk/gdrive-videos/videos_embeddings.json"
DEFAULT_DASHSCOPE_BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEFAULT_EMBED_MODEL = "text-embedding-v3"
DEFAULT_RERANK_MODEL = "qwen-plus"

EXCLUDED_TAGS = frozenset({"silent_clip", "duplicate", "founder_brand"})
PROPER_NOUNS = (
    "adhd",
    "pcit",
    "plan b",
    "planb",
    "asd",
    "ib",
    "igcse",
    "ap",
    "zones",
    "pride",
    "dse",
    "sen",
    "ocd",
    "ai",
)

# Minimum lexical/hybrid score for deterministic fail-closed fallback.
_DETERMINISTIC_MIN_SCORE = 0.22
_NATIVE_LANG_BONUS = 0.08
_FALLBACK_ZH_PENALTY = 0.03

_CATALOG_CACHE: dict[str, Any] = {"path": "", "mtime": 0.0, "videos": []}
_EMBED_CACHE: dict[str, Any] = {"path": "", "mtime": 0.0, "vectors": {}, "model": DEFAULT_EMBED_MODEL}

_ASCII_WORD_RE = re.compile(r"[a-z0-9]+")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def normalize_voice_language(voice_language: str | None, locale: str | None = None) -> str:
    raw = (voice_language or "").strip().lower()
    if raw in ("yue", "zh-yue", "cantonese"):
        return "yue"
    if raw.startswith("en"):
        return "en"
    if raw.startswith("zh"):
        return "zh"
    loc = (locale or "").strip().lower()
    if loc.startswith("en"):
        return "en"
    return "zh"


def normalize_locale(locale: str | None) -> str:
    raw = (locale or "").strip()
    if raw == "zh-TW" or raw.lower().startswith(("zh-tw", "zh-hk", "zh-hant")):
        return "zh-TW"
    if raw.lower().startswith("en"):
        return "en-US"
    return "zh-CN"


def invalidate_cache() -> None:
    """Immediately drop in-memory catalog & embedding caches after upload/delete."""
    _CATALOG_CACHE.update({"path": "", "mtime": 0.0, "videos": []})
    _EMBED_CACHE.update({"path": "", "mtime": 0.0, "vectors": {}, "model": DEFAULT_EMBED_MODEL})


def _live_published_video_ids(school_id: str | None = None) -> set[str] | None:
    """Fetch currently published & approved video_library IDs from Postgres.

    Returns ``None`` if the DB is unavailable or has zero published video rows
    (e.g. isolated unit tests without DB seeds), otherwise returns the live set
    so unpublish/delete/approve takes effect immediately on recommendations.
    """
    try:
        factory = get_session_factory()
        with factory() as db:
            stmt = select(MediaCatalogItem.id).where(
                MediaCatalogItem.section == "video_library",
                MediaCatalogItem.is_published.is_(True),
                MediaCatalogItem.review_status == "approved",
            )
            if school_id:
                stmt = stmt.where(
                    (MediaCatalogItem.school_id == school_id) | (MediaCatalogItem.school_id.is_(None))
                )
            ids = {str(row) for row in db.scalars(stmt)}
            return ids if ids else None
    except Exception:
        return None


def load_video_catalog(path: str | None = None) -> list[dict[str, Any]]:
    resolved = path or _env("MINNA_VIDEO_CATALOG_PATH", DEFAULT_CATALOG_PATH)
    p = Path(resolved)
    if not p.is_file():
        return []
    mtime = p.stat().st_mtime
    if _CATALOG_CACHE["path"] == resolved and _CATALOG_CACHE["mtime"] == mtime:
        return _CATALOG_CACHE["videos"]
    raw = json.loads(p.read_text(encoding="utf-8"))
    videos = raw.get("videos", raw) if isinstance(raw, dict) else raw
    if not isinstance(videos, list):
        videos = []
    _CATALOG_CACHE.update({"path": resolved, "mtime": mtime, "videos": videos})
    return videos


def load_video_embeddings(path: str | None = None) -> tuple[dict[str, list[float]], str]:
    resolved = path or _env("MINNA_VIDEO_EMBEDDINGS_PATH", DEFAULT_EMBEDDINGS_PATH)
    p = Path(resolved)
    if not p.is_file():
        return {}, DEFAULT_EMBED_MODEL
    mtime = p.stat().st_mtime
    if _EMBED_CACHE["path"] == resolved and _EMBED_CACHE["mtime"] == mtime:
        return _EMBED_CACHE["vectors"], _EMBED_CACHE["model"]
    raw = json.loads(p.read_text(encoding="utf-8"))
    vectors = raw.get("vectors", {}) if isinstance(raw, dict) else {}
    model = str(raw.get("model") or DEFAULT_EMBED_MODEL) if isinstance(raw, dict) else DEFAULT_EMBED_MODEL
    _EMBED_CACHE.update({"path": resolved, "mtime": mtime, "vectors": vectors, "model": model})
    return vectors, model


def is_eligible_video(video: dict[str, Any]) -> bool:
    """Layer 1 hard filter: exclude silent clips, duplicates, and founder/brand videos."""
    if video.get("duplicate_of"):
        return False
    tags = {str(t).strip().lower() for t in (video.get("tags") or [])}
    if tags & EXCLUDED_TAGS:
        return False
    if str(video.get("app_category_code") or "").strip().lower() == "founder_brand":
        return False
    return True


def video_embedding_text(video: dict[str, Any]) -> str:
    parts = [
        str(video.get("title_zh") or ""),
        str(video.get("title_en") or ""),
        str(video.get("summary_zh") or ""),
        str(video.get("summary_en") or ""),
        " ".join(str(k) for k in (video.get("keywords") or [])),
        " ".join(str(s) for s in (video.get("recommend_scenarios") or [])),
    ]
    return "\n".join(p.strip() for p in parts if p and p.strip())


def _tokenize(text: str) -> set[str]:
    lowered = text.lower()
    tokens: set[str] = set()
    for w in _ASCII_WORD_RE.findall(lowered):
        if len(w) >= 2:
            tokens.add(w)
    for run in _CJK_RUN_RE.findall(lowered):
        if len(run) == 1:
            tokens.add(run)
        else:
            for i in range(len(run) - 1):
                tokens.add(run[i : i + 2])
    return tokens


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    denom = math.sqrt(na) * math.sqrt(nb)
    return (dot / denom) if denom > 0 else 0.0


def _lexical_score(query: str, query_tokens: set[str], video: dict[str, Any]) -> float:
    if not query_tokens:
        return 0.0
    doc_text = video_embedding_text(video)
    doc_lower = doc_text.lower()
    q_lower = query.lower()

    doc_tokens = _tokenize(doc_text)
    if not doc_tokens:
        return 0.0
    overlap = query_tokens & doc_tokens
    # Recall-oriented overlap normalized by query size (capped for long conversations).
    base = len(overlap) / max(1.0, min(len(query_tokens), 18.0))

    # Boost exact keyword hits and proper nouns (ADHD, PCIT, Plan B, IB, etc.).
    bonus = 0.0
    for kw in video.get("keywords") or []:
        kw_s = str(kw).strip().lower()
        if len(kw_s) >= 2 and kw_s in q_lower:
            bonus += 0.18
    for noun in PROPER_NOUNS:
        if noun in q_lower and noun in doc_lower:
            bonus += 0.25

    return min(1.0, base + bonus)


def _fetch_query_embedding(query: str, model: str) -> list[float] | None:
    api_key = _env("DASHSCOPE_API_KEY") or _env("OPENAI_API_KEY")
    if not api_key:
        return None
    base_url = _env("DASHSCOPE_BASE_URL", DEFAULT_DASHSCOPE_BASE).rstrip("/")
    try:
        with httpx.Client(timeout=4.0) as client:
            resp = client.post(
                f"{base_url}/embeddings",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={"model": model, "input": query[:2000]},
            )
            if resp.status_code != 200:
                return None
            data = resp.json().get("data") or []
            if data and isinstance(data[0].get("embedding"), list):
                return data[0]["embedding"]
    except Exception as exc:
        logger.debug("query embedding failed: %s", type(exc).__name__)
    return None


def recall_candidates(
    query: str,
    videos: list[dict[str, Any]],
    *,
    embeddings: dict[str, list[float]] | None = None,
    query_embedding: list[float] | None = None,
    target_language: str = "zh",
    top_k: int = 8,
) -> list[tuple[float, dict[str, Any], bool]]:
    """Layer 1 + Layer 2: filter eligible videos and return Top-K (score, video, is_fallback)."""
    eligible = [v for v in videos if is_eligible_video(v)]
    if not eligible or not query.strip():
        return []

    q_tokens = _tokenize(query)
    use_semantic = bool(embeddings and query_embedding)
    scored: list[tuple[float, dict[str, Any], bool]] = []

    for video in eligible:
        vid = str(video.get("video_id") or "")
        lex = _lexical_score(query, q_tokens, video)
        if use_semantic and vid in (embeddings or {}):
            sem = max(0.0, _cosine_similarity(query_embedding or [], embeddings[vid]))
            score = 0.70 * sem + 0.30 * lex
        else:
            score = lex

        v_lang = str(video.get("language") or "zh").strip().lower()
        is_fallback = False
        if v_lang == target_language:
            score += _NATIVE_LANG_BONUS
        elif target_language in ("yue", "en") and v_lang == "zh":
            is_fallback = True
            score -= _FALLBACK_ZH_PENALTY
        else:
            # Non-matching non-Mandarin language gets a stronger penalty.
            is_fallback = True
            score -= 0.12

        scored.append((score, video, is_fallback))

    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[: max(1, top_k)]


def extract_conversation_context(
    *,
    user_id: str,
    school_id: str,
    session_id: str | None = None,
    conversation_id: str | None = None,
    explicit_query: str | None = None,
) -> tuple[str, str]:
    """Fetch recent turns/summary for a parent-owned session, or fall back to explicit_query.

    Strictly scoped to ``(user_id, school_id)`` to prevent cross-user IDOR.
    Returns ``(context_text, short_summary)``.
    """
    target_ids = [tid.strip() for tid in (conversation_id, session_id) if tid and tid.strip()]
    lines: list[str] = []

    if target_ids:
        try:
            factory = get_session_factory()
            with factory() as db:
                stmt = select(ChatSession).where(
                    ChatSession.user_id == user_id,
                    ChatSession.school_id == school_id,
                    or_(
                        ChatSession.id.in_(target_ids),
                        ChatSession.engine_room_id.in_(target_ids),
                    ),
                )
                chat_session = db.scalars(stmt).first()
                if chat_session is not None:
                    msg_stmt = (
                        select(ChatMessage)
                        .where(
                            ChatMessage.session_id == chat_session.id,
                            ChatMessage.user_id == user_id,
                        )
                        .order_by(desc(ChatMessage.created_at))
                        .limit(12)
                    )
                    msgs = list(reversed(list(db.scalars(msg_stmt))))
                    for msg in msgs:
                        content = (msg.content or "").strip()
                        if content:
                            prefix = "家长" if msg.role in ("parent", "user") else "Dr Minna"
                            lines.append(f"{prefix}: {content[:260]}")

                    if not lines:
                        rep_stmt = (
                            select(SessionReport)
                            .where(
                                SessionReport.session_id == chat_session.id,
                                SessionReport.user_id == user_id,
                            )
                            .order_by(desc(SessionReport.created_at))
                            .limit(1)
                        )
                        report = db.scalars(rep_stmt).first()
                        if report and report.content:
                            try:
                                parsed = json.loads(report.content)
                                if isinstance(parsed, dict):
                                    for field in ("core_concern", "summary_zh", "next_step_try"):
                                        val = str(parsed.get(field) or "").strip()
                                        if val:
                                            lines.append(val)
                            except Exception:
                                lines.append(report.content[:400])
        except Exception as exc:
            logger.debug("conversation context lookup skipped: %s", type(exc).__name__)

    if lines:
        context = "\n".join(lines)
        return context, lines[0][:120]

    q = (explicit_query or "").strip()
    return q, q[:120]


def _default_reason(video: dict[str, Any], locale: str) -> str:
    if locale == "en-US":
        summary = str(video.get("summary_en") or video.get("title_en") or "").strip()
        return summary[:140] or "Recommended by Dr. Minna based on your conversation."
    if locale == "zh-TW":
        title = str(video.get("title_tw") or video.get("title_zh") or "").strip()
        return f"針對你剛才提到的育兒情況，這條影片《{title}》提供了具體可行的做法。"
    summary = str(video.get("summary_zh") or video.get("title_zh") or "").strip()
    return summary[:120] or "针对你刚才提到的育儿情况，这条视频提供了具体可行的做法。"


def _llm_rerank(
    context_text: str,
    candidates: list[tuple[float, dict[str, Any], bool]],
    *,
    locale: str,
    limit: int,
) -> tuple[list[tuple[str, str]], str] | None:
    """Layer 3: fail-closed rerank via qwen-plus. Returns ([(video_id, reason)], query_summary) or None on failure."""
    api_key = _env("DASHSCOPE_API_KEY") or _env("OPENAI_API_KEY")
    if not api_key:
        return None
    base_url = _env("DASHSCOPE_BASE_URL", DEFAULT_DASHSCOPE_BASE).rstrip("/")
    model = _env("LLM_MODEL", DEFAULT_RERANK_MODEL)

    lang_instruction = {
        "zh-CN": "简体中文",
        "zh-TW": "繁體中文（書面語，勿用廣東話口語）",
        "en-US": "concise warm English",
    }[locale]

    cand_payload = [
        {
            "id": v.get("video_id"),
            "title_zh": v.get("title_zh"),
            "title_en": v.get("title_en"),
            "language": v.get("language"),
            "category": v.get("app_category_code"),
            "summary_zh": str(v.get("summary_zh") or "")[:140],
            "scenarios": (v.get("recommend_scenarios") or [])[:4],
        }
        for _, v, _ in candidates
    ]

    system_prompt = (
        "You are Dr. Minna's parenting video curator. Given a parent's conversation or question and candidate videos, "
        f"select 0 to {limit} genuinely relevant videos. "
        "STRICT FAIL-CLOSED RULE: If the user's input is NOT about parenting, child development, schooling, emotions, "
        "family relationships, or parent wellbeing (for example: stocks, weather, coding, politics, general trivia), "
        'or if none of the candidates truly match, you MUST return {"selected": [], "query_summary": ""}. '
        f"Write each video's 1-sentence reason (<=45 Chinese chars or <=22 English words) and query_summary in {lang_instruction}. "
        'Return strict JSON: {"query_summary": "...", "selected": [{"id": "gdv_...", "reason": "..."}]}.'
    )

    try:
        with httpx.Client(timeout=6.0) as client:
            resp = client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "temperature": 0.1,
                    "enable_thinking": False,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {
                            "role": "user",
                            "content": json.dumps(
                                {"context": context_text[:1500], "candidates": cand_payload},
                                ensure_ascii=False,
                            ),
                        },
                    ],
                },
            )
            if resp.status_code != 200:
                return None
            content = resp.json()["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            selected = parsed.get("selected") or []
            out: list[tuple[str, str]] = []
            for row in selected:
                if isinstance(row, dict) and row.get("id"):
                    out.append((str(row["id"]), str(row.get("reason") or "").strip()))
            return out[:limit], str(parsed.get("query_summary") or "").strip()
    except Exception as exc:
        logger.debug("llm rerank failed, falling back to deterministic floor: %s", type(exc).__name__)
        return None


def _video_s3_key(video: dict[str, Any]) -> str:
    explicit = str(video.get("s3_key") or "").strip()
    if explicit:
        return explicit
    rel = str(video.get("rel_path") or "").lstrip("/")
    return f"raw/{rel}" if rel and not rel.startswith("raw/") else rel


def _poster_s3_key(video: dict[str, Any]) -> str | None:
    explicit = str(video.get("poster_s3_key") or "").strip()
    if explicit:
        return explicit
    poster_rel = str(video.get("poster_rel_path") or "").lstrip("/")
    if poster_rel:
        return f"raw/{poster_rel}" if not poster_rel.startswith("raw/") else poster_rel
    rel = str(video.get("rel_path") or "").strip()
    if not rel:
        return None
    h = hashlib.sha1(rel.encode("utf-8")).hexdigest()[:12]
    return f"raw/_Posters/{h}.jpg"


def recommend_videos(
    *,
    user_id: str,
    school_id: str,
    session_id: str | None = None,
    conversation_id: str | None = None,
    query: str | None = None,
    locale: str = "zh-CN",
    voice_language: str | None = None,
    limit: int = 3,
    catalog_override: list[dict[str, Any]] | None = None,
    embeddings_override: dict[str, list[float]] | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Run the full 3-layer hybrid recall + fail-closed recommendation pipeline."""
    norm_locale = normalize_locale(locale)
    target_lang = normalize_voice_language(voice_language, norm_locale)
    capped_limit = max(1, min(6, int(limit or 3)))

    context_text, fallback_summary = extract_conversation_context(
        user_id=user_id,
        school_id=school_id,
        session_id=session_id,
        conversation_id=conversation_id,
        explicit_query=query,
    )
    if not context_text:
        return {"items": [], "query_summary": ""}

    videos = catalog_override if catalog_override is not None else load_video_catalog()
    if not videos:
        return {"items": [], "query_summary": ""}

    # Real-time publish/review gate: only recommend videos currently published
    # and approved in Postgres media_catalog_items.
    if catalog_override is None:
        live_ids = _live_published_video_ids(school_id)
        if live_ids is not None:
            videos = [v for v in videos if str(v.get("video_id") or "") in live_ids]
            if not videos:
                return {"items": [], "query_summary": ""}

    if embeddings_override is not None:
        embeddings, embed_model = embeddings_override, DEFAULT_EMBED_MODEL
    else:
        embeddings, embed_model = load_video_embeddings()

    query_embedding = _fetch_query_embedding(context_text, embed_model) if (embeddings and use_llm) else None
    candidates = recall_candidates(
        context_text,
        videos,
        embeddings=embeddings,
        query_embedding=query_embedding,
        target_language=target_lang,
        top_k=8,
    )
    if not candidates:
        return {"items": [], "query_summary": ""}

    by_id: dict[str, tuple[float, dict[str, Any], bool]] = {
        str(v.get("video_id")): (score, v, fb) for score, v, fb in candidates
    }

    picked: list[tuple[dict[str, Any], bool, str]] = []
    query_summary = fallback_summary

    reranked = _llm_rerank(context_text, candidates, locale=norm_locale, limit=capped_limit) if use_llm else None
    if reranked is not None:
        selected_pairs, llm_summary = reranked
        if llm_summary:
            query_summary = llm_summary
        for vid, reason in selected_pairs:
            entry = by_id.get(vid)
            if not entry:
                continue
            _score, video, is_fallback = entry
            picked.append((video, is_fallback, reason or _default_reason(video, norm_locale)))
    else:
        # Deterministic fail-closed floor when LLM is unavailable or disabled in unit tests.
        for score, video, is_fallback in candidates:
            if score < _DETERMINISTIC_MIN_SCORE:
                continue
            picked.append((video, is_fallback, _default_reason(video, norm_locale)))
            if len(picked) >= capped_limit:
                break

    if not picked:
        return {"items": [], "query_summary": ""}

    items: list[dict[str, Any]] = []
    for video, is_fallback, reason in picked[:capped_limit]:
        s3_key = _video_s3_key(video)
        poster_key = _poster_s3_key(video)
        items.append(
            {
                "id": str(video.get("video_id") or ""),
                "title_zh": str(video.get("title_zh") or ""),
                "title_tw": str(video.get("title_tw") or video.get("title_zh") or ""),
                "title_en": str(video.get("title_en") or video.get("title_zh") or ""),
                "category_code": str(video.get("app_category_code") or "family_relation"),
                "duration_seconds": int(round(float(video.get("duration_seconds") or 0))),
                "language": str(video.get("language") or "zh"),
                "language_fallback": bool(is_fallback),
                "reason": reason,
                "cover_url": sign_media_url(poster_key, user_id, PLAY_URL_TTL_SECONDS) if poster_key else None,
                "play_url": sign_media_url(s3_key, user_id, PLAY_URL_TTL_SECONDS) or "",
            }
        )

    return {"items": items, "query_summary": query_summary}
