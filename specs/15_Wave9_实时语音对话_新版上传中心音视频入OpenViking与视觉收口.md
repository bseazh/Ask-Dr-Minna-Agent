# Spec 15：Wave 9 免费语音实时对话 + 重做后台上传中心（音视频自动转写入 OpenViking）+ 视觉收口

> **执行模式（新 `minna` Skill · 真 4-Agent 蜂群分工，严禁 `0:main` 越界代劳！）**：
> - **`0: main`**：纯指挥官——拆单、并行 `dispatch be` & `dispatch fe`、审阅合并分支、合并后 `dispatch ops` 发版与写飞书。**严禁 `0: main` 亲手改业务代码、跑漫长构建/E2E 或直接跑 `deploy_tencent_full.sh`！**
> - **`1: worker-be`**：独占 `minna-core/`、`cv-engine/server/`、`cv-engine/inference/`（轨 1）。
> - **`2: worker-fe`**：独占 `cv-engine/frontend/`、`docs/reports/screenshots/`（轨 2）。
> - **`3: ops`（独立 `cc-d` 运维验收 Agent）**：独占 `deploy/`、全量体检、腾讯云生产部署、线上真 API 探活、4C4G 云端蜂群巡检与飞书图文汇报（轨 3）。
>
> **强制汇报飞书文档（由 `3: ops` 负责写入）**：`https://zhihui-ai.feishu.cn/wiki/L9vDwRFkOikj31kVe1IcgpK5nwf?from=from_parent_docx`

---

## 一、轨 1：派给 `1: worker-be`（音视频自动抽轨转写构建 OpenViking 知识库 + 纯语音实时会话适配）

### T1.1 音视频全自动转写 & 结构化构建 OpenViking 知识库流水线（核心！）
- **涉及文件**：
  - `minna-core/minna/worker/transcribe.py`
  - `minna-core/minna/worker/ov_ingest.py`
  - `minna-core/minna/domains/knowledge/router.py` & `service.py`
  - `minna-core/tests/domains/test_media_ov_pipeline.py`（新增）
- **具体要求**：
  1. **重构 `transcribe.py`（彻底淘汰已 404 的 `qwen2-audio-instruct`）**：
     - 当 `DASHSCOPE_API_KEY` 存在且 `TRANSCRIBE_BACKEND` 为 `dashscope`（或未显式指定为 `mock` 时，生产默认开启 `dashscope`）走真实转写；单测无 key 时自动回退 `mock`。
     - **使用系统 `ffmpeg` + `ffprobe` 自动预处理音视频**：
       - 支持 `.mp4 / .mov / .webm / .m4v / .mp3 / .wav / .m4a / .aac / .ogg`；
       - 用 `ffmpeg -y -i <in> -vn -ac 1 -ar 16000 -b:a 64k <out.mp3>` 抽取轻量 16kHz 单声道 MP3 音轨（4C4G 极省内存）；
       - 若音频超过 180 秒，使用 `ffmpeg -f segment -segment_time 180` 自动分段切片；
       - 逐段调用腾讯云已实测 `200 OK` 的 **百炼 `qwen3-asr-flash`**（OpenAI 兼容 `/chat/completions`，`content: [{"type": "audio", "audio": {"url": "data:audio/mp3;base64,..."}}, {"type": "text", "text": "..."}]`）识别精准中文逐字稿并按顺序合并；
       - 调用 **百炼 `qwen-flash`** 将合并后的逐字稿提炼成结构化育儿知识 Markdown：
         ```markdown
         # <标题>
         ## 核心育儿要点
         - ...
         ## 实操沟通话术示例
         - ...
         ## 完整语音转写全文
         ...
         ```
     - **红线 2（零原文日志）**：日志仅记文件 sha256 前缀、时长秒数、切片数、耗时 ms 与转写字数，严禁打印逐字稿原文！
  2. **修正 `ov_ingest.py`：音视频向 OpenViking (`127.0.0.1:1933`) 提交结构化 `.md` 文档**：
     - 当 `asset_type in ("audio", "video")` 时，先走 `transcribe_media()` 产出结构化 Markdown，再把 **`.md` 字节流（文件名 `<stem>.md`）** 提交给自建 OpenViking `:1933`（`temp_upload` → `resources` → 轮询 `tasks`），确保生成真实可检索的 **`viking://...` URI**，同时保留原视频/音频的 `storage_key` 供播放！
  3. **上传接口升级（支持「一鱼两吃」+ `admin/ops` 一键直发入白名单）**：
     - `POST /api/v1/admin/knowledge/assets/upload` 新增可选表单字段：
       - `auto_publish: bool = False`：仅当操作者为 **`ops` 角色（超级管理员 `admin`）** 且 `auto_publish=True` 时，入库成功后自动批准并写入发布白名单（`publish_status="published"`），让管理员上传完音视频后家长端语音/数字人**当场就能问到刚传的内容**！**普通 `uploader` 角色严守红线 4（`auto_publish` 无效，自审仍返回 `403 SELF_REVIEW_FORBIDDEN`）！**
       - `also_publish_catalog: bool = False` + `catalog_section: str = ""`（`video_library` / `audio_calm`）+ `category_code: str = "emotion_behavior"`：当上传视频或音频且勾选同步发布到家长端时，同一份流式落盘文件同步写入 `media_catalog_items`，实现「传一次，家长端可看可听 + AI 立刻学会」一鱼两吃！
     - 新增流水线进度查询接口 `GET /api/v1/admin/knowledge/versions/{version_id}/pipeline`：返回 `{version_id, stage: "uploaded"|"transcribing"|"structuring"|"ingested_ov"|"published"|"failed", transcript_chars, ov_resource_uri, ov_mode, publish_status, preview_markdown, catalog_item_id}`，供新版上传页右侧 4 阶段状态机实时展示！

### T1.2 免费语音聊聊（`/parent/voice`）后端纯语音实时通道保障（零数字人、零扣费）
- **涉及文件**：
  - `cv-engine/server/internal/api/handlers.go`（核对 `POST /api/v1/sessions` 对 `avatar_enabled: false` + `local_image` 纯语音模式的支持，确保不触发百度曦灵建房且不写入 `minute_ledger`）
  - `minna-core/minna/domains/voice/router.py` & `service.py`（核对降级接口 `POST /api/v1/voice/session/turn` 同时返回清晰 `transcript`（ASR 识别文字）、`reply_text`、`audio_base64`（MiniMax `minna_cn_clone02`, `speed=1.0`）、`degraded` 标记，且 `minute_ledger` 扣费恒 = 0）
- **门禁**：运行 `cd minna-core && .venv/bin/python -m pytest tests/ -q` 全绿（含 `test_media_ov_pipeline.py`）并回报 commit SHA。

---

## 二、轨 2：派给 `2: worker-fe`（实时流式免费语音 + 重做 `/admin/upload` + `/parent/chat` 奶油绿统一）

### T2.1 升级 `/parent/voice`（`VoiceSessionPage.vue`）：真·实时全双工语音对话（ASR 实时出字默认展开 + MiniMax 音色）
- **涉及文件**：
  - `cv-engine/frontend/src/pages/parent/VoiceSessionPage.vue`
  - `cv-engine/frontend/src/composables/useRealtimeVoice.ts`（新增：封装直连 `cv-engine` 纯语音 WebRTC + `/ws/chat/:id` 实时流，及微信/受限环境 Web Audio VAD 自动停录降级）
  - `cv-engine/frontend/src/i18n/messages.ts`
- **交互与体验要求**：
  1. **主链路：实时全双工对话（直连 `cv-engine` 纯语音模式，零扣费）**：
     - 进入 `/parent/voice` 调用 `admitSession('audio_only')`，顶部清晰展示温润绿色状态徽章：**「免费实时语音 · 不消耗每月 20 分钟面对面额度」** + 实时连接状态（`正在倾听` / `Dr Minna 正在说（说话即可打断）` / `思考中`）+ 动态声波球；
     - 点击「开始实时语音通话」后，选用 `local_image` 角色（`avatar_enabled: false`）建立 `cv-engine` WebRTC/WS 实时音频通道（**绝不开启百度数字人房间**）：
       - **实时 ASR 识别文字默认展开显示**：麦克风说话时，实时流式展示家长说出的文字（草稿态 → 定稿气泡），旁边提供「隐藏文字 / 显示文字」切换开关；
       - **MiniMax 克隆音色实时播报**：经 Brain（检索 OpenViking 18 本真书 + 后台新传知识）流式返回，由 MiniMax `minna_cn_clone02` 实时语音播报；
       - **随时打断（Barge-in）**：周博士播报期间，家长直接开口即可打断并开始新一轮对话。
  2. **微信 / 弱网无缝自动降级**：
     - 若 WebRTC 建连失败或超时（如部分微信内置浏览器），自动降级为 **Web Audio 音量阈值 VAD 连续对话模式**（自动检测开口 → 静音 1.3s 自动发送至 `/api/v1/voice/session/turn` → 展示百炼 ASR 识别文字 + 播放 MiniMax `minna_cn_clone02` 语音 → 播完自动继续倾听），同样保留底部文字输入框与 8 个常见困扰快捷气泡。
  3. **挂断闭环不变**：点击「结束对话」后仍跳转 `/parent/call-summary`（P0 行动计划 opt-in 默认未勾选）。

### T2.2 重做 `/admin/upload`（`UploadCenterPage.vue`）：极简高颜值全品类上传 + 音视频自动建库流水线
- **涉及文件**：
  - `cv-engine/frontend/src/pages/admin/UploadCenterPage.vue`
  - `cv-engine/frontend/src/services/adminCatalog.ts`
  - `cv-engine/frontend/src/i18n/messages.ts`
- **重做设计要求（奶油白 + 深绿 `#1b4332`，全宽桌面工作台，零 Emoji）**：
  1. **统一智能拖拽区（支持一拖即识别）**：
     - 顶部保留清爽的 4 品类切换卡（**全能入库：文档/音频/视频** ｜ **仅发育儿视频** ｜ **仅发放松音频** ｜ **实用工具箱**），在主模式「全能入库」中，直接拖入 `.pdf / .docx / .txt / .md / .mp3 / .wav / .m4a / .mp4 / .mov / .webm` 自动识别文件类型、时长与大小；
     - 上传音频或视频时，表单清晰提供两个实用开关（默认勾选）：
       - `[✓] 自动抽取音轨、百炼 ASR 转写并写入 OpenViking 知识库`
       - `[✓] 同步发布到家长端内容库（可选 8 大视频分类或「给疲惫的你」音频）`
       - `[✓] 直接发布入白名单，家长端立即可问（仅 ops 超级管理员可见并生效；普通上传员不显示，自动进审核队列）`
  2. **右侧 4 阶段实时流水线可视化卡**：
     - 展示 4 步进度节点与实时状态：`① 文件流式上传（XHR 真实 % 与 MB）` → `② ffmpeg 抽音轨与百炼 ASR 转写` → `③ AI 提炼结构化育儿知识 Markdown` → `④ OpenViking 向量入库（高亮展示真实 viking://... URI）`；
     - 入库完成后，下方直接可展开阅读**转写后的结构化知识 Markdown**、当场播放原视频/音频、并在页内 **OpenViking 检索框** 一键填入标题/关键词试搜验证命中！
  3. **顺手修掉检索统计语序瑕疵**：把旧版 `延迟 ms 291 ms · 命中 条 5` 修正为规范中文 `检索通道 openviking_selfhosted · 延迟 291 ms · 命中 5 条`。

### T2.3 视觉收口：重构 `/parent/chat`（`TextChatPage.vue`）消灭暗黑赛博皮肤
- **涉及文件**：`cv-engine/frontend/src/pages/parent/TextChatPage.vue`
- **具体要求**：
  - 彻底移除早期 CyberVerse 的深黑网格背景、`ASK DR MINNA · L1` 内部技术标头、`[ 发送 ]` 终端样式按钮与暗灰卡片；
  - 全面统一为与 `HomePage.vue` / `LoginPage.vue` / `VoiceSessionPage.vue` 完全一致的 **温润奶油白底（`#f6f4ec` / `#fffdf7`）+ 深绿主色（`#294d39` / `#3f7a5e`）+ 圆角柔和卡片**，保留已上线的 8 大高频育儿预设提问卡片与 `0 / 500` 字数统计，让整个家长端视觉 100% 统一！

### T2.4 Playwright 回归与新版高清截图
- 新增 `cv-engine/frontend/e2e/wave9-voice-and-upload.spec.ts`：
  - 验证 `/parent/voice` 实时语音界面渲染、ASR 识别文字默认展开且可切换隐藏、预设气泡可发、零分钟扣费；
  - 验证新版 `/admin/upload` 上传音频/视频触发 4 阶段流水线并展示转写预览与 `viking://` URI，检索统计语序正常；
  - 验证 `/parent/chat` 为奶油白+深绿主题（背景非深黑、无 `L1` 内部字样）；
  - 截取 3 张高清图落盘：
    - `docs/reports/screenshots/w9_voice_realtime.png`
    - `docs/reports/screenshots/w9_upload_center_av.png`
    - `docs/reports/screenshots/w9_text_chat_cream.png`
- 门禁：`npm run build` 0 错 + `npx playwright test` 全绿，提交并回报 commit SHA。

---

## 三、轨 3：派给 `3: ops`（独立 `cc-d` 运维验收 Agent 专属任务！）

> `0: main` 合并 `worker-be` 与 `worker-fe` 提交至 `main` 后，将本轨完整派发给 `3: ops` 执行：

1. **全量回归与安全检查**：
   - 运行 `cd minna-core && .venv/bin/python -m pytest tests/ -q` 与 `./scripts/swarm_ctl.sh verify all` 确认 0 FAIL。
2. **同步新 `minna` Skill 与部署腾讯云生产**：
   - 确认腾讯云 `/etc/minna/env` 已开启 `TRANSCRIBE_BACKEND=dashscope`、`KB_FALLBACK_MODE=selfhosted`、`OPENVIKING_SELFHOST_API_BASE=http://127.0.0.1:1933`；
   - 执行 `MINNA_SERVER_IP=134.175.154.244 ./deploy/deploy_tencent_full.sh --yes` 正式部署（前端在 `haizhao` 构建后同步至 `/srv/minna-test`）；
   - 将仓库新 `.claude/skills/minna/SKILL.md` 同步软链至腾讯云 `ubuntu@134.175.154.244:~/.claude/skills/minna`（同时清理旧 `minna-swarm-dispatch` 软链）。
3. **线上真机级 API 实测（严禁只跑本地 Mock！）**：
   - 远端跑 `./deploy/health_watchdog.sh --json`（12/12 PASS）与 `./scripts/swarm_ctl.sh --cloud status`（确认 4C4G 云端蜂群在线且 `available > 1.2Gi`）；
   - 线上用真实带语音的测试 `.mp3` / `.mp4` 调用 `POST https://call-minna.hehaizhao.site/business-api/api/v1/admin/knowledge/assets/upload`（`auto_publish=true`），验证真实经过 `ffmpeg` → 百炼 `qwen3-asr-flash` 转写 → OpenViking `:1933` 生成 `viking://` URI → `test-search` 当场命中！
   - 线上验证 `/parent/voice` 纯语音会话可建连且不扣面对面分钟。
4. **飞书图文归档与资源清理**：
   - 使用 `lark-cli` 将 Wave 9 成果、实测数据与 3 张新截图（`w9_voice_realtime.png`、`w9_upload_center_av.png`、`w9_text_chat_cream.png`）写入 `https://zhihui-ai.feishu.cn/wiki/L9vDwRFkOikj31kVe1IcgpK5nwf?from=from_parent_docx`；
   - 清理全部临时文件/测试进程，推送 `origin/main` 与 `origin/feat/swarm-full-skeleton`，汇报完成。
