# Spec 11：Wave 6 管理后台颜值重构（全宽桌面工作台）+ 家长端精修 + 腾讯云生产部署包

> 适用对象：`ssh haizhao` 上 `tmux` 会话 `minna-swarm`（`0: main` + `1: worker-be` + `2: worker-fe` + `3: ops`）。
> 目标分支：`feat/swarm-full-skeleton`（完成后更新 PR #26 并把新版高清截图写入飞书 `https://zhihui-ai.feishu.cn/wiki/K0N0ww1YzibvDNkulj5coayKnve`，**不自动 Merge `main`**，等用户审完新截图再合并）。

---

## 一、双轨并行任务拆分

### 轨 1：派给 `worker-fe`（管理后台全宽桌面工作台 + 家长首页 3 处硬伤精修）

#### 1.1 统一全宽桌面管理后台（`AdminLayout.vue`，彻底告别手机窄壳与裸表单）
- **布局重构**：1280px+ 全宽响应式布局，**严禁在 `/admin/*` 页面使用 375px 手机窄壳或两侧黑底网格留白**！
- **左侧固定侧边栏（220px，温润深绿 `#1b4332` 或浅奶油高级灰）**：
  - 品牌头：`Ask Dr Minna · 运营工作台`
  - 6 个主导航项（高亮当前路由）：
    1. `知识库管理`（`/admin/knowledge`）
    2. `视频内容管理`（`/admin/videos`，支持拖拽上传真实 MP4 调用 `POST /api/v1/admin/catalog/videos/upload` 并预览播放）
    3. `审核发布队列`（`/admin/review`）
    4. `用户管理`（`/admin/users`，调用 `GET/PATCH /api/v1/admin/users` + `reset-password` + `adjust-minutes`，支持搜索、分校、改角色、启停、重置密码、手动赠分钟）
    5. `安全值班告警`（`/admin/alerts`）
    6. `付费核实与学校汇总`（`/admin/billing` / `/admin/schools`）
- **登录页双模式升级**：
  - > **【已下线，2026-12-12 里程碑一对齐 WP2】**固定验证码与默认账号已删除：登录不再有验证码 Tab，注册改「手机号 + 密码 + 学校邀请码」，后台账号由 `minna-core/scripts/bootstrap_staff.py` 从环境变量创建。现行做法见 `docs/reports/milestone-1/features/` 的 WP2 记录。以下为 Wave 6 当时的历史做法，仅存档。
  - 家长登录页 `/login` 支持「手机号 + 验证码（开发期 Mock `123456`）」与「手机号 + 密码（`POST /api/v1/auth/password/login`）」双 Tab 切换；
  - 管理后台登录页 `/admin/login` 支持「管理员账号 + 密码」登录（默认演示账号 `admin` / `MinnaAdmin2026!`）。
- **知识库管理页（`/admin/knowledge`）视觉大升级**：
  - 顶部 3 张 KPI 统计卡（已入库资产数 / 待审核版本 / 已发布白名单数）；
  - 左侧/上方：**现代化拖拽上传区**（虚线圆角拖放框 + 中文提示「拖拽 PDF / DOCX / MP3 / MP4 到此处，或点击选择文件」，彻底干掉原生英文 `Choose File` 和 `[ 上传并进入解析 ]` 这种方括号按钮，主按钮采用实心温和绿 `#2d6a4f` 白字圆角按钮）；
  - 下方：**已入库文档表格**（展示标题、类型徽章、授权来源、解析/发布状态彩色 Tag、操作按钮，展示真实入库的 18 本育儿书）；
  - 右侧/独立卡片：**OpenViking 实时检索测试框**（管理员输入任意育儿问题，调用 `POST /api/v1/admin/knowledge/test-search`，实时展示命中片段、来源文档名、白名单状态与检索耗时 ms）。
- **安全告警 / 付费核实 / 学校汇总页**：全部纳入 `AdminLayout.vue` 全宽展示，配顶部 KPI 卡片 + 宽卡片/表格视图，视觉统一、无黑边。

#### 1.2 家长端首页 1:1 对标 `Sample Webpage.png` 左一列商业级精修
- **Hero 区**：使用已入库的 `/images/dr-minna-chau.jpeg` 真人肖像替换绿色渐变圆圈，保留温和绿 `#2d6a4f` 主按钮 + 4 枚精致线性信任微标（专业可靠 / 实用策略 / 温暖陪伴 / 中英双语），**删掉「试听两分钟提醒」开发测试按钮**；
- **育儿视频库八分类**：改为 **2 列宽卡片（移动端）/ 4 列（桌面端）**，每卡配精致线性 SVG 图标 + 标题 + 时长，点击后进入真实 `<video controls>` 播放页（实测上传 `/Users/haizhao/project/minna/000-Assets/sample-videos/sample_video_1.mp4` 和 `sample_video_2.mp4` 到后台并能在家长端点击真实播放与拖动进度条！）；
- **「给疲惫的你」音频卡**：直接引入已生成的实景配图 `/images/calm-headphones.jpg` + 绿色大播放键 + 音频时长；
- **「实用工具箱」3 张卡片**：直接引入已生成的 3 张实景缩略图 `/images/tool-visual-schedule.jpg`、`/images/tool-behavior-chart.jpg`、`/images/tool-praise-cards.jpg`，拼出与 `Sample Webpage.png` 左列同水准的高级质感！

#### 1.3 新版高清截图与 Playwright 回归
- 新增/更新截图并落盘至 `docs/reports/screenshots/`：
  - `w6_home_mobile_polished.png`（375x812：真周博士照片 + 无测试按钮 + 2 列舒展八分类）
  - `w6_admin_knowledge_workbench.png`（1280x800：全宽侧边栏 + 拖拽上传区 + 18 本书列表 + OpenViking 检索测试框）
  - `w6_admin_alerts_workbench.png`（1280x800：全宽安全值班工作台，彻底消灭黑边）
  - `w6_admin_review_billing_workbench.png`（1280x800：审核队列/付费核实桌面工作台）
- 确保 `npm run build` + `npx playwright test` 100% 全绿！

---

### 轨 2：派给 `worker-be`（后台检索测试接口 + 腾讯云生产部署一键包 + 真机验收指南）

1. **新增后台知识检索测试接口**：
   - `POST /api/v1/admin/knowledge/test-search`（角色：`uploader` / `reviewer` / `ops`），输入 `{query, limit}`，查询本地自建 OpenViking (`127.0.0.1:1933`) 或白名单检索层，返回 `{hits: [{title, uri, snippet, score, in_whitelist}], latency_ms, backend}`，补齐单测。
2. **生产一键部署与回滚脚本**：
   - 编写 `deploy/deploy_tencent_full.sh`（支持 `--dry-run`）：封装 `git bundle` 增量同步、服务器 `go build -p 2`、Alembic 迁移、拉起 `minna-api` + `minna-worker` + `openviking` + Caddy 重载 + 自动跑 `health_watchdog.sh` 探活；
   - 运行 `bash -n deploy/deploy_tencent_full.sh` 与 `--dry-run` 实测通过。
3. **真机与上线验收手册**：
   - 编写 `docs/21_真机与腾讯云上线验收指南.md`（覆盖：iOS Safari / Android Chrome / 微信内置浏览器长通话验收清单、百度账单对账步骤、自建 OpenViking vs 云端切换开关说明）。

---

## 二、验收、飞书图文汇报与 GitHub 同步

1. 合并 `worker-be` 与 `worker-fe` 改动到 `feat/swarm-full-skeleton`，跑通 `./scripts/swarm_ctl.sh verify all` + `npm run build` + `npx playwright test`（0 FAIL）；
2. 用 `lark-cli docs +update --as user --doc https://zhihui-ai.feishu.cn/wiki/K0N0ww1YzibvDNkulj5coayKnve --command append --doc-format markdown --content @./_phase_report.md` 将 **Wave 6 新版 4 张高清截图 + 改造对比说明 + 部署包清单**实时写入飞书文档（写完删除 `./_phase_report.md`）；
3. `git add -A && git commit -m "feat(wave6): full-width admin workbench UI, real Dr Minna avatar & Tencent Cloud deploy kit" && git -c http.version=HTTP/1.1 push origin feat/swarm-full-skeleton`，更新 **PR #26**（不自动 Merge `main`），等待用户看图确认！
