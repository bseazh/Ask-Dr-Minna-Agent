# WP3 内容审核、文章、后台字体 · 记录

## 一句话效果

后台上传的任何内容（视频/音频/工具包/知识库镜像/文章）之前传完就直接对家长可见，现在一律先进待审核队列、由审核人或超管批准后才可见，上传人审自己的会被 403 拦下（超管自审留「自审」标记可筛）；文章从「无此能力」到后台能建能编、家长端有列表和阅读页；后台九个工作台页的字体和面板留白差异清零。三处页面文案三语同步改「送审」。

## 改前

> 2026-12-13 在 main `3b1fda4` 上核对。

1. **无审核门**：`media_catalog_items` 表没有审核字段；`service.list_published_items` 只按 `is_published` 过滤——上传接口（`/admin/catalog/videos|audio|toolbox/upload`）返回后家长端立即可见；知识库「一份文件两处用」镜像（`knowledge/router.py` `_also_publish_to_catalog`）同样直接发布。
2. **无文章能力**：`media_catalog_items` 没有 `content_type`，后台无文章编辑界面，家长端无阅读页（Q-3 已确认按图文页做）。
3. **后台视觉差异**：`BillingPage`/`SchoolsPage` 根容器 `gap: 16px` 与其余后台页 `18px` 不一致；`AdminLayout` 依赖 body 继承字体（无显式锚定）。

## 改后

- **审核门（C1/G-20/Q-16）**：Alembic 迁移 `20261213_0006_content_review.py` 纯新增 8 列（`review_status/uploader_id/reviewer_id/reviewed_at/review_comment/self_review/content_type` 等），老数据回填「已发布」、字段无「已发布」默认值——新代码必须显式写「待审核」。`list_published_items` 改双条件取严（`is_published AND review_status=='approved'`），待审核/已退回永不可见（含 play-url 逃逸路径，`get_item_media` 同样校验）。所有上传端点与知识库镜像落库即 `pending_review`。
- **分离职责（C1 例外）**：`POST /admin/catalog/items/{id}/review` 仅 reviewer/ops 可调；上传人审自己 → 403 `SELF_APPROVAL_FORBIDDEN`；ops 超管例外可自审，`self_review=true` 落库；驳回（rejected）必留 comment 且对家长保持不可见。编辑文章任何字段 → 审核状态重置回 pending（改后家长端立即不可见直到复审）。
- **审核队列四类（C2）**：`GET /admin/catalog/review-queue` 按 `created_at` 升序返回待审的视频/音频/工具包/文章；`KnowledgeReviewPage` 新增内容审核面板（左队列右详情：文章直接渲染正文，媒体走签名预览播放），KPI 加待审卡。
- **文章（C3/C4，Q-3 图文页）**：`content_type='article'` 五个端点（后台 POST/PATCH/GET 全量、家长 GET 列表/详情，未过审详情 404）；正文 `body_zh` 空行分段。后台新页 `ArticleEditorPage`（KPI+列表+编辑器+行内快速批准），家长端新页 `ArticlePage`（列表+阅读二合一，404 温和兜底），`LibraryPage` 加文章入口横排卡（best-effort 不阻塞视频库）。
- **上传中心**：shelf 改拉全量审核状态（上传人能看到自己待审行与「待审核」徽标，不再上传后行消失），「已上线 N」KPI 只数 `is_published AND approved`；文章行给「编辑」链接代替预览。
- **后台字体（U7）**：审计 10 个后台页 `.panel` padding 全一致（20px 22px）、字体已统一继承 sans、mono 仅剩 ID/URI（符合约定）——最小修复：`BillingPage`/`SchoolsPage` gap 16→18px，`AdminLayout .workbench` 显式锚定 `var(--font-sans)`；`AdminLoginPage` 整页衬线是 AdminLayout 外的品牌页，按原设计保留。
- **三语文案**：上传按钮/完成提示/降级说明共 11+ 处「发布」改「送审」（zh-CN/en-US/zh-TW 三块同步）；`admin.status.selfReview`、`admin.contentReview`、`admin.articles`、`parent.articles`、`admin.workbench.navArticles` 新段三语齐全。
- **E2E 契约升级**：`wave6-media`（ops 上传→自审批准含 self_review 断言→家长播放）与 `wave8` 三个上传用例（uploader 上传→shelf 待审核徽标断言→家长不可见断言→ops 批准→家长可见）——批准步骤本身就是审核门的端到端验证；「知识库上传解析」用例不受影响。

## 怎么验证的

| 验证 | 结果 |
|---|---|
| minna-core 全量 | `minna_test` 库 781 passed / 4 skipped / 0 failed（基线 773 + 新增 `test_content_review.py` 8 用例） |
| 变异检查 M1 | 临时删 `service.list_published_items` 的 `review_status=='approved'` 条件 → `test_content_review.py` 3 用例变红（pending 不可见、驳回隐藏、自审标记）；还原后 diff 与备份逐字节一致 |
| 变异检查 M2 | 临时删 `router.review_catalog_item` 的 `SELF_APPROVAL_FORBIDDEN` 拦截 → `test_reviewer_matching_uploader_rejected_ops_self_review_flagged` 变红；还原核验一致 |
| E2E 全量 | 74 passed / 4 skipped / 0 failed（wave6 1 用例 + wave8 3 用例按新审核门契约改造后通过；跑完 `git restore` 被重截的截图） |
| cv-engine | `make test`：pytest 231 passed / 7 skipped；go 7 包 ok，8 项 build failed（mediapeer/orchestrator/livekit/api/direct 及 3 个 cmd）全部因本机缺 pkg-config（opus C 库依赖）——WP1 已用 stash 对照证明是环境问题，且本批未改 `cv-engine/server/` 任何 Go 文件 |
| 前端类型检查 | `vue-tsc --noEmit` 0 错误（含两处新增页面与 API 客户端扩展） |
| 前端构建 | `vite build` 成功 |
| 数据库迁移 | `alembic upgrade head` 于 minna_test/minna_e2e 实库执行成功；只加列不改列，向后兼容（老代码读新库不受影响） |

## 提交号

- `d7b2045`：全部改动主体提交（迁移 0006、审核门与文章后端、四个前端页面、三语文案、E2E 契约改造、功能记录与总表、plan 回填）。

## 没做的、已知问题

- **文章首批内容**：Q-3 确认「首批内容没有就先不上线文章入口」——`LibraryPage` 的文章横排卡在无文章时整段隐藏（`v-if`），不存在空壳入口。
- **知识库自带审核流未动**：知识库版本（OpenViking ingest）沿用既有 reviewer 发布流（`10-admin.spec.ts` 覆盖）；G-20 的「运营一键发布自动写自审记录」行为保留，本批只把「镜像到家长货架」的那条路接入 catalog 审核门。
- **驳回后的重新送审**：rejected 行目前只能靠编辑文章或重新上传回到待审核；媒体类（视频/音频/工具包）没有「重新提交」按钮，试点期如需再补。
- **review_queue 的 Web UI 分页**：队列一次全量返回（试点期量小）；超过百条待审时需要分页，未做。
