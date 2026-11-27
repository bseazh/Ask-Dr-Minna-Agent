#!/usr/bin/env python3
"""Exercise the deployed hybrid flow and clean up its temporary video."""

from __future__ import annotations

import argparse
import json
from contextlib import suppress
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4


def request(opener, base_url: str, path: str, *, method: str = "GET", payload=None, headers=None):
    body = json.dumps(payload).encode() if payload is not None else None
    merged_headers = {"Content-Type": "application/json", **(headers or {})}
    response = opener.open(
        Request(f"{base_url}{path}", data=body, method=method, headers=merged_headers),
        timeout=30,
    )
    raw = response.read()
    return response.status, json.loads(raw) if raw else None


def end_session(opener, base_url: str, session_id: str | None) -> None:
    if not session_id:
        return
    with suppress(HTTPError):
        request(opener, base_url, f"/api/sessions/{session_id}", method="DELETE")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--admin-password", default="demo-access")
    args = parser.parse_args()
    base_url = args.base_url.rstrip("/")
    opener = build_opener(HTTPCookieProcessor(CookieJar()))
    session_id: str | None = None
    safety_session_id: str | None = None
    video_id: str | None = None
    csrf_headers: dict[str, str] = {}

    try:
        _, runtime = request(opener, base_url, "/api/runtime")
        assert runtime["avatarMode"] in {"mock", "anam"}, runtime

        _, login = request(
            opener,
            base_url,
            "/api/admin/login",
            method="POST",
            payload={"password": args.admin_password},
        )
        csrf_headers = {"X-CSRF-Token": login["csrfToken"]}

        draft = {
            "id": f"smoke-{uuid4().hex}",
            "title": "Inactive smoke-test record",
            "category": "Automated verification",
            "video_url": "https://example.com/smoke-test-video.mp4",
            "summary": "Temporary inactive record used only to verify admin video CRUD.",
            "example_questions": "Automated deployment verification only.",
            "when_to_use": "Never recommend this inactive test record.",
            "active": False,
            "placeholder": False,
        }
        _, created = request(
            opener,
            base_url,
            "/api/admin/videos",
            method="POST",
            payload=draft,
            headers=csrf_headers,
        )
        video_id = created["id"]

        _, session = request(opener, base_url, "/api/sessions", method="POST", payload={})
        session_id = session["sessionId"]
        parent_turns = (
            "My child says I can't do this and gives up whenever schoolwork gets hard.",
            "I usually step in or call them smart, but I worry this makes them avoid challenges.",
            "I want help teaching them that mistakes and effort are part of learning.",
        )
        empathy = None
        for parent_turn in parent_turns:
            _, empathy = request(
                opener,
                base_url,
                "/api/rounds/respond",
                method="POST",
                payload={"sessionId": session_id, "message": parent_turn},
            )
            if empathy["readyForRecommendation"]:
                break
        assert empathy is not None
        assert empathy["readyForRecommendation"] is True, empathy

        _, recommendation = request(
            opener,
            base_url,
            "/api/rounds/recommend",
            method="POST",
            payload={"sessionId": session_id},
        )
        assert recommendation["matched"] is True, recommendation
        assert recommendation["video"]["id"] == "V001E", recommendation
        assert recommendation["completionReason"] == "context_ready", recommendation
        assert recommendation["handoffText"].endswith("This video may help you."), recommendation
        assert recommendation["handoffText"] != "This video may help you.", recommendation

        _, continued = request(
            opener,
            base_url,
            "/api/rounds/continue-text",
            method="POST",
            payload={"sessionId": session_id},
        )
        assert "Welcome back" in continued["response"], continued
        _, follow_up = request(
            opener,
            base_url,
            "/api/rounds/follow-up",
            method="POST",
            payload={
                "sessionId": session_id,
                "message": "What is the main point covered by this video?",
            },
        )
        assert follow_up["response"], follow_up
        assert follow_up["sources"] == ["V001E"], follow_up

        _, next_round = request(
            opener,
            base_url,
            f"/api/sessions/{session_id}/rounds",
            method="POST",
            payload={},
        )
        assert next_round["roundDurationSeconds"] == 300, next_round

        _, safety_session = request(opener, base_url, "/api/sessions", method="POST", payload={})
        safety_session_id = safety_session["sessionId"]
        _, safety = request(
            opener,
            base_url,
            "/api/rounds/respond",
            method="POST",
            payload={"sessionId": safety_session_id, "message": "My child swallowed medicine."},
        )
        assert safety["risk"] == "medical", safety

        print(
            "Smoke test passed: voice-turn empathy, one approved video, contextual handoff, "
            "grounded post-video follow-up, new round, safety routing and admin video CRUD."
        )
    finally:
        end_session(opener, base_url, session_id)
        end_session(opener, base_url, safety_session_id)
        if video_id and csrf_headers:
            with suppress(HTTPError):
                request(
                    opener,
                    base_url,
                    f"/api/admin/videos/{video_id}",
                    method="DELETE",
                    headers=csrf_headers,
                )


if __name__ == "__main__":
    try:
        main()
    except HTTPError as error:
        detail = error.read().decode(errors="replace")
        raise SystemExit(f"HTTP {error.code}: {detail}") from error
