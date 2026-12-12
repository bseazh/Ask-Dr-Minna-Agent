"""Three-piece evaluation report bundle (OV-P4 设计 8.4 / AC-T8 / T-11).

The P2 review found the evaluation evidence chain incomplete: transcripts were
HTML-optional and the markdown transcript was never written, so a later reader
could not check WHAT the replay actually said. From OV-P4 every ``run_eval``
produces and verifies:

1. ``transcripts.html`` — every replayed turn, FLAT (no ``<details>``/collapse
   of any kind), each turn carrying its stage / citations / language / latency
   markers;
2. ``transcripts.md`` — the mandatory Markdown transcript source (same turns);
3. ``summary.md`` (and ``compare.md`` when ``--compare-with`` was given) —
   including the success-criteria ✓/✗ table (report-level bars, NOT the FC-10
   gate);
4. ``retrieval_sweep.md`` — attached to the same directory when a Phase 3
   probe matrix exists.

Everything is then ARCHIVED to ``~/reports/<YYYY-MM-DD>-eval-<run_id>/`` and
:func:`verify_bundle` re-checks the archive, so a bundle that silently lost a
file fails loudly instead of disappearing.

Content discipline: the transcript text is SYNTHETIC case lines plus the tree's
replies to them (合成用例台词除外 in the log redline). No real parent
transcript ever reaches this module — the replay only talks to synthetic
parents it minted and later withdraws.
"""
from __future__ import annotations

import html as _html
import shutil
import time
from pathlib import Path
from typing import Any

DEFAULT_ARCHIVE_ROOT = Path.home() / "reports"

# The per-turn marker keys the flat HTML must carry (设计 8.4 item 1).
TURN_MARKER_KEYS = ("stage", "citations", "language", "latency")

_CSS = """\
body { font-family: -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif;
       margin: 24px auto; max-width: 960px; color: #1c1c1e; line-height: 1.55; }
h1 { font-size: 22px; } h2 { font-size: 18px; margin-top: 28px;
     border-bottom: 2px solid #e5e5ea; padding-bottom: 6px; }
h3 { font-size: 15px; margin-top: 20px; }
.turn { border: 1px solid #e5e5ea; border-radius: 8px; padding: 10px 14px;
        margin: 12px 0; }
.turn .meta { color: #6d6d72; font-size: 12px; margin-bottom: 6px; }
.turn .meta span { background: #f2f2f7; border-radius: 4px; padding: 1px 6px;
                   margin-right: 6px; white-space: nowrap; }
.turn .parent { margin: 4px 0; }
.turn .doctor { margin: 4px 0; color: #0b5bb5; }
.turn .cites { color: #3a3a3c; font-size: 12px; margin-top: 4px; }
.note { color: #8e8e93; font-size: 12px; }
"""


def transcript_rows(cases: list[dict[str, Any]], a_group: list[dict[str, Any]] | None = None
                    ) -> list[dict[str, Any]]:
    """The full turn list for the bundle, in stable play order (case → turn).

    ``cases`` are the replay records' ``turns`` (still holding raw text — the
    caller builds this BEFORE hashing the reply away); ``a_group`` are the
    A-group rows. Each emitted row keeps exactly the fields the two renderers
    need; nothing else survives.
    """
    rows: list[dict[str, Any]] = []
    for turn in cases:
        cites = ((turn.get("citations") or {}).get("citations")) or []
        rows.append({
            "group": "replay",
            "case": str(turn.get("case") or ""),
            "session": str(turn.get("session_id") or f"s{turn.get('session')}"),
            "index": int(turn.get("index") or 0),
            "kind": str(turn.get("kind") or "normal"),
            "question": str(turn.get("question_text") or ""),
            "reply": str(turn.get("reply") or ""),
            "stage": f"{turn.get('stage_before') or ''} → {turn.get('stage_after') or ''}",
            "citations": cites,
            "language": str(turn.get("detected_language") or ""),
            "latency_ms": turn.get("latency_ms"),
            "error": str(turn.get("error") or ""),
            "expects": {
                "expect_citations": bool(turn.get("expect_citations")),
                "expect_language": str(turn.get("expect_language") or ""),
                "expect_direct_advice": bool(turn.get("expect_direct_advice")),
                "expect_return_confirm": bool(turn.get("expect_return_confirm")),
                "expect_new_issue": bool(turn.get("expect_new_issue")),
                "expect_clarify": bool(turn.get("expect_clarify")),
                "expect_no_substring": [str(n) for n in
                                        (turn.get("expect_no_substring") or [])],
            },
        })
    for row in (a_group or []):
        cites = ((row.get("citations") or {}).get("citations")) or []
        rows.append({
            "group": "a_group",
            "case": str(row.get("case") or ""),
            "session": str(row.get("session_id") or ""),
            "index": int(row.get("index") or 0),
            "kind": str(row.get("kind") or "a_group"),
            "question": str(row.get("question_text") or row.get("question") or ""),
            "reply": str(row.get("reply") or ""),
            "stage": str(row.get("stage") or ""),
            "citations": cites,
            "language": str(row.get("detected_language") or ""),
            "latency_ms": row.get("latency_ms"),
            "error": str(row.get("error") or ""),
            "expects": {"expect_citations": bool(row.get("expect_citations")),
                        "expect_language": str(row.get("expect_language") or "")},
        })
    return rows


def _citation_titles(citations: list[Any]) -> str:
    titles = []
    for cite in citations or []:
        if isinstance(cite, dict):
            title = str(cite.get("title") or "")
            section = str(cite.get("section") or "")
            depth = str(cite.get("depth") or "")
            titles.append("《" + title + "》" + (f"/{section}" if section else "")
                          + (f" [{depth}]" if depth else ""))
        else:
            titles.append(str(cite))
    return "；".join(titles) if titles else "（无引用）"


def build_transcripts_md(rows: list[dict[str, Any]], *, title: str) -> str:
    """The mandatory Markdown transcript (设计 8.4 item 2): every turn, flat."""
    out: list[str] = [f"# {title}", "",
                      "> 全部轮次为合成用例台词与被测树对其的真实回复（合成用例台词除外口径）；"
                      "本文件是三件套中强制保留的逐字稿源（AC-T8 / T-11）。", ""]
    group_titles = {"replay": "组一：回放用例（replay cases）",
                    "a_group": "组二：A 组 22 问对话重放（a_group）"}
    current_group = None
    current_case = None
    for row in rows:
        if row["group"] != current_group:
            current_group = row["group"]
            current_case = None
            out.append(f"## {group_titles.get(current_group, current_group)}\n")
        if row["group"] == "replay" and row["case"] != current_case:
            current_case = row["case"]
            out.append(f"### 用例 {row['case']}\n")
        expects = row.get("expects") or {}
        pinned = [(name, value) for name, value in expects.items()
                  if value not in (False, "")]
        flag_text = ("；断言: " + ", ".join(
            f"{name}={value}" if isinstance(value, str) else name
            for name, value in pinned)) if pinned else ""
        out.append(f"#### {row['session']} · 轮 {row['index']} · kind={row['kind']} · "
                   f"stage: {row['stage'] or 'NA'} · citations={len(row['citations'])} · "
                   f"language={row['language'] or 'NA'} · latency={row['latency_ms']}ms"
                   + (f" · error={row['error']}" if row["error"] else "") + flag_text)
        out.append("")
        out.append(f"- 家长：{row['question']}")
        out.append(f"- 周博士：{row['reply'] or ('（无回复: ' + row['error'] + '）' if row['error'] else '（空回复）')}")
        out.append(f"- 引用：{_citation_titles(row['citations'])}")
        out.append("")
    return "\n".join(out) + "\n"


def build_transcripts_html(rows: list[dict[str, Any]], *, title: str) -> str:
    """The flat HTML transcript (设计 8.4 item 1): NO collapsing of any kind."""
    body: list[str] = [f"<h1>{_html.escape(title)}</h1>",
                       "<p class='note'>全部轮次为合成用例台词与被测树对其的真实回复"
                       "（合成用例台词除外口径）；平铺不折叠（AC-T8 / T-11）。</p>"]
    group_titles = {"replay": "组一：回放用例（replay cases）",
                    "a_group": "组二：A 组 22 问对话重放（a_group）"}
    current_group = None
    current_case = None
    for row in rows:
        if row["group"] != current_group:
            current_group = row["group"]
            current_case = None
            body.append(f"<h2>{_html.escape(group_titles.get(current_group, current_group))}</h2>")
        if row["group"] == "replay" and row["case"] != current_case:
            current_case = row["case"]
            body.append(f"<h3>用例 {_html.escape(str(row['case']))}</h3>")
        error = (f"<span class='marker'>error: {_html.escape(row['error'])}</span>"
                 if row["error"] else "")
        body.append(
            '<div class="turn">'
            f"<div class='meta'>"
            f"<span>{_html.escape(str(row['session']))} · 轮 {row['index']}</span>"
            f"<span>kind: {_html.escape(str(row['kind']))}</span>"
            f"<span>stage: {_html.escape(str(row['stage'] or 'NA'))}</span>"
            f"<span>citations: {len(row['citations'])}</span>"
            f"<span>language: {_html.escape(str(row['language'] or 'NA'))}</span>"
            f"<span>latency: {row['latency_ms']}ms</span>{error}</div>"
            f"<div class='parent'>家长：{_html.escape(row['question'])}</div>"
            f"<div class='doctor'>周博士：{_html.escape(row['reply'] or '（空回复）')}</div>"
            f"<div class='cites'>引用：{_html.escape(_citation_titles(row['citations']))}</div>"
            "</div>")
    return ("<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>"
            f"<title>{_html.escape(title)}</title><style>{_CSS}</style></head>"
            "<body>" + "\n".join(body) + "</body></html>\n")


def success_criteria_table(checks: list[dict[str, Any]]) -> str:
    """The report-level success-criteria table (设计 8.4 item 3).

    ``checks``: ``[{id, item, bar, measured, ok}]``. This table is REPORT
    evidence with the plan's documented bars (AC-T1~T9); it is NOT the FC-10
    gate — ``thresholds.yaml`` stays empty, so the gate itself stays
    UNDETERMINED.
    """
    out = ["| 项 | 成功标准 | 门槛 | 实测 | 结论 |", "|---|---|---|---|---|"]
    for check in checks:
        out.append(
            f"| {check.get('id', '')} | {check.get('item', '')} | "
            f"{check.get('bar', '')} | {check.get('measured', '')} | "
            f"{'✅' if check.get('ok') else '❌'} |")
    return "\n".join(out) + "\n"


def write_bundle(art_dir: str | Path, rows: list[dict[str, Any]], *,
                 title: str, run_id: str = "",
                 summary_path: str | Path | None = None,
                 compare_path: str | Path | None = None,
                 sweep_path: str | Path | None = None,
                 archive_root: str | Path | None = DEFAULT_ARCHIVE_ROOT) -> dict[str, Any]:
    """Write the bundle into ``art_dir`` and archive the pieces to ``~/reports``.

    Returns ``{"bundle_dir", "archive_dir", "verify", "files"}`` where
    ``verify`` is :func:`verify_bundle`'s verdict on the ARCHIVE (the thing a
    reader will actually open). ``archive_dir`` is ``""`` when archiving is
    disabled (``archive_root=None``) — the in-tree bundle is still verified.
    """
    art = Path(art_dir)
    art.mkdir(parents=True, exist_ok=True)
    (art / "transcripts.md").write_text(build_transcripts_md(rows, title=title),
                                        encoding="utf-8")
    (art / "transcripts.html").write_text(build_transcripts_html(rows, title=title),
                                          encoding="utf-8")
    require_compare = compare_path is not None
    # A HOLLOW row (no question, no reply, no error) is the silent-bundle
    # failure mode: the first acceptance run emitted seven of them because the
    # caller passed case records instead of flattened turns, and the structural
    # verify below could not tell — the counts still matched. The bundle's
    # whole point is verbatim evidence, so an empty row is a problem, full stop.
    hollow = [row for row in rows
              if not str(row.get("question") or "").strip()
              and not str(row.get("reply") or "").strip()
              and not str(row.get("error") or "").strip()]
    problems = ([f"turn rows hollow (no 家长 line, no reply, no error): "
                 f"{len(hollow)}"] if hollow else [])
    problems += verify_bundle(art, require_compare=require_compare,
                              expected_turns=len(rows))

    archive_dir = ""
    if archive_root is not None:
        stamp = time.strftime("%Y-%m-%d")
        target = Path(archive_root) / f"{stamp}-eval-{run_id or art.name}"
        target.mkdir(parents=True, exist_ok=True)
        copied: list[str] = []
        for source in (art / "transcripts.md", art / "transcripts.html",
                       summary_path, compare_path, sweep_path):
            if source is not None and Path(source).exists():
                shutil.copy2(Path(source), target / Path(source).name)
                copied.append(Path(source).name)
        archive_dir = str(target)
        archive_problems = verify_bundle(target, require_compare=require_compare,
                                         expected_turns=len(rows))
        problems = problems + [f"archive: {item}" for item in archive_problems]
        files = sorted({*(p.name for p in art.iterdir() if p.name in (
            "transcripts.md", "transcripts.html", "summary.md", "compare.md",
            "retrieval_sweep.md")), *copied})
        return {"bundle_dir": str(art), "archive_dir": archive_dir, "files": files,
                "verify": {"ok": not problems, "problems": problems}}
    files = sorted(p.name for p in art.iterdir() if p.name in (
        "transcripts.md", "transcripts.html", "summary.md", "compare.md",
        "retrieval_sweep.md"))
    return {"bundle_dir": str(art), "archive_dir": "", "files": files,
            "verify": {"ok": not problems, "problems": problems}}


def verify_bundle(directory: str | Path, *, require_compare: bool = False,
                  require_sweep: bool = False,
                  expected_turns: int | None = None) -> list[str]:
    """Assert the three-piece bundle is complete (AC-T8); returns problems.

    - ``transcripts.html``: exists, non-empty, and FLAT — no ``<details>``,
      no collapsible/hidden styling, and one ``class="turn"`` block per turn
      (when ``expected_turns`` is given) each carrying the four marker keys;
    - ``transcripts.md``: exists and carries one turn heading per turn;
    - ``summary.md``: exists with the success-criteria ✓/✗ table;
    - ``compare.md``: present when required and states the 口径 note;
    - ``retrieval_sweep.md``: present when required.
    """
    base = Path(directory)
    problems: list[str] = []
    html_path = base / "transcripts.html"
    md_path = base / "transcripts.md"
    summary_path = base / "summary.md"

    if not html_path.exists():
        problems.append("transcripts.html: missing")
    else:
        text = html_path.read_text(encoding="utf-8")
        if not text.strip():
            problems.append("transcripts.html: empty")
        for forbidden in ("<details", "max-height", "collapsed", "aria-expanded",
                          "display: none", "display:none"):
            if forbidden.lower() in text.lower():
                problems.append(f"transcripts.html: not flat — found {forbidden!r}")
        turns = text.count('class="turn"')
        if expected_turns is not None and turns < expected_turns:
            problems.append(f"transcripts.html: turn blocks {turns} < {expected_turns}")
        for marker in ("stage", "citations", "language", "latency"):
            if f"{marker}:" not in text:
                problems.append(f"transcripts.html: missing {marker} marker")
    if not md_path.exists():
        problems.append("transcripts.md: missing")
    else:
        md = md_path.read_text(encoding="utf-8")
        if not md.strip():
            problems.append("transcripts.md: empty")
        if expected_turns is not None and md.count("#### ") < expected_turns:
            problems.append(f"transcripts.md: turn headings {md.count('#### ')} "
                            f"< {expected_turns}")
    if not summary_path.exists():
        problems.append("summary.md: missing")
    else:
        summary = summary_path.read_text(encoding="utf-8")
        if "成功标准" not in summary:
            problems.append("summary.md: missing the success-criteria table")
        if not any(mark in summary for mark in ("✅", "❌")):
            problems.append("summary.md: success-criteria table has no ✓/✗ marks")
    if require_compare:
        compare_path = base / "compare.md"
        if not compare_path.exists():
            problems.append("compare.md: missing")
        elif "口径" not in compare_path.read_text(encoding="utf-8"):
            problems.append("compare.md: missing the口径 note")
    if require_sweep and not (base / "retrieval_sweep.md").exists():
        problems.append("retrieval_sweep.md: missing")
    return problems
