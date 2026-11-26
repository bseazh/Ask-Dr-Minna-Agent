from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_container, get_db, require_admin, require_admin_write
from app.api.schemas import (
    ContentInput,
    ContentView,
    LoginRequest,
    LoginView,
    UnansweredQuestionConversionInput,
    UnansweredQuestionConversionView,
    UnansweredQuestionStatusInput,
    UnansweredQuestionView,
    VideoInput,
    VideoView,
)
from app.container import Container
from app.core.security import password_matches
from app.core.session_store import AdminSession
from app.models import UnansweredQuestion

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.post("/login", response_model=LoginView)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    container: Container = Depends(get_container),
) -> LoginView:
    host = request.client.host if request.client else "unknown"
    if not container.rate_limiter.allow(f"{host}:admin-login", limit=8, window_seconds=300):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Please wait before retrying"
        )
    settings = container.settings
    if not password_matches(
        payload.password, settings.admin_password, settings.admin_password_hash
    ):
        container.event_log.write("admin_login_failed")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect password")
    admin = container.sessions.create_admin()
    response.set_cookie(
        "admin_session",
        admin.token,
        httponly=True,
        secure=settings.secure_cookie,
        samesite="strict",
        max_age=settings.admin_session_ttl_minutes * 60,
        path="/",
    )
    container.event_log.write("admin_login_succeeded")
    return LoginView(csrfToken=admin.csrf_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    admin: AdminSession = Depends(require_admin_write),
    container: Container = Depends(get_container),
) -> None:
    container.sessions.end_admin(admin.token)
    response.delete_cookie("admin_session", path="/")


@router.get("/me", response_model=LoginView)
def me(admin: AdminSession = Depends(require_admin)) -> LoginView:
    return LoginView(csrfToken=admin.csrf_token)


@router.get("/content", response_model=list[ContentView])
def list_content(
    query: str = "",
    kind: str = "",
    _: AdminSession = Depends(require_admin),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> list[ContentView]:
    return [
        ContentView.model_validate(item)
        for item in container.repository.list(db, query=query, kind=kind)
    ]


@router.get("/unanswered-questions", response_model=list[UnansweredQuestionView])
def list_unanswered_questions(
    query: str = "",
    status: str = "",
    _: AdminSession = Depends(require_admin),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> list[UnansweredQuestionView]:
    return [
        UnansweredQuestionView.model_validate(item)
        for item in container.repository.list_unanswered(db, query=query, status=status)
    ]


@router.get("/videos", response_model=list[VideoView])
def list_videos(
    query: str = "",
    _: AdminSession = Depends(require_admin),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> list[VideoView]:
    return [
        VideoView.model_validate(item)
        for item in container.repository.list_videos(db, query=query)
    ]


@router.post("/videos", response_model=VideoView, status_code=status.HTTP_201_CREATED)
def create_video(
    payload: VideoInput,
    _: AdminSession = Depends(require_admin_write),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> VideoView:
    values = payload.model_dump()
    if values.get("id") is None:
        values.pop("id", None)
    elif container.repository.get_video(db, str(values["id"])):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A video with this ID already exists",
        )
    item = container.repository.create_video(db, **values)
    container.rebuild_index()
    container.event_log.write(
        "video_created", item_id=item.id, active=item.active, placeholder=item.placeholder
    )
    return VideoView.model_validate(item)


@router.put("/videos/{item_id}", response_model=VideoView)
def update_video(
    item_id: str,
    payload: VideoInput,
    _: AdminSession = Depends(require_admin_write),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> VideoView:
    item = container.repository.get_video(db, item_id)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")
    updated = container.repository.update_video(db, item, **payload.model_dump())
    container.rebuild_index()
    container.event_log.write(
        "video_updated",
        item_id=updated.id,
        active=updated.active,
        placeholder=updated.placeholder,
    )
    return VideoView.model_validate(updated)


@router.delete("/videos/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_video(
    item_id: str,
    _: AdminSession = Depends(require_admin_write),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> None:
    item = container.repository.get_video(db, item_id)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")
    container.repository.delete_video(db, item)
    container.rebuild_index()
    container.event_log.write("video_deleted", item_id=item_id)


@router.put("/unanswered-questions/{item_id}", response_model=UnansweredQuestionView)
def update_unanswered_question(
    item_id: str,
    payload: UnansweredQuestionStatusInput,
    _: AdminSession = Depends(require_admin_write),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> UnansweredQuestionView:
    item = db.get(UnansweredQuestion, item_id)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
    updated = container.repository.update_unanswered_status(db, item, payload.status)
    container.event_log.write(
        "unanswered_question_status_updated", item_id=item_id, status=payload.status
    )
    return UnansweredQuestionView.model_validate(updated)


@router.post(
    "/unanswered-questions/{item_id}/convert",
    response_model=UnansweredQuestionConversionView,
    status_code=status.HTTP_201_CREATED,
)
def convert_unanswered_question(
    item_id: str,
    payload: UnansweredQuestionConversionInput,
    _: AdminSession = Depends(require_admin_write),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> UnansweredQuestionConversionView:
    question = db.get(UnansweredQuestion, item_id)
    if not question:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
    if question.status == "converted":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Question has already been converted",
        )

    content, converted = container.repository.convert_unanswered(
        db, question, **payload.model_dump()
    )
    container.rebuild_index()
    container.event_log.write(
        "unanswered_question_converted",
        question_id=question.id,
        content_id=content.id,
    )
    return UnansweredQuestionConversionView(
        content=ContentView.model_validate(content),
        question=UnansweredQuestionView.model_validate(converted),
    )


@router.post("/content", response_model=ContentView, status_code=status.HTTP_201_CREATED)
def create_content(
    payload: ContentInput,
    _: AdminSession = Depends(require_admin_write),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> ContentView:
    item = container.repository.create(db, **payload.model_dump())
    container.rebuild_index()
    container.event_log.write("content_created", item_id=item.id, kind=item.kind)
    return ContentView.model_validate(item)


@router.put("/content/{item_id}", response_model=ContentView)
def update_content(
    item_id: str,
    payload: ContentInput,
    _: AdminSession = Depends(require_admin_write),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> ContentView:
    item = container.repository.get(db, item_id)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Content not found")
    updated = container.repository.update(db, item, **payload.model_dump())
    container.rebuild_index()
    container.event_log.write("content_updated", item_id=updated.id, kind=updated.kind)
    return ContentView.model_validate(updated)


@router.delete("/content/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_content(
    item_id: str,
    _: AdminSession = Depends(require_admin_write),
    db: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> None:
    item = container.repository.get(db, item_id)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Content not found")
    container.repository.delete(db, item)
    container.rebuild_index()
    container.event_log.write("content_deleted", item_id=item_id)
