"""Admin video upload media processing & auto-ingest pipeline.

Handles:
1. ``ffprobe`` duration extraction, ``.mov`` -> faststart H.264/AAC ``.mp4`` transcode,
   and 480px JPEG poster thumbnail extraction.
2. Audio extraction (16kHz mono WAV) -> DashScope ``qwen3-asr-flash`` transcription.
3. ``qwen-plus`` structured Markdown summary + trilingual titles + keywords +
   3–5 ``recommend_scenarios``.
4. ``text-embedding-v3`` vector generation + atomic upsert into ``videos_catalog.json``
   and ``videos_embeddings.json`` + immediate ``recommender.invalidate_cache()``.

All external steps fail gracefully so uploads and unit tests never crash when
offline or when ``ffmpeg``/API keys are absent.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import httpx

from minna.domains.catalog import recommender

logger = logging.getLogger("minna.catalog.video_ingest")

DASHSCOPE_ASR_URL = "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
CATEGORY_LABELS_ZH: dict[str, str] = {
    "emotion_behavior": "情绪与行为",
    "adhd_attention": "ADHD 注意力问题",
    "autism_spectrum": "自闭谱系",
    "learning_difficulty": "学习困难",
    "screens_games": "电子产品与游戏",
    "family_relation": "亲子关系",
    "school_issues": "学校问题",
    "adolescence": "青春期",
}


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def probe_video_duration(video_path: Path) -> int | None:
    """Return exact integer duration in seconds via ffprobe, or None if unavailable."""
    if not shutil.which("ffprobe"):
        return None
    try:
        out = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(video_path),
            ],
            stderr=subprocess.DEVNULL,
            timeout=20,
        )
        val = float(out.decode("utf-8", errors="ignore").strip())
        return max(1, int(round(val)))
    except Exception:
        return None


def transcode_mov_to_mp4(src: Path, dst: Path) -> bool:
    """Transcode a .mov file to web-ready faststart H.264/AAC .mp4."""
    if not shutil.which("ffmpeg"):
        return False
    try:
        subprocess.check_call(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(src),
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "23",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-movflags",
                "+faststart",
                str(dst),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=300,
        )
        return dst.is_file() and dst.stat().st_size > 0
    except Exception as exc:
        logger.warning("ffmpeg mov->mp4 transcode failed: %s", exc)
        return False


def extract_poster_jpeg(video_path: Path, poster_path: Path) -> bool:
    """Extract a 480px wide JPEG poster frame (tries t=2s, falls back to t=0s)."""
    if not shutil.which("ffmpeg"):
        return False
    for seek in ("00:00:02", "00:00:00"):
        try:
            subprocess.check_call(
                [
                    "ffmpeg",
                    "-y",
                    "-ss",
                    seek,
                    "-i",
                    str(video_path),
                    "-vframes",
                    "1",
                    "-vf",
                    "scale=480:-2",
                    str(poster_path),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
            )
            if poster_path.is_file() and poster_path.stat().st_size > 0:
                return True
        except Exception:
            continue
    return False


def extract_audio_16k(video_path: Path, wav_path: Path) -> bool:
    """Extract 16kHz mono WAV audio (capped at 180s for fast ASR)."""
    if not shutil.which("ffmpeg"):
        return False
    try:
        subprocess.check_call(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(video_path),
                "-t",
                "180",
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "wav",
                str(wav_path),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
        )
        return wav_path.is_file() and wav_path.stat().st_size > 100
    except Exception:
        return False


def transcribe_audio_dashscope(wav_path: Path) -> tuple[str, str]:
    """Transcribe a WAV file via DashScope qwen3-asr-flash.

    Returns ``(status, transcript_text)`` where status is
    ``"completed" | "no_speech" | "skipped" | "failed"``.
    """
    api_key = _env("DASHSCOPE_API_KEY")
    if not api_key:
        return "skipped", ""
    try:
        raw_bytes = wav_path.read_bytes()
        # Keep payload comfortably under API limits (~8MB).
        if len(raw_bytes) > 7 * 1024 * 1024:
            raw_bytes = raw_bytes[: 7 * 1024 * 1024]
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        payload = {
            "model": "qwen3-asr-flash",
            "input": {
                "messages": [
                    {"role": "system", "content": [{"text": ""}]},
                    {"role": "user", "content": [{"audio": f"data:audio/wav;base64,{b64}"}]},
                ]
            },
            "parameters": {"asr_options": {"enable_itn": True}},
        }
        with httpx.Client(timeout=45.0) as client:
            resp = client.post(
                DASHSCOPE_ASR_URL,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=payload,
            )
            if resp.status_code != 200:
                logger.warning("dashscope ASR status=%s", resp.status_code)
                return "failed", ""
            data = resp.json()
            choices = (data.get("output") or {}).get("choices") or []
            parts: list[str] = []
            for ch in choices:
                for item in (ch.get("message") or {}).get("content") or []:
                    if isinstance(item, dict) and item.get("text"):
                        parts.append(str(item["text"]).strip())
            transcript = " ".join(p for p in parts if p).strip()
            return ("completed" if transcript else "no_speech"), transcript
    except Exception as exc:
        logger.warning("dashscope ASR failed: %s", type(exc).__name__)
        return "failed", ""


def extract_metadata_and_markdown(
    *,
    transcript: str,
    title_zh: str,
    title_en: str,
    category_code: str,
) -> dict[str, Any]:
    """Extract structured Markdown + trilingual metadata + recommend_scenarios via qwen-plus."""
    fallback = {
        "title_zh": title_zh or "育儿示范视频",
        "title_tw": title_zh or "育兒示範影片",
        "title_en": title_en or title_zh or "Parenting Video",
        "summary_zh": (transcript[:120] if transcript else title_zh)[:280],
        "summary_en": (title_en or title_zh)[:280],
        "keywords": [k for k in (category_code, title_zh[:20]) if k],
        "recommend_scenarios": [f"家长咨询关于「{title_zh}」的问题"] if title_zh else [],
        "language": "zh",
        "markdown_summary": (
            f"# {title_zh}\n\n"
            f"- **分类**: {CATEGORY_LABELS_ZH.get(category_code, category_code)}\n"
            + (f"\n## 转写内容\n\n{transcript[:800]}\n" if transcript else "")
        ),
    }
    api_key = _env("DASHSCOPE_API_KEY") or _env("OPENAI_API_KEY")
    if not api_key:
        return fallback

    base_url = _env("DASHSCOPE_BASE_URL", recommender.DEFAULT_DASHSCOPE_BASE).rstrip("/")
    model = _env("LLM_MODEL", recommender.DEFAULT_RERANK_MODEL)
    prompt = (
        "You are a parenting content editor for Dr. Minna. Given a video's title, category, and transcript, "
        "return strict JSON with keys:\n"
        "- title_zh (Simplified Chinese, <=40 chars)\n"
        "- title_tw (Traditional Chinese formal written 書面語, <=40 chars)\n"
        "- title_en (English, <=80 chars)\n"
        "- summary_zh (1-2 sentences Simplified Chinese, <=140 chars)\n"
        "- summary_en (1-2 sentences English, <=180 chars)\n"
        "- language ('zh' | 'yue' | 'en')\n"
        "- keywords (list of 4-8 concise keywords)\n"
        "- recommend_scenarios (list of 3-5 concrete parent situations when this video should be recommended)\n"
        "- markdown_summary (concise structured Markdown with '# 标题', '## 核心要点' bullet list, and '## 适用场景')"
    )
    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "temperature": 0.2,
                    "enable_thinking": False,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": prompt},
                        {
                            "role": "user",
                            "content": json.dumps(
                                {
                                    "title_zh": title_zh,
                                    "title_en": title_en,
                                    "category_code": category_code,
                                    "transcript": transcript[:3500],
                                },
                                ensure_ascii=False,
                            ),
                        },
                    ],
                },
            )
            if resp.status_code != 200:
                return fallback
            parsed = json.loads(resp.json()["choices"][0]["message"]["content"])
            return {
                "title_zh": str(parsed.get("title_zh") or fallback["title_zh"])[:200],
                "title_tw": str(parsed.get("title_tw") or fallback["title_tw"])[:200],
                "title_en": str(parsed.get("title_en") or fallback["title_en"])[:200],
                "summary_zh": str(parsed.get("summary_zh") or fallback["summary_zh"])[:300],
                "summary_en": str(parsed.get("summary_en") or fallback["summary_en"])[:300],
                "language": str(parsed.get("language") or "zh")[:10],
                "keywords": [str(k) for k in (parsed.get("keywords") or fallback["keywords"])][:10],
                "recommend_scenarios": [
                    str(s) for s in (parsed.get("recommend_scenarios") or fallback["recommend_scenarios"])
                ][:5],
                "markdown_summary": str(parsed.get("markdown_summary") or fallback["markdown_summary"]),
            }
    except Exception as exc:
        logger.warning("metadata extraction failed: %s", type(exc).__name__)
        return fallback


def compute_video_embedding(text: str) -> list[float] | None:
    """Compute a DashScope text-embedding-v3 vector for a single video."""
    api_key = _env("DASHSCOPE_API_KEY") or _env("OPENAI_API_KEY")
    if not api_key or not text.strip():
        return None
    base_url = _env("DASHSCOPE_BASE_URL", recommender.DEFAULT_DASHSCOPE_BASE).rstrip("/")
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                f"{base_url}/embeddings",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={"model": recommender.DEFAULT_EMBED_MODEL, "input": text[:2000]},
            )
            if resp.status_code != 200:
                return None
            data = resp.json().get("data") or []
            if data and isinstance(data[0].get("embedding"), list):
                return data[0]["embedding"]
    except Exception as exc:
        logger.warning("embedding computation failed: %s", type(exc).__name__)
    return None


def upsert_video_into_catalog_files(
    entry: dict[str, Any],
    embedding: list[float] | None = None,
) -> bool:
    """Atomically upsert a video entry into videos_catalog.json & videos_embeddings.json."""
    cat_path = Path(_env("MINNA_VIDEO_CATALOG_PATH", recommender.DEFAULT_CATALOG_PATH))
    emb_path = Path(_env("MINNA_VIDEO_EMBEDDINGS_PATH", recommender.DEFAULT_EMBEDDINGS_PATH))
    vid = str(entry.get("video_id") or "").strip()
    if not vid:
        return False

    try:
        cat_path.parent.mkdir(parents=True, exist_ok=True)
        if cat_path.is_file():
            raw = json.loads(cat_path.read_text(encoding="utf-8"))
        else:
            raw = {"schema_version": "1.0", "videos": []}
        videos = raw.get("videos", []) if isinstance(raw, dict) else raw
        videos = [v for v in videos if str(v.get("video_id") or "") != vid]
        videos.append(entry)
        if isinstance(raw, dict):
            raw["videos"] = videos
            out_obj: Any = raw
        else:
            out_obj = videos
        tmp_cat = cat_path.with_suffix(".json.tmp")
        tmp_cat.write_text(json.dumps(out_obj, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_cat, cat_path)

        indexed = False
        if embedding:
            emb_path.parent.mkdir(parents=True, exist_ok=True)
            if emb_path.is_file():
                emb_raw = json.loads(emb_path.read_text(encoding="utf-8"))
            else:
                emb_raw = {"model": recommender.DEFAULT_EMBED_MODEL, "count": 0, "vectors": {}}
            vectors = emb_raw.get("vectors") if isinstance(emb_raw, dict) else {}
            if not isinstance(vectors, dict):
                vectors = {}
            vectors[vid] = embedding
            emb_raw = {
                "model": emb_raw.get("model") or recommender.DEFAULT_EMBED_MODEL,
                "count": len(vectors),
                "vectors": vectors,
            }
            tmp_emb = emb_path.with_suffix(".json.tmp")
            tmp_emb.write_text(json.dumps(emb_raw, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp_emb, emb_path)
            indexed = True

        recommender.invalidate_cache()
        return indexed
    except Exception as exc:
        logger.warning("catalog json upsert failed: %s", exc)
        return False


def remove_video_from_catalog_files(video_id: str) -> None:
    """Remove a deleted video from videos_catalog.json & videos_embeddings.json and invalidate cache."""
    vid = (video_id or "").strip()
    if not vid:
        return
    cat_path = Path(_env("MINNA_VIDEO_CATALOG_PATH", recommender.DEFAULT_CATALOG_PATH))
    emb_path = Path(_env("MINNA_VIDEO_EMBEDDINGS_PATH", recommender.DEFAULT_EMBEDDINGS_PATH))

    try:
        if cat_path.is_file():
            raw = json.loads(cat_path.read_text(encoding="utf-8"))
            videos = raw.get("videos", []) if isinstance(raw, dict) else raw
            filtered = [v for v in videos if str(v.get("video_id") or "") != vid]
            if len(filtered) != len(videos):
                if isinstance(raw, dict):
                    raw["videos"] = filtered
                    out_obj: Any = raw
                else:
                    out_obj = filtered
                tmp = cat_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(out_obj, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(tmp, cat_path)
    except Exception as exc:
        logger.warning("catalog json remove failed: %s", exc)

    try:
        if emb_path.is_file():
            emb_raw = json.loads(emb_path.read_text(encoding="utf-8"))
            vectors = emb_raw.get("vectors") if isinstance(emb_raw, dict) else None
            if isinstance(vectors, dict) and vid in vectors:
                vectors.pop(vid, None)
                emb_raw["count"] = len(vectors)
                tmp = emb_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(emb_raw, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, emb_path)
    except Exception as exc:
        logger.warning("embeddings json remove failed: %s", exc)

    recommender.invalidate_cache()


def run_video_auto_ingest(
    *,
    video_id: str,
    local_video_path: Path,
    s3_key: str,
    poster_s3_key: str | None,
    filename: str,
    category_code: str,
    title_zh: str,
    title_en: str,
    duration_sec: int,
    tmp_dir: Path,
) -> dict[str, Any]:
    """Run ASR -> Markdown/metadata extraction -> embedding -> catalog/embeddings sync."""
    wav_path = tmp_dir / f"{video_id}.wav"
    if extract_audio_16k(local_video_path, wav_path):
        asr_status, transcript = transcribe_audio_dashscope(wav_path)
        wav_path.unlink(missing_ok=True)
    else:
        asr_status, transcript = "no_audio", ""

    meta = extract_metadata_and_markdown(
        transcript=transcript,
        title_zh=title_zh,
        title_en=title_en,
        category_code=category_code,
    )

    entry = {
        "video_id": video_id,
        "rel_path": s3_key.removeprefix("raw/"),
        "s3_key": s3_key,
        "poster_s3_key": poster_s3_key or "",
        "filename": filename,
        "drive_folder": "uploads",
        "app_category_code": category_code,
        "app_category_label_zh": CATEGORY_LABELS_ZH.get(category_code, category_code),
        "tags": [],
        "language": meta["language"],
        "duration_seconds": duration_sec,
        "title_zh": meta["title_zh"],
        "title_tw": meta["title_tw"],
        "title_en": meta["title_en"],
        "summary_zh": meta["summary_zh"],
        "summary_en": meta["summary_en"],
        "keywords": meta["keywords"],
        "recommend_scenarios": meta["recommend_scenarios"],
        "has_transcript": bool(transcript),
        "transcript_source": "admin_upload_asr" if transcript else "admin_upload_meta",
        "markdown_summary": meta["markdown_summary"],
    }
    embedding = compute_video_embedding(recommender.video_embedding_text(entry))
    indexed = upsert_video_into_catalog_files(entry, embedding)
    return {
        "asr_status": asr_status,
        "markdown_summary": meta["markdown_summary"],
        "recommend_scenarios": meta["recommend_scenarios"],
        "embedding_indexed": indexed,
        "title_zh": meta["title_zh"],
        "title_tw": meta["title_tw"],
        "title_en": meta["title_en"],
        "summary_zh": meta["summary_zh"],
        "summary_en": meta["summary_en"],
    }
