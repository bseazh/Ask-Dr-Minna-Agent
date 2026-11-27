from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.admin import router as admin_router
from app.api.custom_llm import router as custom_llm_router
from app.api.public import router as public_router, voice_asr_relay
from app.container import Container
from app.core.config import get_settings
from app.repository import seed_if_empty, sync_approved_knowledge


@asynccontextmanager
async def lifespan(app: FastAPI):
    container = Container(get_settings())
    container.database.create_schema()
    with container.database.session_factory() as session:
        seed_if_empty(session, container.repository)
        sync_approved_knowledge(session, container.repository)
    container.rebuild_index()
    container.event_log.write(
        "application_started",
        avatar_mode=container.settings.avatar_mode,
        llm_mode="external" if container.settings.llm_api_key else "mock",
        retrieval_embedding=container.retrieval.embedder.name,
    )
    app.state.container = container
    yield
    container.event_log.write("application_stopped")


app = FastAPI(
    title="Controlled parenting conversation API",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url=None,
)

settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.public_origin, "http://localhost:5173", "http://localhost:25173"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "Authorization", "X-CSRF-Token"],
)

app.include_router(public_router)
app.include_router(admin_router)
app.include_router(custom_llm_router)


@app.get("/health/live")
def health_live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready")
def health_ready() -> dict[str, object]:
    current = app.state.container.settings
    ready = current.provider_mode != "anam" or current.anam_ready
    return {
        "status": "ready" if ready else "configuration-required",
        "avatarMode": current.avatar_mode,
        "requestedMode": current.provider_mode,
        "missingConfiguration": current.anam_missing,
    }


@app.get("/test-media/{filename}", include_in_schema=False)
def test_media(filename: str) -> FileResponse:
    current = app.state.container.settings
    if current.app_env == "production":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    if Path(filename).name != filename or Path(filename).suffix.lower() not in {".mp4", ".webm"}:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    media_root = Path(current.placeholder_media_dir).resolve()
    candidate = (media_root / filename).resolve()
    if candidate.parent != media_root or not candidate.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    media_type = "video/mp4" if candidate.suffix.lower() == ".mp4" else "video/webm"
    return FileResponse(
        candidate,
        media_type=media_type,
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Robots-Tag": "noindex, nofollow",
        },
    )


@app.get("/media/videos/{filename}", include_in_schema=False)
def approved_video_media(filename: str) -> FileResponse:
    if Path(filename).name != filename or Path(filename).suffix.lower() not in {
        ".mov",
        ".mp4",
        ".webm",
    }:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    media_root = Path(app.state.container.settings.video_media_dir).resolve()
    candidate = (media_root / filename).resolve()
    if candidate.parent != media_root or not candidate.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    media_types = {
        ".mov": "video/quicktime",
        ".mp4": "video/mp4",
        ".webm": "video/webm",
    }
    return FileResponse(
        candidate,
        media_type=media_types[candidate.suffix.lower()],
        filename=candidate.name,
        content_disposition_type="inline",
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Robots-Tag": "noindex, nofollow",
        },
    )


@app.get("/media/videos/{invalid_path:path}", include_in_schema=False)
def reject_invalid_video_media_path(invalid_path: str) -> None:
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)


frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if frontend_dist.exists():
    assets = frontend_dist / "assets"
    if assets.exists():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str) -> FileResponse:
        candidate = frontend_dist / path
        if path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(frontend_dist / "index.html")


# The ASR relay must be an app-level websocket route: the lazy included-router
# wrapper does not match websocket scope, so a router-level websocket route
# here would fall through to the catch-all and get rejected with 403.
@app.websocket("/api/voice/asr")
async def voice_asr_relay_ws(websocket: WebSocket) -> None:
    await voice_asr_relay(websocket)
