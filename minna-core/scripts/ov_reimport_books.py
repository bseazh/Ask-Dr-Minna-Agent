#!/usr/bin/env python
"""Re-import the 18 preset parenting books into the business-line account.

Phase 1 step 1.7: the self-hosted OpenViking instance scopes
``viking://resources/`` per account, so after the gateway starts acting as
``MINNA_OV_ACCOUNT`` (default ``dr-minna``) the preset tree must be imported
again under that identity — until then the gateway sees an empty library.

Every call goes through the trusted gateway's internal routes
(``/api/v1/internal/ov/...``) with ``X-Internal-Token``; this script never
talks to OpenViking directly and never prints a token or key value. The token
is read from ``MINNA_CORE_INTERNAL_TOKEN`` by default; ``--internal-token``
still works but is NOT recommended — argv is visible in ``ps`` output.

Usage:
    python scripts/ov_reimport_books.py                 # import + verify
    python scripts/ov_reimport_books.py --verify-only   # shelf check only

Acceptance line (plan 1.8): ``PASS books 18/18 visible under account dr-minna``.
The 18 PDFs and their manifest stay outside the repository.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from minna.ov_gateway import config as ov_gateway_config  # noqa: E402

SEARCH_PATH = "/api/v1/internal/ov/knowledge/shelf"
UPLOAD_PATH = "/api/v1/internal/ov/resources/upload"
COMMIT_PATH = "/api/v1/internal/ov/resources"
TASK_PATH = "/api/v1/internal/ov/tasks"

TASK_POLL_INTERVAL_S = 5.0
TASK_TIMEOUT_S = 15 * 60


def _default_manifest() -> str:
    return os.environ.get("OPENVIKING_BOOKS_MANIFEST",
                          "/Users/haizhao/project/minna/OV/books_manifest.json")


def _headers(token: str) -> dict[str, str]:
    return {"X-Internal-Token": token}


def _gateway(client: httpx.Client, args) -> str:
    return (args.gateway_base or ov_gateway_config.gateway_base()).rstrip("/")


def _load_books(manifest_path: str) -> list[dict]:
    if not Path(manifest_path).exists():
        # The default points at this machine's OV checkout; on any other host
        # the failure must say how to point the script at the real manifest
        # instead of dying with a bare traceback.
        raise SystemExit(
            f"FAIL books manifest not found: {manifest_path}\n"
            "The default path is a per-machine OV checkout. Pass --manifest <path> "
            "or export OPENVIKING_BOOKS_MANIFEST=<path> to point at yours.")
    books = json.load(open(manifest_path, encoding="utf-8"))
    for book in books:
        if not book.get("slug") or not book.get("pdf"):
            raise SystemExit(f"manifest entry missing slug/pdf: {book!r}")
        if not Path(book["pdf"]).exists():
            raise SystemExit(f"pdf not found on disk: {book['pdf']}")
    return books


def _import_book(client: httpx.Client, args, book: dict) -> dict:
    """Two-step ingest of one PDF through the gateway; returns the outcome."""
    base = _gateway(client, args)
    pdf = Path(book["pdf"])
    with pdf.open("rb") as fh:
        r = client.post(
            f"{base}{UPLOAD_PATH}",
            headers=_headers(args.internal_token),
            files={"file": (pdf.name, fh.read(), "application/pdf")},
            timeout=args.upload_timeout)
    if r.status_code >= 400:
        return {"slug": book["slug"], "ok": False,
                "step": "temp_upload", "status": r.status_code}
    temp_file_id = str((r.json().get("result") or {}).get("temp_file_id") or "")
    if not temp_file_id:
        return {"slug": book["slug"], "ok": False, "step": "temp_upload",
                "status": "no_temp_file_id"}

    target_uri = f"{ov_gateway_config.PRESET_BOOK_PREFIX}{book['slug']}/"
    r = client.post(
        f"{base}{COMMIT_PATH}",
        headers=_headers(args.internal_token),
        json={"temp_file_id": temp_file_id, "target_uri": target_uri},
        timeout=args.upload_timeout)
    if r.status_code >= 400:
        return {"slug": book["slug"], "ok": False,
                "step": "commit", "status": r.status_code}
    result = r.json().get("result") or {}
    task_id = str(result.get("task_id") or "")
    uri = str(result.get("root_uri") or target_uri)

    deadline = time.monotonic() + TASK_TIMEOUT_S
    task_status = "unknown"
    while time.monotonic() < deadline:
        poll = client.get(f"{base}{TASK_PATH}/{task_id}",
                          headers=_headers(args.internal_token),
                          timeout=30)
        if poll.status_code < 400:
            task_status = str((poll.json().get("result") or {}).get("status") or "unknown")
            if task_status in ("completed", "success", "done", "failed", "cancelled"):
                break
        time.sleep(TASK_POLL_INTERVAL_S)
    ok = task_status in ("completed", "success", "done")
    return {"slug": book["slug"], "ok": ok,
            "uri": uri, "task": task_status}


def _shelf_dirs(client: httpx.Client, args) -> set[str]:
    """Directories the gateway account sees under the preset tree."""
    base = _gateway(client, args)
    r = client.get(
        f"{base}{SEARCH_PATH}",
        headers=_headers(args.internal_token),
        params={"uri": ov_gateway_config.PRESET_BOOK_PREFIX},
        timeout=30)
    r.raise_for_status()
    result = r.json().get("result")
    entries = result if isinstance(result, list) else (result or {}).get("entries") or []
    return {
        str(e.get("uri") or "").rstrip("/")
        for e in entries
        if isinstance(e, dict) and e.get("isDir")
    }


def _verify(client: httpx.Client, args, books: list[dict]) -> int:
    expected = {f"{ov_gateway_config.PRESET_BOOK_PREFIX}{b['slug']}".rstrip("/")
                for b in books}
    try:
        listed = _shelf_dirs(client, args)
    except Exception as exc:  # noqa: BLE001 - report, never traceback
        print(f"FAIL shelf listing failed: {type(exc).__name__}")
        return 1
    missing = sorted(expected - listed)
    visible = len(expected) - len(missing)
    if missing:
        print(f"FAIL books {visible}/{len(expected)} visible under account "
              f"{ov_gateway_config.account()}; missing: {missing}")
        return 1
    print(f"PASS books {visible}/{len(expected)} visible under account "
          f"{ov_gateway_config.account()}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--verify-only", action="store_true",
                        help="only check the shelf under the gateway account")
    parser.add_argument("--manifest", default=_default_manifest(),
                        help="books manifest JSON (default: OV checkout manifest)")
    parser.add_argument("--gateway-base", default="",
                        help="business API base hosting the gateway "
                             "(default: minna.ov_gateway.config.gateway_base())")
    parser.add_argument("--internal-token", default="",
                        help="X-Internal-Token value (default: env "
                             "MINNA_CORE_INTERNAL_TOKEN); never printed. "
                             "NOT recommended: argv is visible in ps output "
                             "— prefer the env var")
    parser.add_argument("--upload-timeout", type=float, default=300.0)
    args = parser.parse_args()
    # Flag wins, env is the documented default; an empty token makes every
    # internal call fail with 401 INTERNAL_AUTH_INVALID at the gateway.
    args.internal_token = (args.internal_token or "").strip() or os.environ.get(
        ov_gateway_config.INTERNAL_TOKEN_ENV, "").strip()

    books = _load_books(args.manifest)
    with httpx.Client(trust_env=False) as client:  # local proxy hijack known issue
        if args.verify_only:
            return _verify(client, args, books)

        failures: list[dict] = []
        for book in books:
            outcome = _import_book(client, args, book)
            state = "ok" if outcome["ok"] else f"FAILED at {outcome.get('step')} " \
                f"({outcome.get('status')})"
            print(f"import {book['slug']}: {state} uri={outcome.get('uri', '')}",
                  flush=True)
            if not outcome["ok"]:
                failures.append(outcome)

        exit_code = _verify(client, args, books)
        if failures:
            print(f"FAIL {len(failures)} import(s) did not complete: "
                  f"{[f['slug'] for f in failures]}")
            return 1
        return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
