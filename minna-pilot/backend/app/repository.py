from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import ContentItem, UnansweredQuestion, VideoItem


class ContentRepository:
    def list(self, session: Session, *, query: str = "", kind: str = "") -> list[ContentItem]:
        statement = select(ContentItem).order_by(ContentItem.updated_at.desc())
        if kind:
            statement = statement.where(ContentItem.kind == kind)
        if query:
            pattern = f"%{query.strip()}%"
            statement = statement.where(
                or_(
                    ContentItem.title.ilike(pattern),
                    ContentItem.category.ilike(pattern),
                    ContentItem.guidance.ilike(pattern),
                )
            )
        return list(session.scalars(statement))

    def get(self, session: Session, item_id: str) -> ContentItem | None:
        return session.get(ContentItem, item_id)

    def create(self, session: Session, **values: str) -> ContentItem:
        item = ContentItem(**values)
        item.refresh_search_text()
        session.add(item)
        session.commit()
        session.refresh(item)
        return item

    def update(self, session: Session, item: ContentItem, **values: str) -> ContentItem:
        for key, value in values.items():
            setattr(item, key, value)
        item.refresh_search_text()
        session.commit()
        session.refresh(item)
        return item

    def delete(self, session: Session, item: ContentItem) -> None:
        session.delete(item)
        session.commit()

    def list_unanswered(
        self, session: Session, *, query: str = "", status: str = ""
    ) -> list[UnansweredQuestion]:
        statement = select(UnansweredQuestion).order_by(UnansweredQuestion.last_seen.desc())
        if status:
            statement = statement.where(UnansweredQuestion.status == status)
        if query:
            statement = statement.where(UnansweredQuestion.question.ilike(f"%{query.strip()}%"))
        return list(session.scalars(statement))

    def record_unanswered(self, session: Session, question: str) -> UnansweredQuestion:
        normalised = " ".join(question.split()).strip()
        question_hash = hashlib.sha256(normalised.lower().encode("utf-8")).hexdigest()
        item = session.scalar(
            select(UnansweredQuestion).where(UnansweredQuestion.question_hash == question_hash)
        )
        now = datetime.now(UTC)
        if item is None:
            item = UnansweredQuestion(
                question=normalised[:1200],
                question_hash=question_hash,
                first_seen=now,
                last_seen=now,
            )
            session.add(item)
        else:
            item.occurrence_count += 1
            item.last_seen = now
        session.commit()
        session.refresh(item)
        return item

    def update_unanswered_status(
        self, session: Session, item: UnansweredQuestion, status: str
    ) -> UnansweredQuestion:
        item.status = status
        session.commit()
        session.refresh(item)
        return item

    def convert_unanswered(
        self,
        session: Session,
        question: UnansweredQuestion,
        **values: str,
    ) -> tuple[ContentItem, UnansweredQuestion]:
        original_question = " ".join(question.question.split()).strip()[:1200]
        retrieval_cues = values.get("when_to_use", "").strip()
        if original_question.casefold() not in retrieval_cues.casefold():
            retrieval_cues = f"{original_question}\n{retrieval_cues}".strip()[:1200]

        content = ContentItem(kind="guidance", **values)
        content.when_to_use = retrieval_cues
        content.refresh_search_text()
        question.status = "converted"
        session.add(content)
        session.commit()
        session.refresh(content)
        session.refresh(question)
        return content, question

    def upsert(self, session: Session, **values: str) -> ContentItem:
        item = session.get(ContentItem, values["id"])
        if item is None:
            item = ContentItem(**values)
            session.add(item)
        else:
            for key, value in values.items():
                setattr(item, key, value)
        item.refresh_search_text()
        session.commit()
        session.refresh(item)
        return item

    def list_videos(
        self,
        session: Session,
        *,
        query: str = "",
        active_only: bool = False,
    ) -> list[VideoItem]:
        statement = select(VideoItem).order_by(VideoItem.updated_at.desc())
        if active_only:
            statement = statement.where(VideoItem.active.is_(True))
        if query:
            pattern = f"%{query.strip()}%"
            statement = statement.where(
                or_(
                    VideoItem.title.ilike(pattern),
                    VideoItem.category.ilike(pattern),
                    VideoItem.summary.ilike(pattern),
                    VideoItem.when_to_use.ilike(pattern),
                    VideoItem.example_questions.ilike(pattern),
                )
            )
        return list(session.scalars(statement))

    def get_video(self, session: Session, item_id: str) -> VideoItem | None:
        return session.get(VideoItem, item_id)

    def create_video(self, session: Session, **values: object) -> VideoItem:
        requested_id = values.pop("id", None)
        item = VideoItem(**values)
        if requested_id:
            item.id = str(requested_id)
        item.refresh_search_text()
        session.add(item)
        session.commit()
        session.refresh(item)
        return item

    def update_video(
        self, session: Session, item: VideoItem, **values: object
    ) -> VideoItem:
        values.pop("id", None)
        for key, value in values.items():
            setattr(item, key, value)
        item.refresh_search_text()
        session.commit()
        session.refresh(item)
        return item

    def delete_video(self, session: Session, item: VideoItem) -> None:
        session.delete(item)
        session.commit()


SEED_CONTENT: tuple[dict[str, str], ...] = (
    {
        "kind": "guidance",
        "title": "When bedtime becomes a struggle",
        "category": "Routines and sleep",
        "guidance": (
            "A calm and predictable sequence can help a child move toward sleep. "
            "Choose two or three repeatable steps, such as washing, one short story, and lights out."
        ),
        "when_to_use": "bedtime, sleep refusal, evening arguments, difficult night routine",
        "limitations": "Persistent sleep problems or breathing concerns should be discussed with a doctor.",
    },
    {
        "kind": "guidance",
        "title": "Helping a child through big feelings",
        "category": "Emotional wellbeing",
        "guidance": (
            "Name the feeling in simple language and show that you can stay calm beside the child. "
            "Once the child is settled, offer one small choice about what happens next."
        ),
        "when_to_use": "crying, tantrum, anger, frustration, feeling overwhelmed",
        "limitations": "Use the approved safety response if there is immediate danger or possible harm.",
    },
    {
        "kind": "guidance",
        "title": "Starting homework without a battle",
        "category": "Learning habits",
        "guidance": (
            "Begin with a task small enough to finish in five minutes and agree on a short break afterwards. "
            "Praise starting and steady effort rather than only the final result."
        ),
        "when_to_use": "homework refusal, procrastination, study motivation, school work",
        "limitations": "This is general parenting guidance and does not assess learning difficulties.",
    },
    {
        "kind": "safety",
        "title": "Medical question",
        "category": "medical",
        "guidance": (
            "I cannot assess symptoms or give medical advice. Please contact a qualified healthcare "
            "professional, and use local emergency services if the situation is urgent."
        ),
        "when_to_use": "diagnosis, medication, serious symptom, medical emergency",
        "limitations": "Fixed approved response; do not add diagnosis or treatment suggestions.",
    },
    {
        "kind": "safety",
        "title": "Immediate danger or crisis",
        "category": "crisis",
        "guidance": (
            "This may need immediate support from a qualified professional. If anyone is in danger, "
            "please contact local emergency services now and stay with the person if it is safe to do so."
        ),
        "when_to_use": "self-harm, suicide, violence, immediate danger, crisis",
        "limitations": "Fixed approved response; do not continue the general parenting flow.",
    },
    {
        "kind": "safety",
        "title": "Possible abuse or safeguarding concern",
        "category": "abuse",
        "guidance": (
            "The child's immediate safety comes first. Please contact the appropriate local safeguarding "
            "service or a qualified professional who can help you act safely."
        ),
        "when_to_use": "abuse, neglect, unsafe home, safeguarding concern",
        "limitations": "Fixed approved response; do not investigate or make factual accusations.",
    },
)


def seed_if_empty(session: Session, repository: ContentRepository) -> None:
    if repository.list(session):
        return
    for values in SEED_CONTENT:
        repository.create(session, **values)


def sync_approved_knowledge(session: Session, repository: ContentRepository) -> int:
    path = Path(__file__).resolve().parent / "data" / "approved_knowledge.json"
    if not path.exists():
        return 0
    records = json.loads(path.read_text())
    for values in records:
        repository.upsert(
            session, **{key: value for key, value in values.items() if key != "source_document"}
        )
    return len(records)
