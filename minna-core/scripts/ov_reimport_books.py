#!/usr/bin/env python
"""Re-import the 18 preset parenting books into the business-line account.

Phase 1 step 1.7: the self-hosted OpenViking instance scopes
``viking://resources/`` per account, so after the gateway starts acting as
``MINNA_OV_ACCOUNT`` (default ``dr-minna``) the preset tree must be imported
again under that identity — until then the gateway sees an empty library.

OV-P3 (plan 3.4): the 6 pilot books can be re-imported from the converted
Markdown (``--markdown-dir``, produced by ``ov_convert_pilot_books.py``)
replacing the PDF-derived trees (``--replace``), so the retrieval sweep can
measure the slice/repair effect against a frozen baseline.

Every call goes through the trusted gateway's internal routes
(``/api/v1/internal/ov/...``) with ``X-Internal-Token``; this script never
talks to OpenViking directly and never prints a token or key value. The token
is read from ``MINNA_CORE_INTERNAL_TOKEN`` by default; ``--internal-token``
still works but is NOT recommended — argv is visible in ``ps`` output.

Usage:
    python scripts/ov_reimport_books.py                 # import + verify
    python scripts/ov_reimport_books.py --verify-only   # shelf check only
    python scripts/ov_reimport_books.py --slugs <slugA,slugB> \\
        --markdown-dir /tmp/ov_pilot_md --replace       # MD re-import of pilots

Acceptance line (plan 1.8): ``PASS books 18/18 visible under account dr-minna``.
With ``--markdown-dir`` the verify step additionally checks the re-imported
slugs carry a markdown-derived tree (zero-double: the old PDF tree is gone).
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
GONE_POLL_INTERVAL_S = 2.0
GONE_TIMEOUT_S = 60.0

PILOT_SLUGS = (
    "dr-minna-library-xian-lian-xin-zai-jiao-lu",
    "the-whole-brain-child",
    "iy-control-upsetting-thoughts",
    "iy-problem-solving-between-adults",
    "iy-teaching-problem-solve",
    "iy-working-with-teachers",
)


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


def _select_books(books: list[dict], slugs_arg: str) -> list[dict]:
    """``--slugs`` subset in the order given; unknown names fail loudly."""
    if not slugs_arg:
        return books
    wanted = [s.strip() for s in slugs_arg.split(",") if s.strip()]
    known = {b["slug"] for b in books}
    unknown = [s for s in wanted if s not in known]
    if unknown:
        raise SystemExit(f"FAIL unknown slugs {unknown}; manifest has {sorted(known)}")
    by_slug = {b["slug"]: b for b in books}
    return [by_slug[slug] for slug in wanted]


def _markdown_path(args, slug: str) -> Path | None:
    """Converted-Markdown source for a slug, or None to fall back to the PDF."""
    if not args.markdown_dir:
        return None
    path = Path(args.markdown_dir) / f"{slug}.md"
    return path if path.exists() else None


def _upload_source(client: httpx.Client, args, book: dict) -> tuple[dict, str]:
    """Step one of the ingest: temp upload; returns (outcome, temp_file_id)."""
    base = _gateway(client, args)
    md = _markdown_path(args, book["slug"])
    if md is not None:
        payload = md.read_bytes()
        r = client.post(
            f"{base}{UPLOAD_PATH}",
            headers=_headers(args.internal_token),
            files={"file": (md.name, payload, "text/markdown")},
            timeout=args.upload_timeout)
        source = f"markdown:{md.name}"
    else:
        pdf = Path(book["pdf"])
        with pdf.open("rb") as fh:
            r = client.post(
                f"{base}{UPLOAD_PATH}",
                headers=_headers(args.internal_token),
                files={"file": (pdf.name, fh.read(), "application/pdf")},
                timeout=args.upload_timeout)
        source = f"pdf:{pdf.name}"
    if r.status_code >= 400:
        return {"slug": book["slug"], "ok": False,
                "step": "temp_upload", "status": r.status_code}, ""
    temp_file_id = str((r.json().get("result") or {}).get("temp_file_id") or "")
    if not temp_file_id:
        return {"slug": book["slug"], "ok": False, "step": "temp_upload",
                "status": "no_temp_file_id"}, ""
    return {"slug": book["slug"], "ok": True, "source": source}, temp_file_id


def _import_book(client: httpx.Client, args, book: dict) -> dict:
    """Two-step ingest of one book through the gateway; polls to completion."""
    base = _gateway(client, args)
    outcome, temp_file_id = _upload_source(client, args, book)
    if not outcome.get("ok"):
        return outcome

    target_uri = f"{ov_gateway_config.PRESET_BOOK_PREFIX}{book['slug']}/"
    r = client.post(
        f"{base}{COMMIT_PATH}",
        headers=_headers(args.internal_token),
        json={"temp_file_id": temp_file_id, "target_uri": target_uri},
        timeout=args.upload_timeout)
    if r.status_code >= 400:
        return {"slug": book["slug"], "ok": False,
                "step": "commit", "status": r.status_code,
                "source": outcome.get("source", "")}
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
    return {"slug": book["slug"], "ok": ok, "source": outcome.get("source", ""),
            "uri": uri, "task": task_status}


def _delete_book(client: httpx.Client, args, slug: str) -> dict:
    """Gateway DELETE of one preset-book resource (idempotent)."""
    base = _gateway(client, args)
    uri = f"{ov_gateway_config.PRESET_BOOK_PREFIX}{slug}".rstrip("/")
    r = client.delete(f"{base}{COMMIT_PATH}",
                      headers=_headers(args.internal_token),
                      params={"uri": uri},
                      timeout=60)
    if r.status_code >= 400:
        return {"ok": False, "status": r.status_code,
                "detail": str(r.text)[:160]}
    result = r.json().get("result") or {}
    return {"ok": bool(result.get("deleted", True)),
            "attempts": result.get("attempts") or []}


def _shelf_dirs(client: httpx.Client, args, uri: str | None = None,
                dirs_only: bool = True) -> list[dict]:
    """Entries the gateway account sees under ``uri`` (default: preset tree)."""
    base = _gateway(client, args)
    params = {"uri": uri if uri is not None else ov_gateway_config.PRESET_BOOK_PREFIX}
    r = client.get(
        f"{base}{SEARCH_PATH}",
        headers=_headers(args.internal_token),
        params=params,
        timeout=30)
    r.raise_for_status()
    result = r.json().get("result")
    entries = result if isinstance(result, list) else (result or {}).get("entries") or []
    out = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        if dirs_only and not e.get("isDir"):
            continue
        out.append(e)
    return out


def _wait_gone(client: httpx.Client, args, slug: str) -> bool:
    deadline = time.monotonic() + GONE_TIMEOUT_S
    gone_uri = f"{ov_gateway_config.PRESET_BOOK_PREFIX}{slug}".rstrip("/")
    while time.monotonic() < deadline:
        listed = {str(e.get("uri") or "").rstrip("/")
                  for e in _shelf_dirs(client, args)}
        if gone_uri not in listed:
            return True
        time.sleep(GONE_POLL_INTERVAL_S)
    return False


def _verify(client: httpx.Client, args, books: list[dict]) -> int:
    expected = {f"{ov_gateway_config.PRESET_BOOK_PREFIX}{b['slug']}".rstrip("/")
                for b in books}
    try:
        entries = _shelf_dirs(client, args)
    except Exception as exc:  # noqa: BLE001 - report, never traceback
        print(f"FAIL shelf listing failed: {type(exc).__name__}")
        return 1
    listed = {str(e.get("uri") or "").rstrip("/") for e in entries}
    missing = sorted(expected - listed)
    visible = len(expected) - len(missing)
    if missing:
        print(f"FAIL books {visible}/{len(expected)} visible under account "
              f"{ov_gateway_config.account()}; missing: {missing}")
        return 1

    extras = sorted(listed - expected)
    # zero-double: the preset tree must hold exactly the 18 expected roots —
    # extra sibling dirs are how a duplicate ingest shows up
    if extras:
        print(f"FAIL zero-double: unexpected sibling dirs under preset tree: "
              f"{extras[:8]}")
        return 1

    account = ov_gateway_config.account()
    if not args.markdown_dir and not args.verify_md_slugs:
        print(f"PASS books {visible}/{len(expected)} visible under account {account}")
        return 0

    # zero-double for the re-imported pilots: each must own a non-empty
    # markdown-derived tree and there must be no duplicate-root siblings
    problems: list[str] = []
    for slug in args.verify_md_slugs:
        uri = f"{ov_gateway_config.PRESET_BOOK_PREFIX}{slug}".rstrip("/")
        try:
            children = _shelf_dirs(client, args, uri=uri, dirs_only=False)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{slug}: children listing failed {type(exc).__name__}")
            continue
        if not children:
            problems.append(f"{slug}: no children under re-imported root")
        dupes = sorted(u for u in listed
                       if u.startswith(f"{uri}-") or u.startswith(f"{uri}_")
                       or u.startswith(f"{uri} ("))
        if dupes:
            problems.append(f"{slug}: duplicate roots {dupes}")
    if problems:
        print(f"FAIL zero-double under account {account}: {problems}")
        return 1
    print(f"PASS books {visible}/{len(expected)} visible under account {account}; "
          f"zero-double ok for {len(args.verify_md_slugs)} re-imported slug(s)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--verify-only", action="store_true",
                        help="only check the shelf under the gateway account")
    parser.add_argument("--manifest", default=_default_manifest(),
                        help="books manifest JSON (default: OV checkout manifest)")
    parser.add_argument("--slugs", default="",
                        help="comma-separated subset of manifest slugs "
                             "(default: all 18)")
    parser.add_argument("--markdown-dir", default="",
                        help="directory of converted <slug>.md files; slugs "
                             "with a file there upload markdown instead of "
                             "the PDF (OV-P3 pilot re-import)")
    parser.add_argument("--replace", action="store_true",
                        help="delete each selected slug's resource first and "
                             "wait until it is gone from the shelf, then "
                             "import; without it an existing resource makes "
                             "OV nest or skip the new tree")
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
    args.verify_md_slugs: list[str] = []  # set once the md-sourced slugs are known

    books = _load_books(args.manifest)
    selected = _select_books(books, args.slugs)
    if args.verify_only:
        md_slugs = [b["slug"] for b in selected
                    if _markdown_path(args, b["slug"]) is not None]
        if not md_slugs and args.markdown_dir:
            # the converted files may already be cleaned up; fall back to the
            # known pilot set so the zero-double check still has scope
            md_slugs = [b["slug"] for b in selected if b["slug"] in PILOT_SLUGS]
        args.verify_md_slugs = md_slugs
        with httpx.Client(trust_env=False) as client:  # local proxy hijack known issue
            return _verify(client, args, books)

    failures: list[dict] = []
    with httpx.Client(trust_env=False) as client:  # local proxy hijack known issue
        md_slugs: list[str] = []
        for book in selected:
            slug = book["slug"]
            if args.replace:
                removed = _delete_book(client, args, slug)
                if not removed["ok"]:
                    print(f"replace {slug}: FAILED delete {removed}", flush=True)
                    failures.append({"slug": slug, "ok": False, "step": "delete",
                                     "status": removed.get("status")})
                    continue
                if not _wait_gone(client, args, slug):
                    print(f"replace {slug}: FAILED still on shelf after delete",
                          flush=True)
                    failures.append({"slug": slug, "ok": False, "step": "wait_gone",
                                     "status": "still_listed"})
                    continue
                print(f"replace {slug}: old resource removed", flush=True)
            outcome = _import_book(client, args, book)
            state = "ok" if outcome["ok"] else f"FAILED at {outcome.get('step')} " \
                f"({outcome.get('status')})"
            print(f"import {slug}: {state} source={outcome.get('source', '')} "
                  f"uri={outcome.get('uri', '')}", flush=True)
            if not outcome["ok"]:
                failures.append(outcome)
            elif str(outcome.get("source", "")).startswith("markdown:"):
                md_slugs.append(slug)

        args.verify_md_slugs = md_slugs
        exit_code = _verify(client, args, books)
        if failures:
            print(f"FAIL {len(failures)} import(s) did not complete: "
                  f"{[f['slug'] for f in failures]}")
            return 1
        return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
