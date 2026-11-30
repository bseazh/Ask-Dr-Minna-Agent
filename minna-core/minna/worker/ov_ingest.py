"""OpenViking ingestion worker (M11, Spec 03).

Wraps the proven two-step cloud upload from ``cv-engine/scripts/ov_cloud_upload.py``
(temp multipart upload -> POST /api/v1/resources -> poll GET /api/v1/tasks/{id})
plus resource deletion, behind a dual-mode adapter (test discipline 3):

- ``OV_BACKEND=mock`` (default): deterministic ``viking://user/default/resources/...``
  URIs, immediate completion, zero network. Used by all domain tests.
- ``OV_BACKEND=cloud``: real OpenViking space configured through
  ``OPENVIKING_CLOUD_API_BASE`` / ``OPENVIKING_CLOUD_SPACE_API_KEY`` (never
  committed to git). Missing credentials degrade to mock with a warning.

Also provides a tiny in-process job queue adapter so the domain can run in
``KNOWLEDGE_PIPELINE_MODE=queued`` now and swap in the PostgreSQL ``job_queue``
later without changing router contracts.
"""
from __future__ import annotations

import os
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import httpx


class OVIngestError(RuntimeError):
    """Raised when the cloud backend fails and no mock fallback is allowed."""


@dataclass
class IngestResult:
    """Outcome of pushing one canonical Markdown document into OpenViking."""

    uri: str
    task_id: Optional[str]
    task_status: str
    backend: str
    warnings: list[str] = field(default_factory=list)


def get_backend_name() -> str:
    return os.getenv("OV_BACKEND", "mock").strip().lower() or "mock"


# ── Mock backend ──

def ingest_mock(*, title: str, markdown: str, slug: str) -> IngestResult:
    """Deterministic offline ingestion: stable URI, instantly parseable."""
    del markdown  # content never leaves the process in mock mode
    uri = f"viking://user/default/resources/{slug}.md"
    return IngestResult(
        uri=uri, task_id="mock_task", task_status="completed", backend="mock"
    )


def delete_mock(uri: str) -> dict[str, Any]:
    return {"uri": uri, "backend": "mock", "status": "deleted"}


# ── Cloud backend ──

class OpenVikingCloudClient:
    """Two-step upload + poll + delete against the OpenViking cloud space."""

    def __init__(self, base_url: str, api_key: str) -> None:
        self._base = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {api_key}"}

    def ingest(
        self,
        *,
        title: str,
        markdown: str,
        slug: str,
        poll_timeout_seconds: float = 600.0,
    ) -> IngestResult:
        payload = markdown.encode("utf-8")
        with httpx.Client(trust_env=False, timeout=120) as client:
            resp = client.post(
                f"{self._base}/api/v1/resources/temp_upload",
                headers=self._headers,
                files={"file": (f"{slug}.md", payload, "text/markdown")},
            )
            resp.raise_for_status()
            temp_id = resp.json()["result"]["temp_file_id"]

            resp = client.post(
                f"{self._base}/api/v1/resources",
                headers={**self._headers, "Content-Type": "application/json"},
                json={"temp_file_id": temp_id},
            )
            resp.raise_for_status()
            result = resp.json().get("result", {})
            task_id = result.get("task_id")
            uri = result.get("root_uri")
            if not uri:
                raise OVIngestError(f"OpenViking returned no root_uri for {slug}: {result}")

        status = "completed"
        if task_id:
            status = self._poll(task_id, poll_timeout_seconds)
        return IngestResult(
            uri=uri, task_id=task_id, task_status=status, backend="cloud"
        )

    def _poll(self, task_id: str, timeout_seconds: float) -> str:
        deadline = time.monotonic() + timeout_seconds
        with httpx.Client(trust_env=False, timeout=30) as client:
            while time.monotonic() < deadline:
                resp = client.get(
                    f"{self._base}/api/v1/tasks",
                    headers=self._headers,
                    params={"task_ids": task_id},
                )
                resp.raise_for_status()
                for task in resp.json().get("result", []):
                    if task.get("task_id") == task_id and task.get("status") in (
                        "completed",
                        "failed",
                    ):
                        return task["status"]
                time.sleep(20)
        return "pending_timeout"

    def delete(self, uri: str) -> dict[str, Any]:
        # OpenViking resources are addressed by the tail of their root URI.
        resource_path = uri.rsplit("resources/", 1)[-1]
        with httpx.Client(trust_env=False, timeout=30) as client:
            resp = client.delete(
                f"{self._base}/api/v1/resources/{resource_path}",
                headers=self._headers,
            )
            if resp.status_code in (200, 204, 404):
                return {"uri": uri, "backend": "cloud", "status": "deleted"}
            raise OVIngestError(f"OpenViking delete failed ({resp.status_code}): {resp.text}")


# ── Facade ──

def ingest_markdown(*, title: str, markdown: str, slug: str) -> IngestResult:
    """Entry point: honour OV_BACKEND and degrade to mock when cloud is unusable."""
    if get_backend_name() == "cloud":
        base = os.getenv("OPENVIKING_CLOUD_API_BASE", "").strip()
        key = os.getenv("OPENVIKING_CLOUD_SPACE_API_KEY", "").strip()
        if base and key:
            try:
                return OpenVikingCloudClient(base, key).ingest(
                    title=title, markdown=markdown, slug=slug
                )
            except (OVIngestError, httpx.HTTPError) as exc:
                fallback = ingest_mock(title=title, markdown=markdown, slug=slug)
                fallback.warnings.append(f"openviking cloud unavailable, degraded: {exc}")
                return fallback
        fallback = ingest_mock(title=title, markdown=markdown, slug=slug)
        fallback.warnings.append(
            "OV_BACKEND=cloud but OPENVIKING_CLOUD_* credentials missing, degraded to mock"
        )
        return fallback
    return ingest_mock(title=title, markdown=markdown, slug=slug)


def delete_resource(uri: str) -> dict[str, Any]:
    """Entry point for removal; mirrors ingest degradation rules."""
    if get_backend_name() == "cloud":
        base = os.getenv("OPENVIKING_CLOUD_API_BASE", "").strip()
        key = os.getenv("OPENVIKING_CLOUD_SPACE_API_KEY", "").strip()
        if base and key:
            try:
                return OpenVikingCloudClient(base, key).delete(uri)
            except (OVIngestError, httpx.HTTPError) as exc:
                result = delete_mock(uri)
                result["warning"] = f"openviking cloud unavailable, degraded: {exc}"
                return result
    return delete_mock(uri)


# ── Local job queue adapter (PostgreSQL job_queue drops in later) ──

@dataclass
class Job:
    kind: str  # ov_ingest / ov_delete
    payload: dict[str, Any]
    id: str = ""


class LocalJobQueue:
    """In-process FIFO used when KNOWLEDGE_PIPELINE_MODE=queued.

    Jobs are drained explicitly (``drain``) so domain tests stay deterministic;
    the PostgreSQL-backed implementation will keep the same enqueue/drain shape.
    """

    def __init__(self) -> None:
        self._items: deque[Job] = deque()
        self._handlers: dict[str, Callable[[dict[str, Any]], Any]] = {}
        self.results: list[dict[str, Any]] = []

    def register(self, kind: str, handler: Callable[[dict[str, Any]], Any]) -> None:
        self._handlers[kind] = handler

    def enqueue(self, kind: str, payload: dict[str, Any]) -> Job:
        job = Job(kind=kind, payload=payload, id=f"job_{len(self.results) + 1}")
        self._items.append(job)
        return job

    def pending(self) -> list[Job]:
        return list(self._items)

    def drain(self, limit: int = 100) -> list[dict[str, Any]]:
        """Execute pending jobs with registered handlers; record outcomes."""
        drained: list[dict[str, Any]] = []
        while self._items and len(drained) < limit:
            job = self._items.popleft()
            handler = self._handlers.get(job.kind)
            if handler is None:
                outcome = {"job_id": job.id, "kind": job.kind, "status": "no_handler"}
            else:
                try:
                    handler(job.payload)
                    outcome = {"job_id": job.id, "kind": job.kind, "status": "done"}
                except Exception as exc:  # noqa: BLE001 - worker boundary
                    outcome = {"job_id": job.id, "kind": job.kind, "status": "failed", "error": str(exc)}
            self.results.append(outcome)
            drained.append(outcome)
        return drained


default_queue = LocalJobQueue()
