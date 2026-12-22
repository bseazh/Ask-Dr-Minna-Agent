#!/usr/bin/env python3
"""Spec-matrix gate: every test referenced by a specs/<feature>/test-matrix.md
must actually exist in the repo, and every matrix row must point at an AC that
the feature's acceptance-criteria.md defines.

Exit codes: 0 = green, 1 = unresolved test id / AC mismatch / parse error.
Usage: python3 scripts/check_spec_matrix.py [--markdown]
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SPECS_DIR = REPO_ROOT / "specs"

ROW_RE = re.compile(r"^\|([^|]+)\|")
AC_IN_ROW_RE = re.compile(r"AC-[A-Z]{2}-\d{2}")
TEST_TOKEN_RE = re.compile(r"`([A-Za-z_][A-Za-z0-9_.:/-]{6,})`")
STATUS_RE = re.compile(r"^\|\s*AC-[A-Z]{2}-\d{2}\s*\|.*\|\s*([^|]+)\|\s*$")
SKIP_TOKEN_PREFIXES = ("e2e/", "frontend ")


def tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "-c", "core.quotepath=false", "ls-files"],
        capture_output=True, text=True, cwd=REPO_ROOT, check=True,
    ).stdout
    return out.splitlines()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--markdown", action="store_true", help="print per-row detail")
    args = parser.parse_args()

    files = tracked_files()
    haystacks: list[tuple[str, str]] = []
    for rel in files:
        is_go_test = rel.endswith("_test.go")
        in_tests_dir = "/tests/" in f"/{rel}"
        if (is_go_test or in_tests_dir) and rel.endswith((".go", ".py", ".ts", ".vue", ".mjs")):
            haystacks.append((rel, Path(REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace")))

    problems: list[str] = []
    summary: dict[str, int] = {"rows": 0, "pass": 0, "red": 0, "env-limited": 0, "uncovered": 0, "other": 0}

    feature_dirs = sorted(p for p in SPECS_DIR.iterdir() if p.is_dir())
    for feature in feature_dirs:
        matrix = feature / "test-matrix.md"
        ac_file = feature / "acceptance-criteria.md"
        if not matrix.exists():
            continue  # legacy wave specs live directly under specs/, not a feature dir
        matrix_text = matrix.read_text(encoding="utf-8")
        ac_text = ac_file.read_text(encoding="utf-8") if ac_file.exists() else ""
        ac_defined = set(re.findall(r"AC-[A-Z]{2}-\d{2}", ac_text))
        if not ac_defined:
            problems.append(f"{feature.name}: acceptance-criteria.md defines no AC ids")

        for line in matrix_text.splitlines():
            if not line.startswith("| AC-"):
                continue
            summary["rows"] += 1
            ac_ids = AC_IN_ROW_RE.findall(line)
            for ac in ac_ids:
                if ac not in ac_defined:
                    problems.append(f"{feature.name}: matrix row references {ac} not defined in acceptance-criteria.md")
            tokens = [t for t in TEST_TOKEN_RE.findall(line) if not t.startswith(SKIP_TOKEN_PREFIXES)]
            for token in tokens:
                if token.endswith((".py", ".ts", ".spec.ts")):
                    # A file reference (e.g. test_invites.py, e2e/foo.spec.ts)
                    base = token.rsplit("/", 1)[-1]
                    if not any(rel.endswith(base) for rel in files):
                        problems.append(f"{feature.name}: file reference `{token}` does not exist in the repo")
                    continue
                hits = [rel for rel, text in haystacks if token in text]
                if not hits:
                    problems.append(f"{feature.name}: test id `{token}` not found in any tracked test file")
                elif args.markdown:
                    print(f"  {feature.name}: {token} -> {hits[0]}")
            m = STATUS_RE.match(line.replace(" ", ""))
            status_raw = m.group(1).strip().strip("*") if m else "other"
            key = ("pass" if status_raw.upper().startswith("PASS")
                   else "red" if status_raw.upper().startswith("RED")
                   else "env-limited" if "环境受限" in status_raw
                   else "uncovered" if status_raw.upper().startswith("未覆盖")
                   else "other")
            summary[key] += 1

    total_features = len([p for p in feature_dirs if (p / "test-matrix.md").exists()])
    print(f"spec matrix: {total_features} features, {summary['rows']} rows "
          f"(PASS {summary['pass']} / RED {summary['red']} / env-limited {summary['env-limited']} "
          f"/ uncovered {summary['uncovered']} / other {summary['other']})")
    if problems:
        print("spec matrix problems:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1
    print("spec matrix: 0 problems")
    return 0


if __name__ == "__main__":
    sys.exit(main())
