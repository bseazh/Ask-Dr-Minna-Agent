#!/usr/bin/env python
"""Read-only OpenViking tenant probe (Phase 1 step 1.1).

Answers five questions against a running OpenViking instance:

1. instance version;
2. current auth mode;
3. does dev mode honor the ``X-OpenViking-Account`` / ``X-OpenViking-User``
   identity headers (verified via a throwaway session created under the probe
   identity and cleaned up afterwards — no memory content is written);
4. are the four memory-type names (``profile`` / ``preferences`` / ``entities``
   / ``events``) accepted in ``memory_policy.memory_types``;
5. the ``find`` score scale (score range over a few real queries against the
   preset parenting-books tree).

Only read endpoints plus one create/delete session round-trip are used; the
probe never prints a key value and never writes any memory body. Results land
in ``/tmp/ov_phase1_probe_result.json`` (outside the repository).

The default base comes from ``minna.ov_gateway.config.ov_api_base()`` — the
single place in the repository that knows the self-hosted OpenViking address
(``--base`` overrides it). A ``trusted``-mode instance answers every
anonymous call with 401, so point ``--root-api-key-env`` (default: the
gateway config's root-key env name) at a variable holding the root key to
probe one; the key is then sent as the gateway's root-key header on every
request and is never printed, logged or written to the report.

Exit code 0 when every check ran; individual checks carry their own status so
a partial instance still produces a usable report.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from urllib.parse import urlparse

import httpx

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))

from minna.ov_gateway import client as ov_client  # noqa: E402
from minna.ov_gateway import config as ov_gateway_config  # noqa: E402

PROBE_ACCOUNT = "dr-minna-probe"
PROBE_USER = "svc-minna-probe"
PROBE_SESSION = "probe-tenant-identity"
DEFAULT_BASE = ov_gateway_config.ov_api_base()

# Spec D-6 write whitelist: only these four names, never ``experiences``.
MEMORY_TYPES_UNDER_TEST = ("profile", "preferences", "entities", "events")

FIND_QUERIES = (
    "孩子发脾气怎么办",
    "Time-out 怎么做才有效",
    "孩子不肯写作业",
)


def _identity_headers(account: str = "", user: str = "") -> dict[str, str]:
    headers: dict[str, str] = {}
    if account:
        headers["X-OpenViking-Account"] = account
    if user:
        headers["X-OpenViking-User"] = user
    return headers


def _check_health(client: httpx.Client, base: str) -> dict:
    out: dict = {"ok": False}
    try:
        r = client.get(f"{base}/health", timeout=10)
        r.raise_for_status()
        body = r.json()
        out.update({
            "ok": body.get("status") == "ok",
            "version": body.get("version", ""),
            "auth_mode": body.get("auth_mode", ""),
        })
    except Exception as exc:  # noqa: BLE001 - the probe reports, never raises
        out["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
    return out


def _check_identity_headers(client: httpx.Client, base: str) -> dict:
    """Create a session under the probe identity, read it back per identity,
    then delete it. ``honored`` is True only when the session is visible under
    the probe account but invisible from the default account."""
    out: dict = {"ok": False, "honored": None, "account_seen": None, "default_hides_it": None}
    try:
        r = client.post(
            f"{base}/api/v1/sessions",
            headers=_identity_headers(PROBE_ACCOUNT, PROBE_USER),
            json={"session_id": PROBE_SESSION},
            timeout=15,
        )
        out["create_status"] = r.status_code
        r.raise_for_status()
        created = r.json().get("result", {}) or {}
        out["session_uri"] = str(created.get("uri") or "")
        out["session_account"] = str((created.get("user") or {}).get("account_id") or "")

        listed = client.get(
            f"{base}/api/v1/sessions", headers=_identity_headers(PROBE_ACCOUNT, PROBE_USER), timeout=15)
        listed.raise_for_status()
        ids = {str(s.get("session_id") or "") for s in listed.json().get("result", []) or []}
        out["account_seen"] = PROBE_SESSION in ids

        default_listed = client.get(f"{base}/api/v1/sessions", timeout=15)
        default_listed.raise_for_status()
        default_ids = {str(s.get("session_id") or "") for s in default_listed.json().get("result", []) or []}
        out["default_hides_it"] = PROBE_SESSION not in default_ids
        out["honored"] = bool(out["account_seen"]) and bool(out["default_hides_it"])
        out["ok"] = True
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
    finally:
        try:
            client.delete(
                f"{base}/api/v1/sessions/{PROBE_SESSION}",
                headers=_identity_headers(PROBE_ACCOUNT, PROBE_USER),
                timeout=15,
            )
            out["cleaned_up"] = True
        except Exception:  # noqa: BLE001 - cleanup best-effort
            out["cleaned_up"] = False
    return out


def _check_memory_types(client: httpx.Client, base: str) -> dict:
    """Validate the four memory-type names via a config-only session (no
    message body is ever written), then delete the session."""
    out: dict = {"ok": False, "accepted": {}, "session_id": "probe-memory-types"}
    for name in MEMORY_TYPES_UNDER_TEST:
        session_id = f"probe-memory-types-{name}"
        out["session_id"] = session_id
        try:
            r = client.post(
                f"{base}/api/v1/sessions",
                headers=_identity_headers(PROBE_ACCOUNT, PROBE_USER),
                json={
                    "session_id": session_id,
                    "memory_policy": {"memory_types": [name]},
                },
                timeout=15,
            )
            out["accepted"][name] = r.status_code == 200
            if r.status_code == 200:
                read_back = client.get(
                    f"{base}/api/v1/sessions/{session_id}",
                    headers=_identity_headers(PROBE_ACCOUNT, PROBE_USER), timeout=15)
                out["accepted"][name] = read_back.status_code == 200
        except Exception as exc:  # noqa: BLE001
            out["accepted"][name] = False
            out["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
        finally:
            try:
                client.delete(
                    f"{base}/api/v1/sessions/{session_id}",
                    headers=_identity_headers(PROBE_ACCOUNT, PROBE_USER), timeout=15)
            except Exception:  # noqa: BLE001
                pass
    out["all_accepted"] = all(out["accepted"].values())
    out["ok"] = True
    return out


def _check_find_scores(client: httpx.Client, base: str) -> dict:
    """``find`` score scale over a few real queries (read-only)."""
    out: dict = {"ok": False, "queries": [], "scores": []}
    for query in FIND_QUERIES:
        entry: dict = {"query_len": len(query), "query_sha256": __import__("hashlib").sha256(
            query.encode("utf-8")).hexdigest()[:16]}
        try:
            body = json.dumps({
                "query": query,
                "target_uri": "viking://resources/parenting-books/",
                "limit": 5,
            }, ensure_ascii=False).encode("utf-8")
            r = client.post(f"{base}/api/v1/search/find", content=body,
                            headers={"Content-Type": "application/json"}, timeout=30)
            entry["status"] = r.status_code
            r.raise_for_status()
            result = r.json().get("result", {}) or {}
            sources = result.get("sources") or result.get("resources") or []
            scores = []
            for item in sources:
                score = item.get("score")
                if isinstance(score, (int, float)):
                    scores.append(float(score))
            entry["hits"] = len(sources)
            entry["score_min"] = min(scores) if scores else None
            entry["score_max"] = max(scores) if scores else None
            entry["keys"] = sorted({k for s in sources[:2] for k in (s or {})})
            out["scores"].extend(scores)
        except Exception as exc:  # noqa: BLE001
            entry["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
        out["queries"].append(entry)
    if out["scores"]:
        out["score_min"] = min(out["scores"])
        out["score_max"] = max(out["scores"])
        out["ok"] = True
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=DEFAULT_BASE, help="OpenViking base URL")
    parser.add_argument("--output", default="/tmp/ov_phase1_probe_result.json")
    parser.add_argument("--root-api-key-env",
                        default=ov_gateway_config.ROOT_API_KEY_ENV,
                        help="env var holding the OpenViking root key; needed "
                             "against a trusted-mode instance (anonymous calls "
                             "get 401). Sent as the root-key header on every "
                             "request, never printed. Empty/unset variable = "
                             "probe without a key (dev-mode instances).")
    parser.add_argument("--allow-writes", action="store_true",
                         help="run the two checks that create throwaway sessions "
                              "(identity headers, memory type names). Default is "
                              "read-only: AGENTS.md forbids writes on production, "
                              "and even with this flag they only run against a "
                              "loopback address.")
    args = parser.parse_args()

    host = urlparse(args.base).hostname or ""
    loopback = host in ("127.0.0.1", "localhost", "::1")
    allow_writes = args.allow_writes and loopback
    # Header name comes from the gateway client table (this script must not
    # hardcode OpenViking protocol details); the value stays out of argv, the
    # report and the console entirely.
    root_key = os.environ.get(args.root_api_key_env, "").strip()
    probe_headers = {ov_client.API_KEY_HEADER: root_key} if root_key else {}

    report: dict = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "base": args.base,
        "read_only": not allow_writes,
        "identity": {"account": PROBE_ACCOUNT, "user": PROBE_USER},
        "root_key": "sent" if root_key else "absent",
    }
    with httpx.Client(trust_env=False, headers=probe_headers) as client:
        report["health"] = _check_health(client, args.base)
        if allow_writes:
            report["identity_header_honored"] = _check_identity_headers(client, args.base)
            report["memory_types"] = _check_memory_types(client, args.base)
        else:
            reason = ("read-only default; pass --allow-writes on a loopback "
                      "instance for the session-based checks")
            report["identity_header_honored"] = {"ok": None, "honored": None,
                                                 "skipped": reason}
            report["memory_types"] = {"ok": None, "accepted": {},
                                      "all_accepted": None, "skipped": reason}
        report["find_scores"] = _check_find_scores(client, args.base)

    with open(args.output, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)

    # Console summary: statuses and numbers only, no key material anywhere.
    health = report["health"]
    print(f"version={health.get('version')} auth_mode={health.get('auth_mode')} "
          f"read_only={report['read_only']}")
    ident = report["identity_header_honored"]
    if ident.get("skipped"):
        print(f"identity_header_honored=SKIP ({ident['skipped']})")
    else:
        print(f"identity_header_honored={ident.get('honored')} "
              f"session_account={ident.get('session_account')} uri={ident.get('session_uri')} "
              f"cleaned_up={ident.get('cleaned_up')}")
    mt = report["memory_types"]
    if mt.get("skipped"):
        print(f"memory_types_accepted=SKIP ({mt['skipped']})")
    else:
        print(f"memory_types_accepted={mt.get('accepted')} all={mt.get('all_accepted')}")
    fs = report["find_scores"]
    print(f"find_score_min={fs.get('score_min')} find_score_max={fs.get('score_max')} "
          f"samples={len(fs.get('scores', []))}")
    print(f"report={args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
