# Round 2 收尾：admin 硬编码色全迁 token + 三处小项（2026-12-25）

## 改前的问题

1. **admin 是全站最后一个色值大源**：`src/pages/admin/`（14 页）+ `src/components/admin/`（2 文件）共 **652 处**十六进制色值字面量（任务书预估 ~626，实测逐文件 grep 为 652：pages 630 + components 22），全在 `<style>` 块与两条采样注释里；ratchet 快闸因此停在 673。
2. **三处小项**：①`ToolboxPage.vue` 装饰性大图 alt 带冗余文案（卡片与热区已承载语义）；②`wave11-fe-polish.spec.ts` B7 用例注释写 Desktop (1440, d21) 但实际跑 Playwright 默认 1280；③B6 证据里「快闸 1166 → 1090」归属写错（B6 落地时实为 1134，1090 是 B8 后）。

## 改了什么

**Commit 1（admin hex→tokens）**：652 处字面量 → 0。规则：与既有 token 精确同值的直接复用（`--color-success` / `--color-success-on-dark`）；其余按 C5 已采的 d19-admin 调色板与 wave11 后台自绘调色板**原值收编**为 69 个新 `--color-admin-*` token，集中在 `tokens.css` 的「admin 续」块（紧随 C5 块，带采样来源注释），未发明任何新色相。KnowledgeReviewPage 两条采样注释内的 7 处 hex 引用改写为 token 名（值本身只在注释中出现，无实际样式使用）。纯色值替换，零逻辑/类名/布局改动。

逐文件迁移计数（grep `#[0-9a-fA-F]{3,8}` 出现次数）：

| 文件 | 改前 | 改后 |
| --- | --- | --- |
| pages/admin/UploadCenterPage.vue | 113 | 0 |
| pages/admin/KnowledgeReviewPage.vue | 68（61 值 + 7 注释引用） | 0 |
| pages/admin/KnowledgeUploadPage.vue | 62 | 0 |
| pages/admin/AlertsPage.vue | 52 | 0 |
| pages/admin/DataRequestsPage.vue | 49 | 0 |
| pages/admin/VideosPage.vue | 47 | 0 |
| pages/admin/BillingPage.vue | 42 | 0 |
| pages/admin/ArticleEditorPage.vue | 41 | 0 |
| pages/admin/SchoolsPage.vue | 39 | 0 |
| pages/admin/UsersPage.vue | 36 | 0 |
| pages/admin/PilotConfigPage.vue | 32 | 0 |
| pages/admin/InvitesPage.vue | 26 | 0 |
| pages/admin/AdminLoginPage.vue | 23 | 0 |
| pages/admin/EvalDataPage.vue | 0 | 0（round 1 已清） |
| components/admin/FileTypeIcon.vue | 22 | 0 |
| components/admin/AdminLayout.vue | 0 | 0（round 1 已清） |
| **合计** | **652** | **0** |

**Commit 2（三处小项）**：①`ToolboxPage.vue:128` `alt="打开的工具箱…"` → `alt=""`（纯装饰，语义在徽章/标题/热区/卡链）；②B7 用例 `goto` 前显式 `page.setViewportSize({ width: 1440, height: 900 })`，断言名副其实且 1440 下全绿；③`task-B6/notes.md` 文末追加一行勘误（历史段落不动）。

## 覆盖验证清单

- [x] `npm test`：168/168 绿（两个 commit 后各跑一次）。
- [x] `npm run type-check`：vue-tsc 干净（两次）。
- [x] `bash scripts/ci.sh`：ALL GREEN（两次）；hex-literal ratchet **673 → 25**（admin 区 648 行 hex 清零后的余量，全部在 admin 之外）。
- [x] `npx playwright test e2e/10-admin.spec.ts e2e/wave11-fe-polish.spec.ts e2e/wave6-media.spec.ts`：10-admin 2/2 绿；wave11 5 绿（含 B7 在显式 1440×900 下绿）+ 1 skipped/failed 说明见下；wave6 1 skipped（样例视频路径 `/Users/haizhao/...` 不在本机，`test.skip` 声明，与改动无关）。
- [x] 无目视变化，故无 before/after 截图——family-match 由「值原样收编 + 精确同值复用」保证：每个 hex → 同值 token 或既有同值 token，渲染输出逐位不变（`--color-success` #2d6a4f、`--color-success-on-dark` #74c69d 与页面字面量完全同值）。
- [x] e2e 后 `git checkout -- docs/reports/screenshots/` 还原运行产物，工作树干净。
- [x] 已知环境项（与本次改动无关，非回归）：`wave11-fe-polish.spec.ts:76`（视频库封面）在 psql 播种阶段失败——本机 e2e 库角色是 `Apple` 而非 `postgres`，失败发生在任何浏览器渲染之前（task-B13 notes 已记录同一现象）。

## 例外清单

- **JS 色值例外：无。** 逐文件 awk 扫描确认 admin 区所有 hex 都在 `<style>`/注释里，`<script>` 内零 hex，无需保留任何字面量。
- **勘误文件范围**：`task-B6B8-report.md` 在仓库中不存在（全库 grep `1166` 仅 task-B6/notes.md 一处该句），故勘误只落在 notes.md。
