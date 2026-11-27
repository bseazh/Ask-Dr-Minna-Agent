"""Extract approved FAQ pairs from Dr. Chau's DOCX source bundle."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from docx import Document


CATEGORY_RULES = (
    ("ADHD", "ADHD and attention"),
    ("Executive Function", "Executive function"),
    ("Sleep", "Sleep and routines"),
    ("Separation Anxiety", "Separation anxiety"),
    ("Anxious Child", "School anxiety"),
    ("Back to School", "School anxiety"),
    ("Homework", "Homework and learning"),
    ("Academic Pressure", "Academic pressure"),
    ("Pre-Exam", "Exams and study skills"),
    ("Discipline", "Co-regulation and limits"),
    ("Screen Time", "Screen time"),
    ("Sibling", "Sibling relationships"),
    ("Friendships", "Friendships"),
    ("Calm Is Contagious", "Big feelings and de-escalation"),
    ("When to Worry", "Youth mental health"),
)


def clean(value: str) -> str:
    value = value.replace("\u200b", "").replace("\ufeff", "")
    return re.sub(r"\s+", " ", value).strip()


def article_title(path: Path, paragraphs: list[str]) -> str:
    title = paragraphs[0]
    if title.lower().startswith("article: "):
        title = title[9:]
    return clean(title.lstrip("# "))


def category_for(title: str) -> str:
    for marker, category in CATEGORY_RULES:
        if marker.lower() in title.lower():
            return category
    return "Parenting guidance"


def faq_pairs(paragraphs: list[str]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for index, paragraph in enumerate(paragraphs):
        if not paragraph.startswith("Q:"):
            continue
        question = clean(paragraph[2:])
        answer = ""
        for candidate in paragraphs[index + 1 :]:
            if candidate.startswith("A:"):
                answer = clean(candidate[2:])
                break
            if candidate.startswith("Q:"):
                break
        if question and answer:
            pairs.append((question, answer))
    return pairs


def build(source_dir: Path) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    for path in sorted(source_dir.glob("*.docx")):
        if "System Prompt" in path.name:
            continue
        paragraphs = [clean(paragraph.text) for paragraph in Document(path).paragraphs if clean(paragraph.text)]
        title = article_title(path, paragraphs)
        category = category_for(title)
        for question, answer in faq_pairs(paragraphs):
            record_id = str(uuid5(NAMESPACE_URL, f"dr-chau-approved:{path.name}:{question}"))
            records.append(
                {
                    "id": record_id,
                    "kind": "guidance",
                    "title": question,
                    "category": category,
                    "guidance": answer,
                    "when_to_use": f"{title}. Parent question: {question}",
                    "limitations": (
                        "Approved educational guidance from Dr. Chau. Do not diagnose, prescribe, "
                        "or replace qualified professional support. Use the fixed safety response "
                        "for urgent or high-risk concerns."
                    ),
                    "source_document": path.name,
                }
            )
    return records


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source_dir", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    records = build(args.source_dir)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(records, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {len(records)} approved FAQ records to {args.output}")


if __name__ == "__main__":
    main()
