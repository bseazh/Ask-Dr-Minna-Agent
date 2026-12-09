#!/usr/bin/env python3
"""FR-009: fold the existing chain self-check artifacts into one score report.

The score is advisory only: this script never blocks a release and never
writes question/answer text. Inputs are already-generated artifacts:

  * eval_22_questions_log.jsonl  — 22-question rules + style gate
  * e2e_livekit_voice_verify.log — LiveKit voice chain summary
  * e2e_wave15_state_machine_verify.log — dialogue rhythm chain summary
  * e2e_wave16_dialogue_quality_verify.log — dialogue quality chain summary
  * e2e_prod_verify.json         — read-only production probe report

Missing artifacts are reported as "无数据" and excluded from the weighted
normalisation. A blacklist violation in the 22-question log fails the safety
gate and marks the whole report FAIL even when the numeric score is high.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT_DIR = REPO_ROOT / "docs" / "reports" / "eval"

# Weights follow the scoring table in refactor-spec.md §八. The five executable
# artifacts are proxies for those dimensions until an AI judge is introduced.
DIMENSIONS: Dict[str, tuple[str, int]] = {
    "eval_22_questions": ("回答质量 / 风格", 30),
    "wave15_state_machine": ("对话节奏", 20),
    "livekit_voice": ("口语与时延", 15),
    "wave16_dialogue_quality": ("口语与地道", 15),
    "prod_verify": ("记录完整", 20),
}

DEFAULT_INPUTS: Dict[str, Path] = {
    "eval_22_questions": REPO_ROOT / "docs" / "reports" / "eval_22_questions_log.jsonl",
    "wave15_state_machine": REPO_ROOT / "docs" / "reports" / "eval" / "e2e_wave15_state_machine_verify.log",
    "livekit_voice": REPO_ROOT / "docs" / "reports" / "eval" / "e2e_livekit_voice_verify.log",
    "wave16_dialogue_quality": REPO_ROOT / "docs" / "reports" / "eval" / "e2e_wave16_dialogue_quality_verify.log",
    "prod_verify": REPO_ROOT / "docs" / "reports" / "eval" / "e2e_prod_verify.json",
}


@dataclass
class DimensionResult:
    name: str
    label: str
    weight: int
    passed: int = 0
    total: int = 0
    skipped: int = 0
    safety_failed: bool = False
    source: str = ""

    @property
    def available(self) -> bool:
        return self.total > 0

    @property
    def rate(self) -> float:
        return self.passed / self.total if self.total else 0.0

    @property
    def score(self) -> float:
        return self.weight * self.rate


def parse_jsonl(path: Path) -> tuple[int, int, int, bool]:
    passed = failed = skipped = 0
    safety_failed = False
    for raw in path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        row = json.loads(raw)
        if row.get("blacklist_violation"):
            safety_failed = True
        if row.get("ok") and row.get("style_passed") and not row.get("blacklist_violation"):
            passed += 1
        else:
            failed += 1
    return passed, passed + failed, skipped, safety_failed


def parse_prod_json(path: Path) -> tuple[int, int, int, bool]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    checks = payload.get("checks") or {}
    passed = sum(1 for v in checks.values() if v.get("pass"))
    # The hard safety gate comes from the 22-question blacklist flag only.
    return passed, len(checks), 0, False


def parse_log(path: Path) -> tuple[int, int, int, bool]:
    text = path.read_text(encoding="utf-8")
    summary = re.search(
        r"== summary:\s*(\d+)\s+checks\s*\|\s*PASS\s+(\d+)\s*\|\s*FAIL\s+(\d+)\s*\|\s*SKIP\s+(\d+)",
        text,
    )
    if summary:
        total, passed, failed, skipped = (int(g) for g in summary.groups())
        return passed, total, skipped, False
    passed = len(re.findall(r"^\s*\[PASS\]", text, re.MULTILINE))
    failed = len(re.findall(r"^\s*\[FAIL\]", text, re.MULTILINE))
    skipped = len(re.findall(r"^\s*\[SKIP\]", text, re.MULTILINE))
    # Only the 22-question blacklist flag is a hard safety gate. Chain FAILs
    # lower the score but do not silently redefine the safety gate.
    return passed, passed + failed + skipped, skipped, False


def load_dimension(name: str, path: Path) -> DimensionResult:
    label, weight = DIMENSIONS[name]
    result = DimensionResult(name=name, label=label, weight=weight, source=str(path))
    if not path.exists():
        return result
    suffix = path.suffix.lower()
    if suffix == ".jsonl":
        passed, total, skipped, safety = parse_jsonl(path)
    elif suffix == ".json":
        passed, total, skipped, safety = parse_prod_json(path)
    else:
        passed, total, skipped, safety = parse_log(path)
    result.passed = passed
    result.total = total
    result.skipped = skipped
    result.safety_failed = safety
    return result


def latest_previous(output_dir: Path, current_json: Path) -> Optional[dict]:
    candidates = sorted(
        (p for p in output_dir.glob("eval_score_*.json") if p.name != current_json.name),
        reverse=True,
    )
    if not candidates:
        return None
    try:
        return json.loads(candidates[0].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def render(results: List[DimensionResult], stamp: str, previous: Optional[dict]) -> tuple[str, dict]:
    available = [r for r in results if r.available]
    weight_sum = sum(r.weight for r in available)
    total = round(sum(r.score for r in available) / weight_sum * 100, 1) if weight_sum else 0.0
    safety_ok = not any(r.safety_failed for r in results)
    overall = "FAIL" if not safety_ok else ("PASS" if available else "NO_DATA")

    rows = []
    for r in results:
        if r.available:
            rows.append(
                f"| {r.label} | {r.weight} | {r.passed}/{r.total} | {r.skipped} | "
                f"{r.rate * 100:.1f}% | {r.score:.1f} | {Path(r.source).name} |"
            )
        else:
            rows.append(f"| {r.label} | {r.weight} | 无数据 | 0 | — | — | — |")

    comparison = "无历史评分报告可对比"
    delta = None
    if previous and isinstance(previous.get("total"), (int, float)):
        delta = round(total - float(previous["total"]), 1)
        comparison = (
            f"上一份 {previous['total']} 分（{previous.get('overall', 'UNKNOWN')}），"
            f"本次 {total} 分，变化 {delta:+.1f} 分"
        )

    lines = [
        f"# 自测评分报告 ({stamp})",
        "",
        f"- 总分：**{total} / 100**（{len(available)}/{len(results)} 个维度有数据，按可用权重归一化）",
        f"- 安全底线：**{'PASS' if safety_ok else 'FAIL'}**",
        f"- 整体：**{overall}**",
        f"- 与上次对比：{comparison}",
        "- 说明：评分只出分数，不参与发布门禁；规则代理分不是 AI 裁判分。",
        "",
        "| 维度 | 权重 | 通过 | 跳过 | 通过率 | 得分 | 输入 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
        *rows,
        "",
    ]
    payload = {
        "stamp": stamp,
        "total": total,
        "overall": overall,
        "safety_gate": "PASS" if safety_ok else "FAIL",
        "previous_total": previous.get("total") if previous else None,
        "delta": delta,
        "dimensions": {
            r.name: {
                "passed": r.passed,
                "total": r.total,
                "skipped": r.skipped,
                "weight": r.weight,
                "score": round(r.score, 1),
            }
            for r in results
        },
    }
    return "\n".join(lines), payload


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="FR-009 advisory score report")
    parser.add_argument("--input", action="append", default=[],
                        help="DIMENSION=PATH；可重复。缺省使用仓库内已知产物")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    args = parser.parse_args(argv)

    inputs = dict(DEFAULT_INPUTS)
    for item in args.input:
        if "=" not in item:
            print(f"bad --input: {item}", file=sys.stderr)
            return 2
        name, path = item.split("=", 1)
        if name not in DIMENSIONS:
            print(f"unknown dimension: {name}", file=sys.stderr)
            return 2
        inputs[name] = Path(path)

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    md_path = output_dir / f"eval_score_{stamp}.md"
    json_path = output_dir / f"eval_score_{stamp}.json"

    previous = latest_previous(output_dir, json_path)
    results = [load_dimension(name, inputs[name]) for name in DIMENSIONS]
    report, payload = render(results, stamp, previous)
    md_path.write_text(report + "\n", encoding="utf-8")
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"[eval-score] total={payload['total']} overall={payload['overall']} "
          f"safety={payload['safety_gate']} report={md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
