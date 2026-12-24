# Task B13 · bug 修复包收尾（全计划累积小缺陷清账）

日期：2026-12-24 · 分支 `feat/ui-align-20261224` · 基线 `2b5028f`
提交：`8d76d62 fix(ui-align): B13 guard + dead-link + 404 + gate rows`、`fd0606e fix(ui-align): B13 dead keys + cosmetic sweep`

> **证据形态说明（约束 11 如实申报）**：本任务的交付物是**修复**，不是页面视觉
> 改版——没有「改前/改后截图对」。前后对照 = e2e/spec 证据本身（每条修复的
> covering test 与实测输出，见第三节与 `.superpowers/sdd/plan/task-B13-report.md`）。
> 本目录**不附 PNG，属有意为之**。
>
> **补记（最终修复波 2026-12-24）**：全分支终审要求 404 页（修复 3）补两张
> 实拍：`after-desktop-404.png`（1440×900）与 `after-mobile-404.png`（390 @2x），
> 均为已登录家长带 token 直访 `/parent/nonexistent` 的 after 态（catch-all →
> NotFoundPage，Playwright 实抓）。上文「不附 PNG」自本补记起不再成立，仅此两张。

## 一、改前的问题（为什么要改）——控制器执行期台账逐条

1. **守卫回归（最高优先）**：`/parent/manual-schedule` 在控制器合并 C4 分支时从
   `PARENT_CATALOG_ROUTES`（`src/router/index.ts`）掉行——`ROUTE_TITLES` 有它的
   标题行、toolboxTools 有它的路由，唯独守卫表没有。未登录直访会**直接渲染手册
   页**而不是送去 `/login?redirect=…`（B7 review 捕获）。
2. **死链**：ToolboxPage「返回继续聊天」push 到从未注册的 `/session/:id`——
   vue-router 静默失败，家长点按无反应（Spec 12 从通话进入工具箱的路径）。
3. **无 404 兜底**：未知路径（如 /parent/nonexistent）裸白屏 + 控制台告警。
4. **溢出闸缺行**：e2e/11-mobile-overflow 的 ROUTES 表缺 5 条 manual 路由
   （/disclaimer 真页已在表）。
5. **陈旧断言**：04-home.spec.ts:85 用例仍断言 manual-schedule/checklist 的
   「建设中」占位——C3/C4 建成真页后断言失真（B5N2 台账：BASE 上即红）。
6. **en-US home 390 溢出**（B3N1 台账：scrollWidth 382 > 375/390）。
7. **死 i18n key**：AM5/B1M2/B4M1/B3M2/B9-dropped 各任务点名的一批
   无引用 key 常驻三语字典（i18nKeys 1188 计数虚高）。
8. **死 prefers-reduced-motion 块**：EmergencyPage 尾部对 `.danger-pill:active`
   /`.go-button:active` 设 `transition:none`，QueuePage 对 `.solid-button:active`
   同样——两页任何地方都没有 `transition` 属性，块是死代码（B9/B10 review）。
9. **注释里带十六进制**：CallSummaryPage「#fdfaf5 卡内」、QueuePage「#fbf9f6 r40」
   ——干扰约束 2 的 hex 闸 grep 语义。
10. **硬 sleep**：03-consent-accept.spec.ts:98 `waitForTimeout(3000)` 等回弹
    （B3M4）。
11. **minna-core 文档串过度承诺**：/consent/latest 的 docstring 说 nickname
    会在确认书表单预填——从未发生，B8 是经 /consent/latest 取值做 myplan
    问候（B3M3）。

## 二、改了什么（逐条对应）

| # | 修复 | 文件 |
|---|---|---|
| 1 | 守卫表补回 `/parent/manual-schedule`（带 B13 日期注释）；新增守卫钉子用例 | `src/router/index.ts`、`e2e/16-manual.spec.ts` |
| 2 | 「返回继续聊天」改指 `/parent/chat`（D3 保留的文字聊天页）；注释如实改写 | `src/pages/parent/ToolboxPage.vue` |
| 3 | catch-all `/:pathMatch(.*)*` → 新 `NotFoundPage.vue`（参考语言居中卡 + 404 + 「返回首页」→ /parent，全 token，无参考稿文案按惯例自拟三语）；+3 key `parent.notFound.*` | `src/router/index.ts`、`src/pages/parent/NotFoundPage.vue`、`src/i18n/messages.ts`、新 `e2e/12-404.spec.ts` |
| 3b | **连带修复**：ParentHeader 挂载时无条件 fetch `/auth/me`，无 token 时 401 会被 401→/login 漏斗劫持，把不受守卫的 404 页强行弹去 /login——改为有 token 才 fetch（与网络失败同为静默降级路径，行为面不回退） | `src/components/parent/ParentHeader.vue` |
| 4 | 溢出闸 +5 行 manual-zones/pride/planb/thermometer/schedule（gate:true，实测 390 全 PASS）；表头跳过项注释同步更新 | `e2e/11-mobile-overflow.spec.ts` |
| 5 | 陈旧断言改为断言真页目的地：manual-schedule 的 h1「视觉时间表」、checklist 的 `cl-title` | `e2e/04-home.spec.ts` |
| 6 | **实测不再复现**（BASE 上跑 chaos_and_i18n 全文件 20/20 绿，含 m5 三语 home 375 溢出闸；zh/zh-TW/en 全过）——B1 home 重排已顺带消除该溢出，无需改码；台账记「验证绿」 | 无（验证型） |
| 7 | 死 key 清扫 14 个 ×三语（每个删前全仓 grep 零引用）：quickAsk×3、navAllVideos、consent.versionLabel/withdrawNote、avatarCall.minutesLeft、emergency.kicker/title/reportTitle + B9 点名的 4 个审核台死 key（admin.review.signInTitle/enterDesk、contentReview.selfReviewKpi/colPending）；i18nKeys 钉 1191→**1177**（两段日期注释：+3 notFound、-14 sweep） | `src/i18n/messages.ts`、`tests/unit/i18nKeys.test.ts` |
| 8 | 两个死 prefers-reduced-motion 块整体删除（选删除，不接假 transition） | `EmergencyPage.vue`、`QueuePage.vue` |
| 9 | 两条注释改写为无十六进制措辞；hex 闸 827→825（只减） | `CallSummaryPage.vue`、`QueuePage.vue` |
| 10 | 硬 sleep → **12×250ms 有界采样环**采满 3s 回弹窗（fix round 1 改法：round 0 的 expect.poll 首样本即过、窗口塌缩为 0——见报告 fix round 1 节；现任何样本捕到非 /parent 即红，注入模拟回弹已实测会红） | `e2e/03-consent-accept.spec.ts` |
| 11 | docstring 改为「B8 经 /consent/latest 取值做问候，表单从不预填」；FastAPI 把 docstring 作为路由 description 发布，故用 `scripts/export_openapi.py` 重新生成 `docs/api/openapi.json`（diff 仅这一条字符串） | `minna-core/.../auth_consent/router.py`、`docs/api/openapi.json` |

## 三、对照证据清单（= covering test 实测，替代截图）

| 修复 | covering test | 命令/输出 |
|---|---|---|
| 1 守卫 | e2e/16-manual「manual routes are guard-protected」 | 5 条路径逐条断言 /login?redirect=…；**红→绿验证**：stash 掉 router 修复重跑 = TimeoutError 红，恢复后绿（2 passed） |
| 2 死链 | e2e/12-404「toolbox 返回继续聊天 routes to /parent/chat」 | 点按后 URL 断言 /parent/chat$，passed |
| 3 404 | e2e/12-404 三用例（未登录 404、已登录 404+返回首页、死链钉子） | 3 passed；未登录 404 用例在 3b 修复前红（被弹去 /login），修复后绿 |
| 4 闸行 | e2e/11-mobile-overflow 全表 | 23 passed，5 条 manual 行 scrollWidth=390 ≤ 392 |
| 5 断言 | e2e/04-home 全 3 用例 | 3 passed |
| 6 m5 | e2e/chaos_and_i18n 全文件（含 m5 三语） | 20 passed（en-US home 375 无溢出） |
| 7 死 key | tests/unit/i18nKeys.test.ts（三语 parity + 1177 钉数） | npm test 166/166 |
| 8/9 cosmetic | 无独立用例——由 ci.sh hex 闸 + e2e/05-queue、09-emergency、12-call-summary-plan 回归兜住 | 全绿 |
| 10 poll | e2e/03-consent-accept 全 5 用例 | 5 passed |
| 11 docstring | tests/contract/test_rest_contract.py::test_openapi_snapshot | 重新生成快照后 CI 全绿 |

收尾三项（提交后工作树复跑）：`npm test` 166/166 · `npm run type-check` 干净 ·
`bash scripts/ci.sh` **ALL GREEN**；触发的 e2e 批（12-404/16-manual/11-overflow/
04-home/03/05/09/10-shell/12-call-summary/02/13/chaos_and_i18n）共 62 用例全绿。

## 如实说明

1. **环境备注**：本机 e2e 库角色是 `Apple` 而非 `postgres`，playwright global-setup
   的 psql 复位语句（-U postgres）失败——avatar 房间残留行曾使 05-queue 一例红
   （`status: queued` ≠ `ready`）；用 `psql -U Apple` 跑同一条复位 SQL 后绿，
   与本任务改动无关（环境台账）。
2. **spec 文件名**：沿用 brief 指定的 `e2e/12-404.spec.ts`（库内已有
   12-call-summary-plan，同号前缀先例：10-admin + 10-shell）。
3. **死 key 口径**：「B9 点名的 4 个审核台死 key」取 grep 全量复核后仍零引用的
   `admin.review.signInTitle/enterDesk` + `parent.contentReview.selfReviewKpi/
   colPending`；另有 admin.alerts/admin.billing 的同名 signInTitle/enterDesk
   对也零引用，但非台账条目，未扩scope（留待后续清扫）。
