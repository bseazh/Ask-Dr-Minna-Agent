from __future__ import annotations

# ruff: noqa: I001

import argparse
import json
import sys
from pathlib import Path
from time import perf_counter
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import Settings


def post_turn(base_url: str, secret: str, content: str) -> tuple[str, float]:
    request = Request(
        f"{base_url.rstrip('/')}/v1/chat/completions",
        data=json.dumps(
            {
                "model": "controlled-parenting-demo",
                "stream": True,
                "messages": [{"role": "user", "content": content}],
            }
        ).encode(),
        method="POST",
        headers={
            "Authorization": f"Bearer {secret}",
            "Content-Type": "application/json",
        },
    )
    started = perf_counter()
    with urlopen(request, timeout=30) as response:
        body = response.read().decode()
    return body, perf_counter() - started


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke test the controlled custom LLM endpoint")
    parser.add_argument("--base-url", default="http://localhost:8080")
    args = parser.parse_args()
    settings = Settings(_env_file=ROOT / ".env")
    secret = settings.anam_custom_llm_shared_secret
    if not secret:
        print("SKIP: ANAM_CUSTOM_LLM_SHARED_SECRET is not configured")
        return 2

    silence, silence_seconds = post_turn(
        args.base_url, secret, "**User has been silent for 28 seconds.**"
    )
    if silence.strip() != "data: [DONE]":
        print("FAIL: provider silence control produced a response")
        return 1

    answer, answer_seconds = post_turn(
        args.base_url, secret, "My child can't fall asleep at night. What should I try?"
    )
    if "chat.completion.chunk" not in answer or "not have enough approved" in answer:
        print("FAIL: clear sleep question did not produce a grounded SSE answer")
        return 1
    print(
        f"PASS: silence ignored in {silence_seconds:.2f}s; grounded answer completed "
        f"in {answer_seconds:.2f}s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
