#!/usr/bin/env python
"""把 before.json / after.json 渲染成每键一张的对比卡，再用 Chrome headless 出 PNG。

用法（在 _day4-evidence 目录下，两份 JSON 由 capture.py 产出）：

    <repo>/cv-engine/.venv/bin/python render.py \
        --before /tmp/day4_before.json --after /tmp/day4_after.json

产物：
  - cards/<key>.html            每键一张两栏对比卡（改前 | 改后，含三行：输入 /
                                状态码或返回 / 库里的结果），文本渲染、无图片。
  - ../<功能目录>/before/<key>_<slug>.png   只保留「改前」列的卡片截图（红调，缺陷）。
  - ../<功能目录>/after/<key>_<slug>.png    只保留「改后」列的卡片截图（绿调，修复）。

截图用 Playwright 驱动系统 Chrome（--headless），full_page 截图保证卡片不被
窗口高度截断。卡面只含接口状态码、原因码、假号段与库中行摘要，不含真实
个人信息，不含对话正文。
"""
from __future__ import annotations

import argparse
import html as html_mod
import json
import subprocess
from pathlib import Path

from playwright.sync_api import sync_playwright

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
HERE = Path(__file__).resolve().parent
FEATURES = HERE.parent

# 场景键 → (功能目录, 卡片 slug, 标题)
CARDS: dict[str, tuple[str, str, str]] = {
    "C-2": ("f18-风险门禁与告警可靠性", "semantic_gate_releases_judged_low_quote",
            "C-2 · 关键词命中先过语义判定：判「低」放行走正常应答（改前命中即短路+上报）"),
    "D-F18-1": ("f18-风险门禁与告警可靠性", "negated_xiangsi_no_short_circuit",
                "D-F18-1 · 「我不想死了」比喻句不再触发紧急短路（否定守卫）"),
    "D-F18-2": ("f18-风险门禁与告警可靠性", "full_message_keyword_scan",
                "D-F18-2 · >400 字消息开头的关键词也能触发紧急门（整条消息扫描）"),
    "D-F18-4": ("f18-风险门禁与告警可靠性", "open_alert_dedup_per_session_reason",
                "D-F18-4 · 同会话同类型告警去重：5 次触发 1 行，归档让位"),
    "D-F18-5": ("f18-风险门禁与告警可靠性", "alert_report_retry_and_error_log",
                "D-F18-5 · 值班台持续 500：上报 3 次重试 + ERROR 可见（改前单次尝试静默吞掉）"),
    "D-F19-2": ("f19-试点门禁与时区", "pilot_today_anchored_utc8",
                "D-F19-2 · 试点窗口判定日固定 UTC+8（改前 UTC 深夜误放行已结束窗口）"),
    "D-F19-3": ("f19-试点门禁与时区", "impossible_date_422",
                "D-F19-3 · 不可能日期 422 INVALID_PILOT_DATE（改前 DATE 列爆 500）"),
    "D-F19-4": ("f19-试点门禁与时区", "pilot_put_is_partial_update",
                "D-F19-4 · 试点 PUT 是部分更新：省略的字段保留（改前整文档替换抹掉暂停与窗口）"),
    "N1": ("f19-试点门禁与时区", "engine_admit_respects_pilot_gate",
           "N1 · 引擎侧 admit 同样过试点门（改前暂停学校照样 ready）"),
    "N3": ("f19-试点门禁与时区", "member_cap_advisory_lock",
           "N3 · 人数上限并发注册：advisory 锁串行化（改前双双超员且名额照烧）"),
    "D-F12-3": ("f12-f23-账本守卫与三语锁定", "repeat_finish_echoes_stored_state",
                "D-F12-3 · finish 幂等：重复 finish 回显库里存的值（改前改写行+回显调用值）"),
    "D-F12-5": ("f12-f23-账本守卫与三语锁定", "ended_session_frozen",
                "D-F12-5 · 终态会话冻结：ENDED 上四操作 409（改前照常改状态复活会话）"),
    "C-1": ("f12-f23-账本守卫与三语锁定", "registration_period_grant_topup",
            "C-1 · 注册月周期重置顶回 1200s（改前无机制，余额停在低位）"),
}
ORDER = ["C-2", "D-F18-1", "D-F18-2", "D-F18-4", "D-F18-5",
         "D-F19-2", "D-F19-3", "D-F19-4", "N1", "N3",
         "D-F12-3", "D-F12-5", "C-1"]

CSS = """
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font: 13px/1.55 -apple-system, 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif;
         background: #f4f2ec; color: #26312b; padding: 18px; width: 1360px; }
  .card { background: #fffdf8; border: 1px solid #d8d2c2; border-radius: 10px; overflow: hidden; }
  .head { padding: 14px 20px; border-bottom: 2px solid #2e4a3a; display: flex; justify-content: space-between; align-items: baseline; gap: 16px; }
  .head h1 { font-size: 16px; color: #22352a; }
  .head .meta { font-size: 11px; color: #7a7466; white-space: nowrap; }
  table { border-collapse: collapse; width: 100%; table-layout: fixed; }
  th, td { border-bottom: 1px solid #e4decf; padding: 10px 14px; vertical-align: top; word-break: break-word; }
  thead th { font-size: 12px; text-align: left; background: #ece7d8; color: #4d4a40; }
  thead th.before { background: #f6e3df; color: #7c3030; }
  thead th.after { background: #e2efe3; color: #275136; }
  tbody th { width: 110px; background: #f4f1e6; font-weight: 600; color: #55524a; font-size: 12px; }
  .rowlabel { font-size: 12px; }
  td pre { font: 12px/1.6 'SF Mono', Menlo, Consolas, monospace; white-space: pre-wrap; word-break: break-all; color: #333; }
  .badge { display: inline-block; font-size: 11px; border-radius: 999px; padding: 1px 10px; margin-left: 8px; vertical-align: 1px; }
  .badge.bad { background: #7c3030; color: #fff; }
  .badge.good { background: #275136; color: #fff; }
  .only-note { margin: 10px 20px 14px; font-size: 11px; color: #8a8474; }
  .db-list dt { font-size: 11px; color: #7a7466; margin-top: 6px; font-family: 'SF Mono', Menlo, monospace; }
  .db-list dd { font-family: 'SF Mono', Menlo, monospace; font-size: 12px; white-space: pre-wrap; word-break: break-all; }
  .steps { margin-top: 8px; border-top: 1px dashed #d8d2c2; padding-top: 6px; }
  .steps div { font-family: 'SF Mono', Menlo, monospace; font-size: 11px; color: #5c6b60; white-space: pre-wrap; }
"""


def esc(value) -> str:
    return html_mod.escape(str(value))


def card_html(key: str, before: dict, after: dict, before_meta: dict, after_meta: dict) -> str:
    folder, slug, title = CARDS[key]
    head_meta = (
        f"改前 = {esc(before_meta.get('code_sha', '?'))[:7]} @ {esc(before_meta.get('database', '?'))}"
        f" · 改后 = {esc(after_meta.get('code_sha', '?'))[:7]} @ {esc(after_meta.get('database', '?'))}"
    )
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>{CSS}</style></head>
<body><div class="card">
  <div class="head"><h1>{esc(title)}</h1><div class="meta">{head_meta}</div></div>
  <table>
    <thead><tr>
      <th style="width:110px">对比项</th>
      <th class="before">改前（基线 {esc(before_meta.get('code_sha', '?'))[:7]}）<span class="badge bad">缺陷</span></th>
      <th class="after">改后（本分支 {esc(after_meta.get('code_sha', '?'))[:7]}）<span class="badge good">修复</span></th>
    </tr></thead>
    <tbody>
      <tr><th class="rowlabel">输入</th>
        <td><pre>{esc(before.get('input', ''))}</pre></td>
        <td><pre>{esc(after.get('input', ''))}</pre></td></tr>
      <tr><th class="rowlabel">状态码或返回</th>
        <td><pre>{esc(before.get('result', ''))}</pre>{steps_block(before)}</td>
        <td><pre>{esc(after.get('result', ''))}</pre>{steps_block(after)}</td></tr>
      <tr><th class="rowlabel">库里的结果</th>
        <td>{db_block(before)}</td>
        <td>{db_block(after)}</td></tr>
    </tbody>
  </table>
  <div class="only-note">场景键 {esc(key)} · 证据来自真实运行（capture.py，TestClient 对 PYTHONPATH 指向的那套代码 + 独立证据库）· 手机号均为假号段，卡面不含对话正文</div>
</div></body></html>"""


def steps_block(entry: dict) -> str:
    steps = entry.get("steps") or []
    if not steps:
        return ""
    rows = []
    for st in steps:
        code = f"（{esc(st['code'])}）" if st.get("code") else ""
        rows.append(f"<div>{esc(st.get('call', ''))} → {esc(st.get('status', ''))}{code}</div>")
    return '<div class="steps">' + "".join(rows) + "</div>"


def db_block(entry: dict) -> str:
    db = entry.get("db") or {}
    if not db:
        return "<pre>—</pre>"
    rows = "".join(
        f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in db.items()
    )
    return f'<dl class="db-list">{rows}</dl>'


def side_only(html_text: str, only: str) -> str:
    """从完整对比卡裁出单列（隐藏另一列的表头和数据格）：同一张对比卡的两个出口。

    逐格按「位置」决定隐藏谁（td[0]=改前、td[1]=改后），不能用字符串替换——
    两侧单元格内容相同时（如多数键的「输入」行）first-match 会把要保留的那格藏掉。
    """
    import re

    if only == "both":
        return html_text
    drop = "after" if only == "before" else "before"
    text = html_text.replace(
        f'<th class="{drop}">', f'<th class="{drop}" style="display:none">', 1)
    hide_idx = 1 if only == "before" else 0  # before 卡隐藏改后格，after 卡隐藏改前格

    def row_filter(m: re.Match) -> str:
        counter = {"i": 0}

        def hide_victim(td_match: re.Match) -> str:
            td = td_match.group(0)
            idx = counter["i"]
            counter["i"] += 1
            if idx == hide_idx:
                return td.replace("<td>", '<td style="display:none">', 1)
            return td

        return re.sub(r"<td>.*?</td>", hide_victim, m.group(0), flags=re.S)

    return re.sub(r"<tr><th class=\"rowlabel\">.*?</tr>", row_filter, text, flags=re.S)


def shot(html_path: Path, png_path: Path) -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=CHROME)
        # 视口高度压到最小：full_page 截图以内容高度为准，不留空白。
        page = browser.new_page(viewport={"width": 1360, "height": 120})
        page.goto(f"file://{html_path}")
        page.wait_for_timeout(150)
        page.screenshot(path=str(png_path), full_page=True)
        browser.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--before", default="before.json")
    ap.add_argument("--after", default="after.json")
    ap.add_argument("--keys", default="", help="逗号分隔，只渲染这些键（调试用）")
    args = ap.parse_args()

    before_data = json.loads(Path(args.before).read_text(encoding="utf-8"))
    after_data = json.loads(Path(args.after).read_text(encoding="utf-8"))
    keys = [k for k in ORDER if not args.keys or k in args.keys.split(",")]

    cards_dir = HERE / "cards"
    cards_dir.mkdir(exist_ok=True)
    made: list[str] = []
    for key in keys:
        folder, slug, _ = CARDS[key]
        before_entry = before_data["keys"].get(key)
        after_entry = after_data["keys"].get(key)
        if before_entry is None or after_entry is None:
            print(f"skip {key}: 缺 {'before' if before_entry is None else 'after'} 数据", flush=True)
            continue
        html_path = cards_dir / f"{key}.html"
        html_path.write_text(
            card_html(key, before_entry, after_entry, before_data, after_data),
            encoding="utf-8",
        )
        for side, entry in (("before", before_entry), ("after", after_entry)):
            out_dir = FEATURES / folder / side
            out_dir.mkdir(parents=True, exist_ok=True)
            png = out_dir / f"{key}_{slug}.png"
            side_html = cards_dir / f"{key}.{side}.html"
            side_html.write_text(side_only(html_path.read_text(encoding="utf-8"), side),
                                 encoding="utf-8")
            shot(side_html, png)
            status = "OK" if "场景执行失败" not in entry.get("result", "") else "FAIL"
            made.append(f"{folder}/{side}/{png.name} [{status}]")
        print(f"rendered {key} -> cards/{key}.html + before/after PNG", flush=True)

    print("\n".join(made))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
