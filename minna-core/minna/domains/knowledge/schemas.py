"""Request/response contracts for the knowledge upload & review backoffice (Spec 03).

Multipart uploads are parsed manually from the raw request so a single endpoint
can serve both transports (file transfer vs. JSON direct registration) without
FastAPI's "Body + Form in the same handler" restriction.
"""
from __future__ import annotations

from pydantic import BaseModel, Field

# asset_type values accepted on upload (mirrors knowledge_assets.asset_type).
ASSET_TYPES = ("pdf", "docx", "audio", "video", "tool", "text")

# Extensions used only to guess asset_type when the form field is absent.
ASSET_TYPE_BY_SUFFIX = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".doc": "docx",
    ".txt": "text",
    ".md": "text",
    ".markdown": "text",
    ".mp3": "audio",
    ".wav": "audio",
    ".m4a": "audio",
    ".aac": "audio",
    ".mp4": "video",
    ".mov": "video",
}

# Audio/video assets must go through worker/transcribe.py before OV ingest.
MEDIA_ASSET_TYPES = ("audio", "video")

# Suffixes we can read locally as UTF-8 text for the review preview / search.
TEXT_SUFFIXES = (".txt", ".md", ".markdown")

MAX_PREVIEW_CHARS = 20_000


class KnowledgeUploadDirectRequest(BaseModel):
    """JSON body variant: register an already-parsed/already-uploaded resource."""

    title: str = Field(min_length=1, max_length=200)
    asset_type: str = "pdf"
    license_source: str  # mandatory (compliance C11)
    ov_resource_uri: str = ""
    extracted_preview: str = "Parsed markdown preview ready for review."


class KnowledgeReviewRequest(BaseModel):
    decision: str  # approved / rejected / unpublished
    comment: str = ""


class InternalSearchRequest(BaseModel):
    """Brain-side local fallback retrieval over published knowledge only."""

    query: str
    limit: int = Field(default=3, ge=1, le=10)
