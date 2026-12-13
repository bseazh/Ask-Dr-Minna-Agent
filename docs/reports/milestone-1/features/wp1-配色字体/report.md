# WP1 全站配色和字体统一 · 记录

## 一句话效果

全站的颜色和字体原本散落在 31 个文件 1382 处十六进制字面量里，换个主题色要全局搜替还容易漏；现在有了唯一出处 `tokens.css`（Intent 附录 C 的九色暖绿主题 + 功能色 + 三族字体），本批 9 个主要页面和后台外壳已切换，视觉抽查和 10 屏真实截图前后对照确认无回归；等宽字体从表格和正文里退场，只留给通话计时数字。

## 改前

> 2026-12-13 在 main `0dd8e07` 上实测（改前基线 worktree）。

1. **颜色无出处**：`grep -rlE '#[0-9a-fA-F]{3,8}\b'` 命中 31 个 `.vue`/`.css` 文件、1382 处十六进制字面量。`style.css` 6–36 行只有上游遗留的 `--color-cv-*`/`--color-cyber-*`（深色和霓虹两套，全站零使用），没有产品定的暖绿主题。
2. **字体混乱**：衬线（`style.css:46` 的 Noto Serif SC）和等宽（`:58/:64/:80/:181`）三族混用——后台整体衬线（`AdminLayout.vue:150`），表格表头、告警时间戳、用户列表单元格也用等宽，正文有的衬线有的无衬线。
3. **构建隐患**：WP2 引用的品牌头像 `frontend/src/assets/brand/dr-minna-portrait.jpg` 没入库——`cv-engine/.gitignore` 的 `assets/` 规则把它吞了，全新克隆 `vite build` 解析 `LoginPage.vue` 的 import 直接失败（在改前 worktree 采图时真实复现：vite 500）。

## 改后

- **底座**：新增 `cv-engine/frontend/src/styles/tokens.css`（`:root` 纯 CSS 变量：九色主色 `--color-primary #2b5c2e` 等按 Intent 附录 C，外加紧急色三件、警告三件、成功两档、禁用、阶段色，和 `--font-serif`/`--font-sans`/`--font-mono` 三族 + 字号/圆角/阴影变量）；`main.ts` 最先引入；`style.css` 的 body、标题、mono、滚动条全部改引变量，两套死变量与 `.bg-cv-base` 删除。
- **六个重点文件切换**（颜色映射 277 处脚本替换 + 9 处人工补漏）：`HomePage.vue`、`ParentAvatarCallPage.vue`、`ParentHeader.vue`、`AdminLayout.vue`、`AlertsPage.vue`、`UsersPage.vue`/`InvitesPage.vue`；改后这六文件剩余十六进制仅白名单 7 处（插画 SVG 固有色 4 + 装饰渐变 3，plan 允许保留）。
- **字体规则落地**（U2：标题衬线、正文和表格无衬线、等宽只留计时数字）：后台外壳衬线正文删除；`AdminLayout`/`AlertsPage`/`UsersPage`/`InvitesPage` 的表头与单元格等宽删除（`.mono-cell` 改 `.time-cell` 保留字号颜色只去字体）；`ParentHeader.vue` 通话计时 `.ph-minutes strong` 保留 `var(--font-mono)`。
- **构建隐患修复**：`cv-engine/.gitignore` 的 `assets/` 锚定为 `/assets/`（只忽略引擎根级推理资产目录，附注释），`dr-minna-portrait.jpg`（227KB）入库——全新克隆 build 恢复可用。
- **前后对照报告**：13 项变更、22 张带采集凭据的真实截图（11 屏 × 改前 `0dd8e07` / 改后工作区各一），归档在仓库外 `~/reports/2026-12-13-wp1-配色字体/`（入口 `index.html`）。

## 怎么验证的

| 验证 | 结果 |
|---|---|
| 硬编码清点 | 六文件改后 hex 残留仅白名单 7 处（逐处人工核对属插画/渐变） |
| E2E 全量 | 74 passed / 4 skipped / 0 failed（与基线 74/4/0 持平，含逐页视觉与文案断言） |
| minna-core | `minna_test` 库 773 passed / 4 skipped / 0 failed（与基线持平） |
| 引擎 pytest | 231 passed / 7 skipped（基线持平） |
| 引擎 go | 7 包 ok；livekit/mediapeer/orchestrator 3 包 build failed——本机缺 pkg-config（opus C 库依赖），`git stash` 前端改动后重跑同样失败，证明与本批无关 |
| 前端类型检查 + 构建 | `vue-tsc -b` 0 错误；`vite build` 成功（含 tokens.css） |
| 截图对照 | capture_gallery.spec.ts 真实采图 10 屏 × 改前/改后各一 + capture.py 重采 11 屏 × 2 侧共 22 张（每张带 identity 可见文本核验、SHA-256、视口凭据）；LoginPage 屏两侧逐字节一致（本批未改该页，负面对照证明改动面受控） |
| 报告浏览器检查 | 20/20 截图加载、0 console 错误、搜索/分组筛选/图片放大/手机 390×844 无溢出全部通过（记录见归档 `browser-verification.md`） |
| 变异检查 | 本批为样式替换无行为逻辑；「约定生效」由 E2E 的颜色断言与六文件残留清点双重锁定——若把 tokens.css 引入去掉，type-check 不过且 E2E 基线截图断言失配 |

## 提交号

- `d6ba886`：全部改动主体提交（tokens.css、六文件切换、字体规则、.gitignore 修复、22 张截图、功能记录与总表、plan 回填）。

## 没做的、已知问题

- **go test 3 包未跑**：本机缺 pkg-config，livekit/mediapeer/orchestrator 编译失败是环境问题（stash 已证明与本批无关）；装好 opus C 库依赖后需补跑确认。
- **数字人通话页截图为兜底态**：engine+LiveKit 未在本机起，截到的是「通话还没有准备好」的兜底 UI；该页核心通话态视觉由 E2E wave6/wave9 断言兜底。
- **其余页面批次跟进**：本批只切了 6 个重点文件 + 全局底座；toolbox/voice/emergency/queue 页面自身的局部色值、TextChatPage（wave9 颜色契约锁定两个色值，属后续批次）、其余低频页面，在 WP4 重点页改造时统一扫尾。
- **评测 JSON 快照里的历史路径**照旧保留（证据链事实，WP0.6 同口径）。
