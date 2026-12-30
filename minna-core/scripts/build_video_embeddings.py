#!/usr/bin/env python3
"""Precompute DashScope text-embedding-v3 vectors for videos_catalog.json.

Usage:
    PYTHONPATH=minna-core DASHSCOPE_API_KEY=... python3 minna-core/scripts/build_video_embeddings.py \
        --catalog /opt/minna-hk/gdrive-videos/videos_catalog.json \
        --output /opt/minna-hk/gdrive-videos/videos_embeddings.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import httpx

from minna.domains.catalog.recommender import (
    DEFAULT_CATALOG_PATH,
    DEFAULT_DASHSCOPE_BASE,
    DEFAULT_EMBED_MODEL,
    DEFAULT_EMBEDDINGS_PATH,
    is_eligible_video,
    video_embedding_text,
)

# DashScope OpenAI-compatible embeddings endpoint accepts at most 10 inputs per batch.
BATCH_SIZE = 10


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Precompute embeddings for videos_catalog.json.")
    parser.add_argument("--catalog", default=DEFAULT_CATALOG_PATH)
    parser.add_argument("--output", default=DEFAULT_EMBEDDINGS_PATH)
    parser.add_argument("--model", default=DEFAULT_EMBED_MODEL)
    args = parser.parse_args(argv)

    api_key = os.environ.get("DASHSCOPE_API_KEY", "").strip() or os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        print("ERROR: DASHSCOPE_API_KEY (or OPENAI_API_KEY) is required", file=sys.stderr)
        return 1

    base_url = os.environ.get("DASHSCOPE_BASE_URL", DEFAULT_DASHSCOPE_BASE).strip().rstrip("/")
    raw = json.loads(Path(args.catalog).read_text(encoding="utf-8"))
    videos = raw.get("videos", raw) if isinstance(raw, dict) else raw
    eligible = [v for v in videos if is_eligible_video(v) and v.get("video_id")]

    vectors: dict[str, list[float]] = {}
    with httpx.Client(timeout=30.0) as client:
        for i in range(0, len(eligible), BATCH_SIZE):
            batch = eligible[i : i + BATCH_SIZE]
            texts = [video_embedding_text(v)[:2000] for v in batch]
            resp = client.post(
                f"{base_url}/embeddings",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={"model": args.model, "input": texts},
            )
            resp.raise_for_status()
            data = resp.json().get("data") or []
            for v, item in zip(batch, data):
                vectors[str(v["video_id"])] = item["embedding"]

    out_path = Path(args.output)
    tmp_path = out_path.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps({"model": args.model, "count": len(vectors), "vectors": vectors}, ensure_ascii=False),
        encoding="utf-8",
    )
    os.replace(tmp_path, out_path)
    print(f"Wrote {len(vectors)} embeddings ({args.model}) to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
