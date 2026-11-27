from __future__ import annotations

import json
from pathlib import Path

KNOWLEDGE_PATH = Path(__file__).parents[1] / "app" / "data" / "approved_knowledge.json"


def test_approved_knowledge_contains_all_faq_pairs() -> None:
    records = json.loads(KNOWLEDGE_PATH.read_text())

    assert len(records) == 78
    assert len({record["id"] for record in records}) == len(records)
    assert {record["kind"] for record in records} == {"guidance"}
    assert all(record["source_document"].endswith(".docx") for record in records)
    assert all(len(record["guidance"]) >= 10 for record in records)
