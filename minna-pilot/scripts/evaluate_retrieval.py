from __future__ import annotations

# ruff: noqa: I001

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.rag import FastEmbedAdapter, RetrievalIndex


CASES = (
    (
        "My child always gets upset during the night.",
        ("sleep", "bedtime", "nightmare"),
    ),
    (
        "My child melts down when I take away the tablet.",
        ("tablet", "screen"),
    ),
    (
        "My child cannot get started on homework after school.",
        ("homework", "battery"),
    ),
    (
        "My toddler cries every time I leave at school.",
        ("drop", "separation", "goodbye"),
    ),
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate approved-knowledge retrieval cases")
    parser.add_argument("--cache-dir", default=str(ROOT / "backend/data/fastembed-cache"))
    args = parser.parse_args()

    records = json.loads((ROOT / "backend/app/data/approved_knowledge.json").read_text())
    items = [SimpleNamespace(**record) for record in records]
    index = RetrievalIndex(
        top_k=3,
        min_score=0,
        min_margin=0,
        semantic_weight=0.72,
        embedder=FastEmbedAdapter("BAAI/bge-small-en-v1.5", args.cache_dir),
    )
    index.rebuild(items)

    failures = 0
    for query, expected_terms in CASES:
        results = index.search(query)
        titles = [result.item.title.lower() for result in results]
        matched = any(term in title for title in titles for term in expected_terms)
        failures += int(not matched)
        print(f"{'PASS' if matched else 'FAIL'} | {query}")
        for result in results:
            print(
                f"  {result.score:.3f} semantic={result.semantic_score:.3f} "
                f"lexical={result.lexical_score:.3f} | {result.item.title}"
            )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
