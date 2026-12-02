# Spec 13：Wave 8 全栈真流打通 + 统一后台上传中心 + OpenViking 真入库闭环 + 4C4G 腾讯云蜂群落地

> **适用对象**：无头服务器 `haizhao`（`minna-swarm` 4 窗口重装研发蜂群） + 腾讯云生产机 `134.175.154.244`（4C4G，`minna-swarm` 2 窗口轻量驻场蜂群）。
> **基线分支**：先将 `haizhao` 本地 `main` 上的 `7fc692e` 合入，统一在 `feat/swarm-full-skeleton` 施工 → 全绿后更新/合并入 `main` → 部署至腾讯云 `https://call-minna.hehaizhao.site`。
> **强制汇报飞书文档（完工必写）**：`https://zhihui-ai.feishu.cn/wiki/L9vDwRFkOikj31kVe1IcgpK5nwf?from=from_parent_docx`

---

## 零、已核实的线上真值基线（全体 Agent 必读，严禁盲猜）

1. **外部 API 实测连通性（已于本轮开工前逐一实测通过）**：
   - **百炼 LLM（`qwen-flash`）& 百炼 ASR（DashScope）**：`200 OK`，凭据位于 `bailian.env`（注意客户端必须 `trust_env=False` / `NO_PROXY=localhost,127.0.0.1`）。
   - **MiniMax TTS（克隆音色 `minna_cn_clone02`，语速锁定 `1.0`）**：`200 OK`（`api.minimaxi.com/v1/t2a_v2` `status_code=0`，真实返回 MP3 音频流），凭据位于 `minimax.env`。
   - **百度曦灵 2D 数字人**：腾讯云 `:18080` 角色 `37660183-f4f2-4d39-b95e-fcabbe911284`（`avatar_backend=baidu_xiling`）实测创建房间与释放房间 `200 OK`，凭据位于远端 `Ask-Dr-Minna-Agent-private/baidu.env`。
   - **OpenViking 知识引擎**：
     - 火山方舟云端（`openviking-cloud.env`）当前返回 `402 ProductUnordered`（套餐额度已耗尽）；
     - **自建 OpenViking 0.5.5（`127.0.0.1:1933`）** 在 `haizhao` 与腾讯云 `134.175.154.244` 均 `200 OK` 在线，原生自带上传与入库接口 `POST /api/v1/resources/temp_upload`、`POST /api/v1/resources`、`GET /api/v1/tasks/{task_id}` 及检索接口 `POST /api/v1/search/search`！
2. **本次必须根治的 4 个真实缺口**：
   - **缺口 1（OpenViking 假入库 & 书库未同步上云）**：`minna-core/minna/worker/ov_ingest.py` 读取的是 `OPENVIKING_SELFHOST_BASE`，而 `brain/app.py` 读取的是 `OPENVIKING_SELFHOST_API_BASE`（变量名不一致），且腾讯云 `/etc/minna/env` 未设 `KB_FALLBACK_MODE=selfhosted`，导致后台新上传文档全部静默降级为 `local://kb/...`；同时腾讯云 `:1933` 当前存的是旧开发文档（`01/02/03`），尚未同步 `haizhao:1933` 上的 **18 本真实育儿书（`viking://resources/parenting-books`）**。
   - **缺口 2（后台缺统一上传页 & 音频/工具箱无上传能力）**：后台只有分散的 `/admin/knowledge` 和 `/admin/videos`（且视频进度条是 `setInterval` 假进度），缺少一个专门的 **「后台上传中心」页面（`/admin/upload`）**，且「给疲惫的你」放松音频与「实用工具箱（演示视频 + PDF）」无法从后台上传。
   - **缺口 3（部署脚本缺口 & 4C4G 内存浪费）**：`deploy/call-minna.caddy` 仓库文件尚未同步线上 `/business-api/*` 与 `/api/v1/sessions` 分流规则；`deploy_tencent_full.sh` 漏装 `cv-engine` 的 `grpcio` 等依赖且未自动同步前端 `dist/`；腾讯云 `minna-tencent@frontend` 仍在跑开发态 `vite`（白占 **232MB** 内存，而线上实际由 Caddy 托管 `/srv/minna-test`）。
   - **缺口 4（腾讯云 4C4G 尚未部署蜂群与 Skill）**：腾讯云 `134.175.154.244`（4C4G，未扩容）需要部署适配 4G 内存边界的常驻轻量蜂群（`tmux minna-swarm` + `cc-d` + 专属 Skill），与 `haizhao` 形成联动且绝不 OOM。

---

## 一、三轨并行施工任务单

### 轨 1：派给 `1: worker-be`（OpenViking 真入库闭环 + 全品类上传 API + 部署包加固）

- **独占修改目录**：`minna-core/`、`deploy/`（严禁修改 `cv-engine/frontend/`）。

#### T1.1 打通后台上传 → 自建 OpenViking (`:1933`) 真入库闭环（严禁假 `local://`）
- **涉及文件**：
  - `minna-core/minna/worker/ov_ingest.py`
  - `minna-core/minna/domains/knowledge/router.py`
  - `minna-core/minna/domains/knowledge/service.py`
  - `minna-core/tests/domains/test_selfhost_ov.py` / `test_knowledge.py`
- **具体要求**：
  1. **统一环境变量并设自建优先**：
     - `ov_ingest.py` 同时兼容读取 `OPENVIKING_SELFHOST_API_BASE` 与 `OPENVIKING_SELFHOST_BASE`（当 `KB_FALLBACK_MODE=selfhosted` 且两者未显式指定时，默认指向 `http://127.0.0.1:1933`）。
     - 当 `KB_FALLBACK_MODE=selfhosted` 时，**优先直连自建 OpenViking (`127.0.0.1:1933`)**（不先撞已知 402 的云端浪费超时；若配置了无 `api_key` 的本机 `:1933`，请求头不发空 Bearer），调用 `POST /api/v1/resources/temp_upload` → `POST /api/v1/resources` → 轮询 `GET /api/v1/tasks/{task_id}`（适当放宽轮询至最多 15s），写入真实返回的 `viking://...` URI（`ov_degraded=False, ov_mode="selfhosted"`）。
  2. **真实提取文档预览文本**：
     - 在 `_build_preview()` 中对 `.docx`（可直接用 Python 标准库 `zipfile` + `xml.etree.ElementTree` 提取 `word/document.xml` 文本，零重依赖）和 `.pdf`（优先用 `pypdf` / `pdfplumber`，若未装则回退提取可读文本或清晰说明已交由 OpenViking 解析）生成真实可读摘要写入 `extracted_preview`，替换掉死板的 `(provider-side parse pending)`。
  3. **上传后自动执行一次入库 Worker（免手工点 tick）**：
     - 在 `POST /api/v1/admin/knowledge/assets/upload` 入队后，立即在请求内或后台任务同步尝试执行一次 `ov_ingest.ingest_version(version_id)`（超时保护），使前端上传完成即可直接拿到 `parse_status="ready"` 与真实的 `viking://...` URI！
     - **严守红线 4**：保留 `uploader_id != reviewer_id` 审发分离校验（普通 `uploader` 自审仍返回 `403 SELF_REVIEW_FORBIDDEN`）；审核员批准发布后，`whitelist` 与 `test-search` / `brain` 立即能搜到该新文档。

#### T1.2 补齐全品类目录流式上传与管理 API（视频 / 放松音频 / 实用工具箱）
- **涉及文件**：
  - `minna-core/minna/domains/catalog/router.py`
  - `minna-core/minna/domains/catalog/service.py`
  - `minna-core/tests/domains/test_admin_users_and_video_upload.py`（或新增 `test_catalog_upload_all.py`）
- **具体要求**：
  1. 保留并完善 `POST /api/v1/admin/catalog/videos/upload`（支持 `.mp4/.mov/.webm/.m4v`，上限 200MB）。
  2. **新增放松音频上传**：`POST /api/v1/admin/catalog/audio/upload`（角色：`uploader` / `ops`）
     - 表单字段：`file`（`.mp3/.wav/.m4a/.aac/.ogg`，上限 100MB，1MB 分块流式落盘）、`title_zh`、`title_en`（可选，默认同 `title_zh`）、`duration_sec`（默认 180）；
     - 写入 `media_catalog_items`（`section="audio_calm"`, `category_code="calm"`, `is_published=True`），返回 `{uploaded: true, bytes, item, play_url}`。
  3. **新增实用工具箱上传**：`POST /api/v1/admin/catalog/toolbox/upload`（角色：`uploader` / `ops`）
     - 表单字段：`printable_file`（必选，`.pdf/.png/.jpg`，上限 50MB）、`demo_file`（可选，`.mp4/.mov/.webm`，上限 200MB）、`title_zh`、`title_en`（可选）、`duration_sec`（默认 150）；
     - 写入 `media_catalog_items`（`section="toolbox"`, `category_code="toolbox"`, `cos_key` 存演示视频或占位、`printable_cos_key` 存 PDF，`is_published=True`），返回 `{uploaded: true, item, demo_play_url, printable_url}`。
  4. **新增后台目录全量列表与下架接口**：
     - `GET /api/v1/admin/catalog/items?section=all|video_library|audio_calm|toolbox`（返回后台已发布条目列表及签名预览 URL）；
     - `DELETE /api/v1/admin/catalog/items/{item_id}`（角色：`ops` / `reviewer`，将 `is_published` 置 `False`，家长端首页立即可见下架效果）。

#### T1.3 固化 Caddy 双路由、补齐 Engine 依赖清单与 4C4G 生产省内存改造
- **涉及文件**：
  - `deploy/call-minna.caddy`
  - `deploy/requirements-engine.txt`（新增）
  - `deploy/deploy_tencent_full.sh`
  - `deploy/health_watchdog.sh`
- **具体要求**：
  1. **`deploy/call-minna.caddy` 与线上真实配置对齐**：
     - `/api/v1/sessions`、`/api/v1/sessions/*`、`/api/v1/characters`、`/api/v1/characters/*`、`/api/v1/health`、`/ws/chat/*`、`/rt/*` 转发至 `127.0.0.1:18080`（`cv-engine`）；
     - `handle_path /business-api/*` 转发至 `127.0.0.1:18110`（`minna-core`，允许 250MB 请求体上传）；
     - `handle_path /openviking-api/*` 转发至 `127.0.0.1:1933`；
     - 其余静态路径走 `/srv/minna-test` `try_files {path} /index.html`。
  2. **新增 `deploy/requirements-engine.txt`**：明确列出 `cv-engine` Python 推理与 Brain 所需包（`grpcio`、`protobuf`、`numpy`、`pyyaml`、`openai`、`httpx`），并在 `deploy_tencent_full.sh` 的 `do_deps` 阶段一并安装。
  3. **`deploy_tencent_full.sh` 增加前端静态产物构建与同步（不在 4C4G 远端跑 `npm run build`！）**：
     - 在本地/发版机（`haizhao`）执行 `cd cv-engine/frontend && VITE_WS_BASE=wss://call-minna.hehaizhao.site npm run build`，将 `dist/` 打包 `scp` 到远端并原子同步至 `/srv/minna-test/`。
  4. **`deploy/health_watchdog.sh` 适配 4C4G 生产静态托管**：
     - 当 `/srv/minna-test/index.html` 存在（生产模式）时，前端健康检查改为校验 `/srv/minna-test/index.html` 非空及本地 Caddy/静态服务可达，**不再强制要求 `:15173` 开发态 `vite` 进程存活**（允许生产机 `systemctl disable --now minna-tencent@frontend` 释放 **232MB 内存**）。

---

### 轨 2：派给 `2: worker-fe`（新增 `/admin/upload` 统一后台上传中心页 + 真实进度条 + E2E）

- **独占修改目录**：`cv-engine/frontend/`、`docs/reports/screenshots/`（严禁修改 `minna-core/` 与 `deploy/`）。

#### T2.1 新增专属页面 `/admin/upload`（`UploadCenterPage.vue` · 统一后台上传中心）
- **涉及文件**：
  - `cv-engine/frontend/src/pages/admin/UploadCenterPage.vue`（新增）
  - `cv-engine/frontend/src/services/adminCatalog.ts`（新增，封装 `XMLHttpRequest` `upload.onprogress` 真实上传进度回调，覆盖知识库、视频、音频、工具箱四类上传与列表/下架）
  - `cv-engine/frontend/src/components/admin/AdminLayout.vue`（左侧边栏第 1 项或第 2 项新增醒目导航 **「上传中心」** → `/admin/upload`）
  - `cv-engine/frontend/src/router/index.ts`（在 `/admin` children 下注册 `path: 'upload', name: 'admin-upload'`）
  - `cv-engine/frontend/src/i18n/messages.ts`（补齐 `zh-CN` / `zh-HK` / `en-US` 三语词条）
- **页面交互与视觉要求（全宽桌面工作台，深绿 `#1b4332` + 奶油白，零 Emoji）**：
  1. **顶部 4 品类切换卡（带实时已上线数量徽标）**：
     - **Tab 1 · 知识库文档（入库 OpenViking）**：拖拽上传 `.pdf / .docx / .txt / .md / 音视频` + 标题 + 授权来源必填 → **真实 `XHR upload.onprogress` 百分比进度条 + 已传 MB/总 MB** → 上传完成后当场显示：
       - `OpenViking URI` 状态徽章（绿色高亮显示 `viking://...`，清晰区分 `selfhosted :1933` 与降级状态）；
       - 提取的正文摘要预览框；
       - 快捷动作按钮：**「用这段内容立即试检索 OpenViking」**（页内内嵌实时检索框，当场输入关键词返回 OpenViking 命中片段与耗时 ms）+ **「前往审核队列发布」**（跳转 `/admin/review`）。
     - **Tab 2 · 育儿视频库（8 大分类 MP4）**：选择 8 大分类 + 标题 + 拖拽 MP4/MOV/WEBM → **真实字节进度条** → 上传成功当场展示 `<video controls autoplay muted>` 预览播放器 + **「打开家长端视频库核验」** 链接。
     - **Tab 3 · 放松音频（「给疲惫的你」）**：输入音频标题 + 拖拽 MP3/WAV/M4A → **真实字节进度条** → 上传成功当场展示 `<audio controls>` 试听条 + 家长端同步生效提示。
     - **Tab 4 · 实用工具箱（演示视频 + 可打印 PDF）**：同一表单支持拖拽 **「可打印 PDF 工具卡（必选）」** + **「演示视频 MP4（可选）」** + 工具名称 → **真实字节进度条** → 上传成功当场可播演示视频、可点开下载 PDF 核验。
  2. **下方「全站已上传内容实时总表」**：
     - 支持按「全部 / 知识库 / 视频 / 音频 / 工具箱」筛选，每行支持当场「预览播放 / 试检索 / 下架」。
  3. **同步修复 `VideosPage.vue`**：去掉 `setInterval` 假进度条，复用 `adminCatalog.ts` 的真实 `XHR upload.onprogress` 进度。

#### T2.2 Playwright 真上传端到端回归与高清截图
- **新增测试**：`cv-engine/frontend/e2e/wave8-upload-center.spec.ts`
  1. 登录后台进入 `/admin/upload`，逐一实测上传：① 一份 `.docx`/`.txt` 育儿知识文档、② 一段 `.mp4` 视频、③ 一段 `.mp3` 放松音频、④ 一套工具箱（`.pdf` + `.mp4`）；
  2. 断言进度条到达 `100%`、列表立即出现新增项且可取到签名 URL；
  3. 切换到家长端 `/parent`、`/parent/library`、`/parent/audio`、`/parent/toolbox`，断言刚刚后台上传的视频、音频、工具箱 **全部真实可见且可点击播放/下载**；
  4. 截取 1440×900 全宽高清图落盘 `docs/reports/screenshots/w8_admin_upload_center.png`！

---

### 轨 3：由 `0: main` + `3: ops` 执行（18 本真书上云 + 真流联调 + 4C4G 云端蜂群落地）

#### T3.1 同步 18 本真实育儿书至腾讯云 `:1933` 并开启生产真 OpenViking
1. 在 `haizhao` 检查 `http://127.0.0.1:1933/api/v1/fs/ls?uri=viking://resources/parenting-books`，通过 OpenViking `/api/v1/pack/export`（或同步 `~/.openviking` 数据目录后重启远端 `openviking.service`）将 **18 本真实育儿书** 完整同步到腾讯云 `134.175.154.244:1933`，并清理腾讯云 `:1933` 上旧的 `01_产品与整体架构` / `02_开发与接口规范` / `03_实施计划与验收` 目录，防止家长问答串入开发文档！
2. 在腾讯云 `/etc/minna/env` 与 `Ask-Dr-Minna-Agent-private/bailian.env`（或 `minna_run.py` 启动环境）补齐：
   ```bash
   KB_FALLBACK_MODE=selfhosted
   OPENVIKING_SELFHOST_API_BASE=http://127.0.0.1:1933
   ```
3. 重启腾讯云 `minna-api`、`minna-worker`、`minna-tencent@brain`，停用并 disable 无用的开发态 `minna-tencent@frontend`（`sudo systemctl disable --now minna-tencent@frontend`），释放 232MB 内存。
4. **线上真闭环实测**：向腾讯云生产 API 上传一份测试育儿知识文档 → 断言返回 `ov_resource_uri` 以 `viking://` 开头（绝非 `local://`）→ 独立审核员账号批准发布 → 调用 `/api/v1/admin/knowledge/test-search` 与 Brain 问答断言真实命中！

#### T3.2 公网 ASR + MiniMax TTS + 百度数字人全链路真 API 验通
1. 核验腾讯云 `https://call-minna.hehaizhao.site/minna/baidu` 静态与 `/api/v1/characters`、`/api/v1/sessions`、`/ws/chat/*` 全通（实测创建百度曦灵会话拿到 `baidu_xiling.iframe_url` 并正常释放）。
2. 核验家长端 L3（`/parent/call-prep` 准入 + 引擎开房）与 L2 真实语音（用一段真实中文测试语音请求 `POST https://call-minna.hehaizhao.site/business-api/api/v1/voice/session/turn`，验证经过百炼 ASR → Brain `:18100` 检索 `:1933` 育儿书 → MiniMax `minna_cn_clone02` 返回真实可播放音频字节，且 `minute_ledger` 扣费为 `0`）。

#### T3.3 在 4C4G 腾讯云 (`134.175.154.244`) 部署轻量常驻蜂群（带双 Skill，防 OOM）
- **设计原则（针对 4C4G 未扩容主机量身定制）**：
  - 严禁在 4C4G 云端同时开 3–4 个重型 `claude` 进程或跑无限制 `npm run build` / 满核 `go build`；
  - 采用 **「云端 2 窗口轻量驻场蜂群（`cloud-lite`）」** 架构：常驻内存控制在 **< 220MB**，既能在云端独立干活、巡检、热修和写报告，又保障线上 7×24 稳定不爆内存！
- **具体落地文件与操作**：
  1. **升级 `scripts/swarm_ctl.sh` + 新增 `scripts/swarm_bootstrap.sh`（跨 Mac `haizhao` 与 Linux 腾讯云自适应）**：
     - 自动检测 OS 与 `SWARM_MODE`（`haizhao` 默认 `full` 4 窗口：`0:main, 1:worker-be, 2:worker-fe, 3:ops`；腾讯云 Linux 4C4G 默认 `cloud-lite` 2 窗口：`0:main, 1:ops`）；
     - 去除硬编码的 `/Users/haizhao/...` 路径，自适应 `/opt/homebrew/bin`、`/usr/local/bin`、`~/.nvm`、`~/.local/bin`；
     - 在 `cloud-lite` 模式下启动 `claude`（`cc-d`）时自动注入 `NODE_OPTIONS="--max-old-space-size=384"`，且当执行 `dispatch be` / `dispatch fe` 时在 `cloud-lite` 模式自动路由给 `0: main` 串行安全执行，接口 100% 兼容！
     - `scripts/swarm_ctl.sh` 新增远程穿透参数：`./scripts/swarm_ctl.sh --cloud status` / `./scripts/swarm_ctl.sh --cloud dispatch main "<指令>"`，支持从本地 Mac 或 `haizhao` 一条命令直接调度腾讯云上的蜂群！
  2. **新增云端专属运维蜂群 Skill**：`github-repo/.claude/skills/minna-cloud-ops/SKILL.md` + 更新 `github-repo/.claude/skills/minna-swarm-dispatch/SKILL.md`：
     - `minna-cloud-ops` 明确写死 4C4G 云端 Agent 的安全护栏（`go build -p 1`、禁止在云端跑 Playwright 多浏览器并发、优先只读诊断 `health_watchdog.sh --json` / `daily_reconcile.sh` / OpenViking `:1933` 探活、修改配置前备份回滚锚点、严禁泄露 `Ask-Dr-Minna-Agent-private` 凭据）。
  3. **在腾讯云 `134.175.154.244` 实装并拉起 `tmux` 会话 `minna-swarm`**：
     - 在 `134.175.154.244` 安装 `@anthropic-ai/claude-code` CLI，从 `haizhao` 将最小必要的 Claude CLI 鉴权配置同步至 `ubuntu@134.175.154.244:~/.claude/`（设权限 `600`，绝不入 Git），软链/放置仓库 `.claude/skills/{minna-swarm-dispatch,minna-cloud-ops}` 到 `~/.claude/skills/`；
     - 运行 `./scripts/swarm_bootstrap.sh --mode cloud-lite` 在腾讯云拉起 `tmux` 会话 `minna-swarm`（`0: main` 运行 `cc-d`，`1: ops` 就绪）；
     - **实测派活验证**：执行 `./scripts/swarm_ctl.sh --cloud dispatch main "请使用 minna-cloud-ops 技能执行一次线上 health_watchdog.sh --json 与 free -h 内存自检，并输出简要结论"`，确认腾讯云蜂群真实接单、执行并完成响应，且主机 `available` 内存保持健康（`> 1.0Gi`）！

---

## 二、总体验收门禁（0 FAIL 方可收工）

1. `cd minna-core && .venv/bin/python -m pytest tests/ -q`：**全部 PASS（0 failed）**，含新增的 OpenViking `:1933` 真入库单测与音频/工具箱流式上传单测。
2. `cd cv-engine/frontend && npm run build`：**0 TS/Vite 错误**。
3. `cd cv-engine/frontend && npx playwright test e2e/wave8-upload-center.spec.ts`：**全部 PASS**，且产出 `docs/reports/screenshots/w8_admin_upload_center.png`。
4. 合并进 `main` 并通过更新后的 `MINNA_SERVER_IP=134.175.154.244 ./deploy/deploy_tencent_full.sh --yes` 正式发布至腾讯云，远端 `./deploy/health_watchdog.sh --json` **0 FAIL**。
5. 腾讯云 `:1933` 实测搜育儿问题返回 **18 本真实育儿书 `viking://resources/parenting-books/...`**（零旧开发文档污染），且后台新传文档真实生成 `viking://...` URI。
6. `haizhao` 与腾讯云 `134.175.154.244` 双端 `./scripts/swarm_ctl.sh status` 均显示 `tmux minna-swarm` 在线可用。

---

## 三、强制要求：飞书文档图文汇报

全部完成后，必须通过 `lark-cli` 将 Wave 8 完整验收报告（含新增的 `/admin/upload` 高清截图、OpenViking `viking://` 真入库与 18 本真书线上检索证据、ASR+MiniMax+百度数字人公网联通证据、4C4G 腾讯云蜂群 `minna-swarm` 在线状态与调用命令）追加写入：
- `https://zhihui-ai.feishu.cn/wiki/L9vDwRFkOikj31kVe1IcgpK5nwf?from=from_parent_docx`
- 写完删除临时 `_phase_report.md`，确保 Git 工作区干净并推送 `origin/main` 与 `origin/feat/swarm-full-skeleton`。
