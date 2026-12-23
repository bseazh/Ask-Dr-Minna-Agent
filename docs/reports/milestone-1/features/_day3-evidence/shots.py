#!/usr/bin/env python
"""页面截图（真实运行）：C-3 后台「数据申请」页 / D-F14-2 家长锁定，两套栈同一脚本。

用法（在 _day3-evidence 目录下）：

    cv-engine/.venv/bin/python shots.py --side after \
        --api 18118 --fe http://127.0.0.1:5298 \
        --out "../f14-删除申请硬删与拦截/after"

    cv-engine/.venv/bin/python shots.py --side before \
        --api 18138 --fe http://127.0.0.1:5299 \
        --out "../f14-删除申请硬删与拦截/before"

前置（总控/自己起）：
  - after 栈：业务 API 127.0.0.1:18118（HEAD 代码 + minna_e2e），
    前端 vite 5298（主工作区 cv-engine/frontend，MINNA_CORE_PROXY_TARGET=18118）。
  - before 栈：业务 API 127.0.0.1:18138（/tmp/minna-base 代码 + minna_base_evidence），
    前端 vite 5299（/tmp/minna-base/cv-engine/frontend，node_modules 软链到主工作区，
    MINNA_CORE_PROXY_TARGET=18138）。
  - 两边库里都已跑 scripts/bootstrap_staff.py 播种证据运营账号（假号段 +8613800138021）。

脚本做四件事：清掉本脚本固定假号段的旧数据 → OTP 建家长、提交删除申请 →
运营密码登录 → 浏览器截图（后台 1280×720 / 家长 375×812）。改前与改后跑同一份
脚本，页面的差异就是缺陷证据：
  - C-3 改后：/admin/requests 有「数据申请」工作列表 + 执行删除的二次确认弹窗；
    改前：后台侧边栏根本没有「数据申请」入口（截 /admin/users）。
  - D-F14-2 改后：受理后家长访问 /parent/account-data 被弹回 /login；
    改前：同一页面照常渲染出数据卡。

不打印密码/令牌；页面截图里的号码均为假号段。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

API = "http://127.0.0.1:{port}/api/v1"
LOCALE_INIT = "window.localStorage.setItem('cyberverse.locale', 'zh-CN')"

OPS_PHONE = "+8613800138021"
# 凭据不入库（仓库铁律）：运营密码由 bootstrap_staff.py 播种时用的同一个环境变量提供。
OPS_PASSWORD = os.environ.get("MINNA_EVIDENCE_OPS_PASSWORD", "")
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

# 默认拒（default-deny）：--db 只允许两个证据库——本脚本会按假号段清理数据行。
ALLOWED_EVIDENCE_DBS = ("minna_evidence", "minna_base_evidence")

# 固定假号段的旧申请/会话清理。minute_ledger 是 append-only（DELETE 被触发器拦、
# 只有 TRUNCATE 放行），家长账号行因此保留复用：OTP 登录对已有账号就是再签发一个 token，
# 幂等可重跑。
CLEAN_SQL = """
DELETE FROM deletion_requests WHERE user_id IN (SELECT id FROM users WHERE phone_e164 = :'p');
DELETE FROM action_plans WHERE user_id IN (SELECT id FROM users WHERE phone_e164 = :'p');
DELETE FROM session_reports WHERE user_id IN (SELECT id FROM users WHERE phone_e164 = :'p');
DELETE FROM session_memory WHERE session_id IN (SELECT id FROM chat_sessions WHERE user_id IN (SELECT id FROM users WHERE phone_e164 = :'p'));
DELETE FROM chat_messages WHERE session_id IN (SELECT id FROM chat_sessions WHERE user_id IN (SELECT id FROM users WHERE phone_e164 = :'p'));
DELETE FROM chat_sessions WHERE user_id IN (SELECT id FROM users WHERE phone_e164 = :'p');
DELETE FROM memory_commit_jobs WHERE user_id IN (SELECT id FROM users WHERE phone_e164 = :'p');
DELETE FROM consent_records WHERE user_id IN (SELECT id FROM users WHERE phone_e164 = :'p');
"""


def psql(db: str, sql: str, params: dict[str, str]) -> None:
    args = ["psql", "-h", "127.0.0.1", "-U", "Apple", "-d", db, "-v", "ON_ERROR_STOP=1", "-q"]
    for key, value in params.items():
        args += ["--set", f"{key}={value}"]
    subprocess.run(args, input=sql, text=True, check=True, capture_output=True)


def api_base(port: int) -> str:
    return API.format(port=port)


def otp_login(client: httpx.Client, phone: str) -> str:
    r = client.post("/auth/sms/send", json={"phone_e164": phone})
    assert r.status_code == 200, f"sms/send -> {r.status_code} {r.text[:200]}"
    r = client.post("/auth/sms/verify", json={"phone_e164": phone, "otp_code": "123456"})
    assert r.status_code == 200, f"sms/verify -> {r.status_code} {r.text[:200]}"
    return r.json()["access_token"]


def password_login(client: httpx.Client, phone: str, password: str) -> str:
    r = client.post("/auth/password/login", json={"account": phone, "password": password})
    assert r.status_code == 200, f"password/login -> {r.status_code} {r.text[:200]}"
    return r.json()["access_token"]


def submit_delete(client: httpx.Client, token: str) -> str:
    r = client.post("/requests", json={"request_type": "delete"},
                    headers={"Authorization": f"Bearer {token}"})
    if r.status_code == 201:
        return r.json()["id"]
    assert r.status_code == 409, f"POST /requests -> {r.status_code} {r.text[:200]}"
    # 上一轮遗留的开放申请：复用它（受理/执行断言所需状态一致）。
    me = client.get("/requests/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200, me.text[:200]
    for row in me.json().get("requests", me.json() if isinstance(me.json(), list) else []):
        if row.get("request_type") == "delete" and row.get("status") in ("submitted", "accepted"):
            return row["id"]
    raise AssertionError("409 但找不到可复用的开放删除申请")


def accept(client: httpx.Client, rid: str, ops_token: str) -> None:
    r = client.post(f"/admin/requests/{rid}/accept", headers={"Authorization": f"Bearer {ops_token}"})
    assert r.status_code == 200, f"accept -> {r.status_code} {r.text[:200]}"


def init_script(token: str, role: str | None) -> str:
    lines = [LOCALE_INIT, f"window.localStorage.setItem('minna_parent_token', '{token}')"]
    if role == "ops":
        lines = [
            LOCALE_INIT,
            f"window.localStorage.setItem('minna_admin_token', '{token}')",
            "window.localStorage.setItem('minna_admin_role', 'ops')",
        ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--side", choices=["after", "before"], required=True)
    ap.add_argument("--api", type=int, required=True)
    ap.add_argument("--fe", required=True)
    ap.add_argument("--db", required=True, help="库名（本脚本的固定假号段清理用）")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    parent_phone = "+8617700138031" if args.side == "after" else "+8617700138041"
    if not OPS_PASSWORD:
        print("需要 MINNA_EVIDENCE_OPS_PASSWORD（与 bootstrap_staff.py 播种时一致）", file=sys.stderr)
        return 2
    if args.db not in ALLOWED_EVIDENCE_DBS:
        print(
            f"拒绝执行：--db {args.db} 不在允许清单 {', '.join(ALLOWED_EVIDENCE_DBS)}"
            "（本脚本会按假号段 DELETE 数据行，default-deny）",
            file=sys.stderr,
        )
        return 2
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    psql(args.db, CLEAN_SQL, {"p": parent_phone})

    with httpx.Client(base_url=api_base(args.api), timeout=30) as c:
        parent_token = otp_login(c, parent_phone)
        ph = {"Authorization": f"Bearer {parent_token}"}
        assert c.post("/consent/accept", json={}, headers=ph).status_code == 200
        rid = submit_delete(c, parent_token)
        ops_token = password_login(c, OPS_PHONE, OPS_PASSWORD)
        # 受理动作放在各自的分支里：改后走后台页面上的「受理」按钮（页面即证据），
        # 改前后台没有页面，直接调受理接口。

    meta: dict = {"side": args.side, "api": args.api, "fe": args.fe, "request_id": rid,
                  "parent_phone": parent_phone, "shots": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=CHROME)

        # ---- C-3：后台页 -----------------------------------------------------
        page = browser.new_page(viewport={"width": 1280, "height": 720})
        page.add_init_script(init_script(ops_token, "ops"))
        if args.side == "after":
            page.goto(f"{args.fe}/admin/requests", wait_until="domcontentloaded", timeout=60_000)
            row = page.get_by_test_id(f"dr-row-{rid}")
            row.wait_for(state="visible", timeout=30_000)
            status_before = page.get_by_test_id(f"dr-status-{rid}").inner_text()
            page.get_by_test_id(f"dr-accept-{rid}").click()
            status_after = status_before
            for _ in range(40):  # 等受理返回刷新状态标签（e2e 同款断言口径）
                status_after = page.get_by_test_id(f"dr-status-{rid}").inner_text()
                if status_after != status_before:
                    break
                time.sleep(0.25)
            page.get_by_test_id(f"dr-execute-{rid}").click()
            page.get_by_test_id("dr-confirm-dialog").wait_for(state="visible", timeout=15_000)
            time.sleep(0.4)  # 弹窗过渡动画落定
            shot = out_dir / "c3-admin-requests-confirm-dialog.png"
            page.screenshot(path=str(shot))
            dialog_text = page.get_by_test_id("dr-confirm-dialog").inner_text()
            page.get_by_test_id("dr-confirm-cancel").click()  # 收场：不真的执行
            meta["shots"].append({
                "file": shot.name, "page": "/admin/requests", "viewport": "1280x720",
                "row_status": f"{status_before} → 点受理后 {status_after}",
                "confirm_dialog": dialog_text.strip().replace("\n", " / ")[:160],
            })
        else:
            # 改前：后台没有「数据申请」页——缺陷本身就是这张图（侧边栏无入口）。
            page.goto(f"{args.fe}/admin/users", wait_until="domcontentloaded", timeout=60_000)
            page.wait_for_load_state("networkidle", timeout=30_000)
            time.sleep(0.8)
            shot = out_dir / "c3-admin-no-data-requests-entry.png"
            page.screenshot(path=str(shot))
            nav = page.eval_on_selector_all(
                "aside a, nav a", "els => els.map(e => e.innerText.trim()).filter(Boolean)")
            meta["shots"].append({
                "file": shot.name, "page": "/admin/users（改前后台无 /admin/requests 路由）",
                "viewport": "1280x720",
                "sidebar_entries": nav,
                "has_data_requests_entry": any("数据申请" in t for t in nav),
            })
            with httpx.Client(base_url=api_base(args.api), timeout=30) as c2:
                accept(c2, rid, ops_token)

        # ---- D-F14-2：家长端 --------------------------------------------------
        page2 = browser.new_page(viewport={"width": 375, "height": 812})
        page2.add_init_script(init_script(parent_token, "parent"))
        page2.goto(f"{args.fe}/parent/account-data", wait_until="domcontentloaded", timeout=60_000)
        if args.side == "after":
            page2.wait_for_url(lambda url: url.rstrip("/").endswith("/login"), timeout=20_000)
            time.sleep(0.8)
            shot = out_dir / "df14-2-parent-locked-out.png"
            page2.screenshot(path=str(shot))
            card_visible = page2.get_by_test_id("ad-memory-card").count() > 0 and \
                page2.get_by_test_id("ad-memory-card").is_visible()
            meta["shots"].append({
                "file": shot.name, "page": "/parent/account-data → 被 401 ACCOUNT_DELETING 弹回 /login",
                "viewport": "375x812", "final_url": page2.url,
                "memory_card_visible": bool(card_visible),
            })
        else:
            page2.get_by_test_id("ad-memory-card").wait_for(state="visible", timeout=20_000)
            time.sleep(0.6)
            shot = out_dir / "df14-2-parent-page-still-loads.png"
            page2.screenshot(path=str(shot))
            meta["shots"].append({
                "file": shot.name, "page": "/parent/account-data（受理后照常渲染）",
                "viewport": "375x812", "final_url": page2.url,
                "memory_card_visible": True,
            })
        browser.close()

    (out_dir / f"shots-{args.side}.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
