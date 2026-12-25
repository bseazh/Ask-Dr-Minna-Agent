# Round 3 Evidence — admin 表格/列表布局（feat/ui-align-20261224）

日期：2026-12-25 · 截图：本地 e2e 栈（vite 5399 → minna-core 18118，minna_e2e 库真实种子数据），ops 账号走 /admin/login 表单登录，1440×900 视口。

## 改前问题（根因）

`.wb-table` 全部规则（宽度 100%、cell padding、表头样式、行 hover）原来写在 `AdminLayout.vue` 的 **scoped** style 块里。工作台页面经 `<router-view />`（slot 内容）渲染，scoped 选择器带的是 AdminLayout 的 scope id，永远匹配不到 slot 里页面渲染的 `<td>`/`<th>` —— **这组规则自 Wave 6 起就是死代码**。于是所有用 `wb-table` 的后台表格（视频目录 / 用户管理 / 数据申请 / 邀请码 / 知识书架 / 上传中心总表）一直按浏览器默认表格渲染：无单元格内边距、无表格宽度、列与列文字相撞。

第二个共享缺陷：`FileTypeIcon` 在 36px 行内图标上仍渲染右下角外扩 -5px 的扩展名角标（FILE/MP4…），小尺寸下读作「图标上叠了两层徽章」。

## 修复

1. `AdminLayout.vue`：`.wb-table` 基础规则移出 scoped 块，放入新的 **非 scoped** style 块（带原因注释），token 对齐既有 C5/admin 表格（alerts/proofs 用过的 `--color-admin-row-line` / `--color-admin-thead-bg` / `--color-admin-row-hover` / `--color-admin-text-secondary`），cell padding 11px 14px（与 alerts-table 一致）；另加两条共享基线：`td .tag/.badge` 禁止折行、`td .tag + .tag` 左距 6px（同格双徽章间距）。
2. 各页面 scoped 样式补列级保护：min-width/max-width + nowrap + ellipsis + `title` 属性；标题列宽（min 260 / max 460）两行 clamp。
3. 行内 36px 图标（`.shelf-icon`）以 `:deep(.fti-badge) { display:none }` 隐藏角标 —— 单一干净图标；上传大图标（56px dropzone、tab 卡）保留角标。

## 逐页清单

| 页面 | 发现 | 处置 |
| --- | --- | --- |
| VideosPage | 分类文字顶进时长（「ADHD 注意力问题3:20」）；长标题顶进分类；FILE 角标叠图标；无行距 | 列类 + clamp/ellipsis + title 属性；隐藏 shelf 角标；全局 wb-table 生效 |
| UsersPage（任务书 ReviewQueue 之外的命名页） | 学校 sz_pilot 顶着角色下拉；无行距；整表左挤 | 列类 + nowrap/ellipsis + title 属性；全局生效 |
| KnowledgeReviewPage（/admin/review 队列列表部分） | content-title 已有 ellipsis 但缺 min-width:0、无 title 属性；pending-title 长串可溢出 | 补 min-width:0 + `:title`；pending-title 加 overflow-wrap |
| UploadCenterPage（生产截图「描述顶进已就绪/未发布徽章」的实际表面） | 内容列标题无保护；状态列双徽章无间距；FILE 角标 | 列类 + ellipsis + title 属性；全局双徽章间距；隐藏 shelf 角标 |
| KnowledgeUploadPage | 同 UploadCenter（书架表 + 角标）；row-sub 无保护 | 同上 + row-sub ellipsis |
| DataRequestsPage | 家长 ID/类型列无保护 | 列类 + nowrap/ellipsis + title 属性 |
| InvitesPage | 学校/名额/兑换列无保护 | 列类 + nowrap；学校 ellipsis + title |
| AlertsPage | 自带 alerts-table（11px padding、min-width、pill nowrap） | 无同类缺陷，未改 |
| BillingPage | 自带 proofs-table（11px padding、min-width 900） | 无同类缺陷，未改 |
| SchoolsPage | 自带 summary-table（10px padding、over-badge margin-left 8px） | 无同类缺陷，未改 |
| EvalDataPage | 自带 eval-table（9px padding、num 右对齐） | 无同类缺陷，未改 |
| ArticleEditorPage（无 ArticlesPage 文件；列表即文章清单） | article-list 已有 ellipsis + min-width + gap 8 | 无同类缺陷，未改 |

## 列宽策略（逐列型）

- **标题列**：`min-width: 260px; max-width: 460px`，内部 `.row-title` 两行 `-webkit-line-clamp: 2`（或 nowrap ellipsis），`:title` 给全文；id/版本副行 nowrap ellipsis。
- **分类/学校/类型列**：固定 110–150px，nowrap + ellipsis + title。
- **时长/名额/日期列**：固定 76–110px 或纯 nowrap（内容短、单调）。
- **徽章/状态列**：固定或 min-width，badge/tag 全局 nowrap，同格多徽章 `+ 6px` 间距。
- **操作列**：nowrap（chip 按钮族），UsersPage 沿用原 flex-wrap。

## 验证

- `npm test` 168/168；`npm run type-check` 干净；`bash scripts/ci.sh` ALL GREEN（hex ratchet 25，基线 673，零新增）。
- `npx playwright test e2e/10-admin.spec.ts e2e/wave8-upload-center.spec.ts e2e/wave11-fe-polish.spec.ts`（MINNA_E2E_DATABASE_URL=minna_e2e）：**10 绿 + 1 环境性失败** —— wave11 封面用例在 psql 播种即失败（`FATAL: role "postgres" does not exist`，本机 brew PG 角色是 `Apple`），发生在任何浏览器渲染之前；与 round2 报告、task-B13 notes 记录的是同一环境现象，非本次改动回归。
- 目视核对：`before-*.png` vs `after-*.png` —— 分类/时长、学校/角色、描述/徽章、双徽章、行距全部消除；`after-upload-center.png`/`after-knowledge.png` 为审计页留证。

## 文件

- before/after：`before-{videos,review,users}.png`（users 为全页截图的顶部 3200px 条带 + `-vp` 首屏整幅；889 行全页原图 38148px 高、13MB，入库前等比缩窄裁顶以免仓库膨胀）、`after-*` 同构；`after-upload-center.png`、`after-knowledge.png` 审计页留证。
- 捕获脚本（不入库）：/tmp/round3-shots/shoot.mjs（登录 + 三页 fullPage/视口截图）。
