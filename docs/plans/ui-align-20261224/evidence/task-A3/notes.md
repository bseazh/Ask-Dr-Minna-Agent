# Task A3 证据说明：截图对比工具入库 + 390 溢出冒烟闸

本任务是「造工具、立闸门」，不改任何页面，所以**没有本任务自己的「改前/改后」页面对照**——
它交付的是两件以后每个页面任务都要用的基础设施：

1. `scripts/ui_capture.mjs`（仓库根 scripts/）：全站截图工具（Playwright，桌面 1440 + 手机 390 双版式，fullPage）；
2. `cv-engine/frontend/e2e/11-mobile-overflow.spec.ts`：390px 横向溢出冒烟闸（约束 5 的自动化）。

用法见上级目录 `README.md`。

## 一、改前的问题（为什么要做这个任务）

1. **截图工具是一次性脚本，不在仓库里**：审计阶段的截图脚本放在 `/tmp/minna_ui_audit/capture.mjs`，
   tmp 目录一清就没；路径写死本机、把「我们站点/参考站/管理后台」混在一个文件里，别人没法复跑。
   后面 B/C 系列每个页面任务都要抓「改后」图（约束 11 硬性要求），工具必须先入库。
2. **手机端横向溢出没人盯**：差异报告点名的 8 个页面（听音频/工具箱/通话准备/排队/通话小结/
   我的计划/紧急求助/账单）完全没有移动端适配，之前没有任何自动化检查能在「有人把 390 撑破」
   时拦一下——单测和现有 e2e 都不量页面宽度。
3. **改版没有全站现状底图**：`evidence/before-baseline/` 只存了基线时点的 82 张图；A2 已经改了
   页头/页脚/导航，之后 B 系列要逐页动刀，缺一套「A2 之后、B 动刀之前」的全站快照做对照起点。

## 二、改了什么

1. **截图工具入库**：从 /tmp 审计脚本精简成 `scripts/ui_capture.mjs`——只截我们站点（16 条家长
   路由 × 2 视口，输出 `<out>/<route>-<desktop|mobile>.png`）；`--ref` 时截客户参考站
   （等 `window.__SCREENS_LOADED__` 渲染标记）。家长登录态自动用 e2e 的 ops 凭据注册一个已同意
   的测试家长（也可 `--token` 直接给）；站点不可达直接报错退出，不产出半套假证据。
2. **390 溢出闸**：新 e2e 逐条路由在 390×844 加载，断言 `scrollWidth <= 392`（390 + 2px 取整容差），
   同时校验没被守卫弹回登录页（防止登录态失效时整表假绿）；跑完打印 per-route 结果总表，
   以后哪页回潮溢出，把该行 `gate` 改 false（写明原因）挂 fixme 占位，由负责该页的任务修绿摘牌。
3. **计划 README**：`docs/plans/ui-align-20261224/README.md` 一页说清两个工具怎么跑、前置是什么。

**一个如实汇报的意外发现**：计划预期「8 个页面今天就会在 390 溢出」，实测 **16 条路由全部通过**
（每页实测 scrollWidth=390）。原因：那 8 个页面的毛病是**桌面端一条 375px 窄柱**（视觉问题），
375 < 390 的手机视口，所以手机上反而装得下、不产生横向滚动。手机溢出闸因此当前 0 个 fixme、
16 条全是真断言——闸门照常站岗，B 系列逐页改版时它继续兜底；「窄柱」问题仍由各页面任务按
差异报告修，靠截图对比验收。

## 三、对照图清单

本次运行用入库版工具抓的 **32 张全站现状图**（2026-12-24，A2 之后），存本目录：
16 条路由 × `*-desktop.png`（桌面 1440）/ `*-mobile.png`（手机 390），路由为
login、consent、parent（首页）、chat、library、articles、audio、toolbox、voice、call-prep、
queue、call-summary、plan、emergency、billing、account-data。

这 32 张就是当前全站的「改前」起点：B/C 系列任务做页面改版时，改前图从本目录（或
`evidence/before-baseline/`）取，改后图用 `scripts/ui_capture.mjs` 同参数抓，一一配对。

自动化验证：`npx playwright test e2e/11-mobile-overflow.spec.ts --reporter=line` → 16 passed。
