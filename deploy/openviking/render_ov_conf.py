#!/usr/bin/env python
"""Merge the two trusted-mode keys into the live ``~/.openviking/ov.conf``.

Phase 1 step 1.10 switch tool (run on the server, by operations):

    OV_ROOT_API_KEY='<value>' python3 deploy/openviking/render_ov_conf.py \
        --auth-mode trusted [--ov-conf ~/.openviking/ov.conf]

    # legacy argv form still works, but the key shows up in ps output:
    python3 deploy/openviking/render_ov_conf.py \
        --auth-mode trusted --root-api-key '<value>' [--ov-conf ~/.openviking/ov.conf]

Mode ``trusted`` (OV 0.5.6 ``AuthMode.TRUSTED``) is the only mode that
combines the root key with asserted ``X-OpenViking-*`` identity headers for
tenant data APIs — ``api_key`` mode rejects the ROOT key on data routes with
HTTP 403, and the auto-detect (root key set, auth_mode unset) resolves to
``api_key``, so the mode must be spelled out explicitly.

The root key is read from the environment by default (``OV_ROOT_API_KEY``, or
the variable named by ``--root-api-key-env``). Passing ``--root-api-key`` on
the command line still works but is NOT recommended: argv is visible in ``ps``
output to every local user. Either way the key value is never echoed, never
logged and never appears in a traceback.

Only ``server.auth_mode`` and ``server.root_api_key`` are written; every other
key in the live config is preserved verbatim. The rendered file is written
back atomically with mode 0600.

Switching is a restart, not a reload: ``systemctl restart openviking`` must
follow (see docs/21). Rollback = re-render with ``--auth-mode dev`` and no
root key (unset env / empty argv).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

AUTH_MODES = ("dev", "trusted")


def render(existing: dict, auth_mode: str, root_api_key: str) -> dict:
    """Overlay only the two trusted-mode keys, keep every other key intact."""
    server = existing.get("server")
    if not isinstance(server, dict):
        server = {}
    server["auth_mode"] = auth_mode
    server["root_api_key"] = root_api_key or None
    existing["server"] = server
    return existing


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--auth-mode", required=True, choices=AUTH_MODES)
    parser.add_argument("--root-api-key", default="",
                        help="root key; required for trusted mode, must stay "
                             "empty for dev mode. NOT recommended: argv is "
                             "visible in ps output — prefer --root-api-key-env")
    parser.add_argument("--root-api-key-env", default="OV_ROOT_API_KEY",
                        help="env var holding the root key (recommended over "
                             "--root-api-key, which ps can see); default "
                             "OV_ROOT_API_KEY")
    parser.add_argument("--ov-conf", default=os.path.expanduser("~/.openviking/ov.conf"))
    args = parser.parse_args()

    # argv wins (documented escape hatch), env is the recommended default.
    root_api_key = args.root_api_key.strip() or os.environ.get(
        args.root_api_key_env, "").strip()

    if args.auth_mode == "trusted" and not root_api_key:
        print("FAIL trusted mode needs the root key (env OV_ROOT_API_KEY "
              "via --root-api-key-env, or --root-api-key)", file=sys.stderr)
        return 2
    if args.auth_mode == "dev" and root_api_key:
        print("FAIL dev mode must not carry a root key", file=sys.stderr)
        return 2

    conf_path = Path(args.ov_conf)
    try:
        existing = json.loads(conf_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        existing = {}
    except ValueError as exc:
        print(f"FAIL live config is not valid JSON: {exc}", file=sys.stderr)
        return 2

    rendered = render(existing, args.auth_mode, root_api_key)

    conf_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(conf_path.parent), prefix=".ov.conf.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(rendered, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, conf_path)
    except OSError as exc:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        print(f"FAIL write failed: {type(exc).__name__}", file=sys.stderr)
        return 2
    print(f"rendered {conf_path}: server.auth_mode={args.auth_mode}, "
          f"root_api_key={'set' if root_api_key else 'empty'}; "
          "restart openviking to apply")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
