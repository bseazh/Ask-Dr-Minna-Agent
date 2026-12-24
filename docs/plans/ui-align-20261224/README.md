# UI 对齐 20261224 · 用法速查

本计划（`plan.md`）的配套工具用法。差异报告见 `diff-report.md`；证据库说明见 `evidence/README.md`。

## 截图对比工具 `scripts/ui_capture.mjs`

仓库根目录运行。前置：一个活着的 vite dev server（默认 `http://localhost:5299`，其
`MINNA_CORE_PROXY_TARGET` 指向一个在跑的 minna-core，如 `:18118`）；截参考站时需要
07_WEBSITE replica 的 dev server（默认 `http://127.0.0.1:5173`）。

```bash
# 我们站点：16 条家长路由 × 桌面 1440 / 手机 390 → <out>/<route>-<desktop|mobile>.png
node scripts/ui_capture.mjs --out docs/plans/ui-align-20261224/evidence/task-A3/
#   --base  站点根（默认 http://localhost:5299；不可达时脚本直接报错退出）
#   --token 家长 JWT（省略时用 e2e/.staff-credentials.json 的 ops 凭据
#           经 <base>/business-api 自动注册一个已同意家长）
#   --out   输出目录（默认 <当前目录>/screenshots/；建议总是显式传）
#   --ref   改截客户参考站 hash 路由 → <out>/ref-<page>-<desktop|mobile>.png
node scripts/ui_capture.mjs --ref --out /tmp/ref_shots
```

截图为 fullPage；页面按 load + networkidle（8s 兜底）+ 1.5s 稳定期后截取。任何一页
失败脚本以非零码退出并在末尾列出失败清单。任务收尾抓「改后」图（约束 11）即用本工具。

## 390 溢出冒烟闸

```bash
cd cv-engine/frontend
MINNA_E2E_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_e2e' \
  npx playwright test e2e/11-mobile-overflow.spec.ts --reporter=line
```

逐条家长路由在 390×844 断言 `document.documentElement.scrollWidth <= 392`，末尾打印
per-route 结果总表。前置与其余 Playwright e2e 相同：业务 API `:18118`（连 minna_e2e 库）
在跑，vite `:5199` 由 playwright webServer 自动拉起（见 `cv-engine/frontend/playwright.config.ts`）。
回潮溢出的页面在 spec 的 `ROUTES` 表把该行 `gate` 改 `false`（写明 reason，test.fixme 占位），
由负责该页的任务修绿后摘牌。

## 证据目录

`evidence/` 的布局与「改前/改后/notes.md 三节」的硬性要求见 `evidence/README.md`；
每个任务的截图对与说明在 `evidence/task-<ID>/`，全站改前基线在 `evidence/before-baseline/`。
