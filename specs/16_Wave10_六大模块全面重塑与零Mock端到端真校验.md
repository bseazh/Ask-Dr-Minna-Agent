# Spec 16：Wave 10 六大模块全面重塑 + Zero-Mock 端到端真校验总攻蓝图

> **执行模式（统一 `minna` Skill · 真 4-Agent 蜂群分工）**：
> - **`0: main`（纯指挥官）**：严禁亲手改业务代码、跑构建/Playwright、部署腾讯云或写飞书！只做：① `clear all` 清理工人上下文；② 并行 `dispatch be` & `dispatch fe`；③ 审阅并合并至 `main`；④ `dispatch ops` 执行 Zero-Mock 生产端到端真校验、发版腾讯云、更新 `docs/07_验收对照表.md` 与飞书图文汇报；⑤ 若 `ops` 校验发现任何一项降级 Mock / 破版 / 404，立刻打回对应轨修到 0 FAIL！
> - **`1: worker-be`**：独占 `minna-core/`、`cv-engine/server/`、`cv-engine/inference/`（模块 B 后端、模块 C 微课真媒体生成、模块 E 计费/通话接口核验）。
> - **`2: worker-fe`**：独占 `cv-engine/frontend/`、`docs/reports/screenshots/`（模块 A 统一顶栏与账号闭环、模块 B 上传中心、模块 C 课程级看视频页、模块 D 语音页精修、模块 E 全新奶油绿数字人通话页）。
> - **`3: ops`（独立 `cc-d` 运维验收 Agent）**：独占 `deploy/`、`scripts/e2e_prod_verify.py`（新增 Zero-Mock 生产真校验套件）、`docs/07_验收对照表.md` 更新、腾讯云发版、4C4G 蜂群巡检与飞书图文归档。
>
> **强制汇报飞书文档（由 `3: ops` 负责写入）**：`https://zhihui-ai.feishu.cn/wiki/L9vDwRFkOikj31kVe1IcgpK5nwf?from=from_parent_docx`

---

## 一、总体红线（违背任一条直接判 FAIL 打回重做）

1. **Zero-Mock 铁律**：线上音视频上传转写**必须** `transcribe_degraded == False`（严禁再落 mock 假文本！）；自建 OpenViking 入库必须返回真实 `viking://...` URI；语音与数字人真流必须真实过百炼 ASR + Brain `:18100` + MiniMax `minna_cn_clone02`（语速 `1.0`）。
2. **100% 奶油白 + 深绿视觉统一**：家长端全站（登录、同意、首页、视频库、音频、工具箱、文字聊、语音聊、数字人通话、总结、我的计划、账单、紧急求助）必须共用同一套温润奶油白（`#f6f4ec` / `#fffdf7`）+ 深绿（`#1b4332` / `#294d39` / `#3f7a5e`）设计语言，**绝不允许在家长任何路径再出现 CyberVerse 暗黑工程界面、内部代号（如 `L1/L2/L3`）或 Emoji**。
3. **禁止 4 秒彩条测试视频**：首页与视频库中预置的育儿示范课必须升级为**带精致中文图文画面 + 真实人声（MiniMax 克隆音色）配音讲解的 15–25 秒真实育儿微课 MP4 + 高清封面图**，点开即有画面、有人声、有干货。

---

## 二、轨 1：派给 `1: worker-be`（后端核心修复 + 真人声微课生成 + 完整接口支撑）

### M-B1（修复致命 Bug）：修通 `transcribe.py` 百炼 `qwen3-asr-flash` 真契约 & OpenViking WebDAV 删除
- **涉及文件**：
  - `minna-core/minna/worker/transcribe.py`
  - `minna-core/minna/worker/ov_ingest.py`
  - `minna-core/minna/domains/knowledge/router.py`
  - `minna-core/tests/domains/test_media_ov_pipeline.py`
- **精确修复要求（基于 Wave 9 `3: ops` 线上实测证据矩阵，严禁偏离！）**：
  1. **修复百炼 `qwen3-asr-flash` 请求体契约**：
     - 线上实测已证实：`qwen3-asr-flash` 对 `audio: {"url": ...}` 或带 `text` part 的请求会返回 `500 pydantic` / `400 dedicated task 'asr' does not support this input`；
     - **唯一正确契约**（与同仓当时已跑通的旧 L2 语音 ASR 客户端 100% 对齐，该客户端已于 Phase 3.1 下线）：
       ```python
       "messages": [
           {
               "role": "user",
               "content": [
                   {"type": "audio", "audio": f"data:audio/{fmt};base64,{b64}"}
               ],
           }
       ]
       ```
       `content` 中**只放这一个纯字符串 data-URL 的 audio part**，绝不混放 `text` part！拿到真实逐字稿后再单独调 `qwen-flash` 整理成结构化育儿知识 Markdown（`# 标题 / ## 核心育儿要点 / ## 实操沟通话术示例 / ## 完整语音转写全文`）。
  2. **修复 `ov_ingest.py::remove_resource`（兼容 OpenViking 0.5.5 WebDAV 删除）**：
     - 线上自建 OpenViking 0.5.5 无 `DELETE /api/v1/resources`，改为将 `viking://resources/<rel>` 映射至 `DELETE {selfhost_base}/webdav/resources/<rel>`（200/204 即视为删除成功）。
  3. **修复 `POST /api/v1/admin/knowledge/test-search` 白名单标记逻辑**：
     - 对自建 OpenViking `:1933` 中已入库的 18 本核心育儿书（`uri.startswith("viking://resources/parenting-books/")`）以及白名单内的 `viking://` URI，均正确标记 `in_whitelist: True`（不再把 18 本核心书误标成红色「不在白名单」）。

### M-C1：升级 `seed_rich_media.py` —— 告别 4 秒彩条，生成「图文精美 + 真人声配音」育儿示范微课 MP4 + 封面图
- **涉及文件**：
  - `minna-core/scripts/seed_rich_media.py`
  - `minna-core/minna/domains/catalog/service.py` & `router.py`（`serialize_item` 新增可选 `cover_url` / `summary_zh` / `summary_en` 字段，向后兼容）
- **具体要求**：
  1. 为 8 大育儿分类共 **16 条示范微课** 配上每条专属的 **120–180 字专业育儿口语讲稿**（周博士温润口吻：共情 + 1 个核心方法 + 1 句实操话术）与 **30 字课程摘要（`summary_zh`）**；
  2. **生成精美封面图（1280×720 PNG）**：使用 Pillow / ReportLab 渲染柔和奶油绿背景、优雅中文标题、分类标签、3 条要点卡片与「Dr Minna 育儿微课」角标（绝不使用彩条或纯单色方块！）；
  3. **合成真实语音配音（15–25 秒）**：优先调用本机/环境中的 `MINIMAX_API_KEY`（`minna_cn_clone02`, `speed=1.0`，已生成文件幂等缓存不重复花钱）合成周博士克隆声微课讲解音频；若环境无 key 则用温暖人声/轻柔音轨兜底；
  4. **用 `ffmpeg` 将高清图文封面 + 真实语音合成为标准 H.264 + AAC MP4（`-movflags +faststart` 支持秒开拖动）**，同时保存封面图 `cover_key` 供 `/parent/library` 课程卡片网格展示！

### M-A1：家长账号个人中心接口补齐
- **涉及文件**：`minna-core/minna/domains/auth_consent/router.py`、`minna-core/minna/domains/admin_users/router.py`
- **具体要求**：
  - 新增 `GET /api/v1/auth/me`：返回当前登录用户的脱敏信息 `{user_id, display_account, phone_masked, role, school_id, balance_seconds, consent_version}`，供全局顶栏 `ParentHeader.vue` 显示当前账号、剩余分钟与退出/改密/撤回同意操作。
  - 确保 `POST /api/v1/auth/password/set`、`POST /api/v1/consent/withdraw` 在家长端可直接平滑调用。

- **轨 1 门禁**：运行 `cd minna-core && .venv/bin/python -m pytest tests/ -q` 全绿（0 failed），提交并回报 commit SHA。

---

## 三、轨 2：派给 `2: worker-fe`（六大前端模块彻底重构与视觉 100% 统一）

### M-A2：全局统一家长顶栏 `ParentHeader.vue` + 账号/改密/退登/撤回同意抽屉
- **涉及文件**：
  - `cv-engine/frontend/src/components/parent/ParentHeader.vue`（新增）
  - `cv-engine/frontend/src/pages/parent/HomePage.vue` 及全部 `/parent/*` 页面引入 `ParentHeader`
  - `cv-engine/frontend/src/pages/admin/AdminLoginPage.vue`（登录成功后默认跳转 **`/admin/upload`**，不再跳旧 `/admin/knowledge`！）
- **要求**：
  - `ParentHeader.vue` 采用温润奶油白顶栏 + 深绿字，对齐 [Sample Webpage.png](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/000-Assets/User_requirements/03_SOURCES/Sample%20Webpage.png) 质感：左侧品牌标识 `Ask Dr Minna`（点回 `/parent`）；中间快捷导航（`首页` / `视频库` / `工具箱` / `我的计划`）；右侧展示 **剩余面对面分钟徽标** + **语言切换（简/繁/EN）** + **账号头像胶囊**（点开下拉支持：查看当前账号与校区、**修改密码**、**撤回知情同意**、**切换账号 / 退出登录**）。
  - 首页 `HomePage.vue` 在八分类下方增加对齐参考图的 **「快速问问 Dr Minna」直达输入框**（输入问题按回车直接带着问题跳 `/parent/chat` 发起问答！）。

### M-E2（重头戏！）：全新家长端面对面数字人通话页 `ParentAvatarCallPage.vue`（彻底替换老百度/CyberVerse 暗黑工程页！）
- **涉及文件**：
  - `cv-engine/frontend/src/pages/parent/ParentAvatarCallPage.vue`（新增，路由 `/parent/avatar-call/:id`）
  - `cv-engine/frontend/src/router/index.ts`（注册 `/parent/avatar-call/:id`）
  - `cv-engine/frontend/src/pages/parent/CallPrepPage.vue` & `QueuePage.vue`（建房成功后跳转至 **`/parent/avatar-call/${call.engine_session_id}`**，不再跳老 CyberVerse 暗黑 `SessionPage.vue`！原 `/session/:id` 仅保留给 `/minna/baidu` 开发调试用）
- **交互与视觉要求（100% 贴合奶油白 + 深绿主视觉，零赛博暗黑元素！）**：
  1. **响应式沉浸布局**：
     - **桌面端**：左侧温润大圆角卡展示 **Dr Minna 百度曦灵实时数字人视频画面**（复用 `BaiduXilingPlayer.vue` + `useWebRTC` / `useDirectWebRTC` + `useChat`，画面下方配清晰主控栏：麦克风开关、打断说话、「打开实用工具箱」、静音、大红温润圆角「结束通话」按钮）；右侧为奶油白对话记录与文字备用输入框；
       **【已过时 · 2026-12-13 注】**本行的 `useWebRTC` / `useDirectWebRTC` 是 Wave 10 当时的做法；迁移提交 `3201690`（2026-12-10）把通话页换成 `useLiveKitVoice` 后两者即不可达，已在 WP0.5 删除（引用图脚本 `scripts/check_frontend_reachability.py` 证实零引用，git 历史可找回）。此行保留为历史，现状以本注为准。
     - **手机端（375px）**：上方大面积圆角数字人画面 + 状态胶囊（`正在连接` / `欢迎词（不计时）` / `正在倾听` / `Dr Minna 正在回复` / `工具箱使用中 · 已暂停计时`）；下方可展开/收起对话文字区与底部大触控操作栏。
  2. **完整计时与商业规则闭环**：
     - 顶部优雅展示 **「本月面对面剩余 `MM:SS`」**，欢迎词阶段明确标注「欢迎词不计时，您开口后开始计费」；
     - 首次有效开口触发 `markFirstUtterance` 开始实时倒计时；
     - **通话内抽屉式「实用工具箱」**：点击工具箱按钮在页内滑出工具箱抽屉（看演示视频 / 下 PDF），打开瞬间自动调用 `pauseL3Timer` 暂停计时并显示「已暂停计时」，关闭抽屉返回通话自动调用 `resumeL3Timer` 恢复（不自动抢开麦）；
     - 剩余 2 分钟弹出温润金色横幅展示 Dr Minna 定稿提醒话术（*「这个月我们还能面对面聊两分钟。你可以慢慢说，之后我们还可以用语音接着聊。」*）；
     - 余额归零弹出温和转场卡，一键无缝跳转 `/parent/voice` 继续免费语音聊；
     - 点击「结束通话」自动释放百度数字人房间 + 调 `finishL3Call` + 跳转 `/parent/call-summary?session_id=...&duration_seconds=...`（进入 P0 行动计划保存确认）。

### M-D2：精修免费语音实时对话页 `VoiceSessionPage.vue`（消灭 Wave 9 截图 3 处瑕疵）
- **涉及文件**：`cv-engine/frontend/src/pages/parent/VoiceSessionPage.vue`
- **精准修复清单**：
  1. **消灭默认弹出刺眼大红框**：未点击「开始实时语音通话」前绝不主动报红框「麦克风权限被拒绝」；仅当用户主动点击开麦且浏览器确实返回 `NotAllowedError` 时，在麦克风按钮下方以柔和琥珀色折叠小提示引导授权，同时保持下方文字输入与预设问题随时可用；
  2. **修正字幕开关文案反转 Bug**：将容易误解的 `☑ 隐藏文字` 改为清晰的双态胶囊按钮——当前文字展开时显示 **`收起实时文字`**，收起时显示 **`展开实时文字`**（默认展开，直观看到百炼 ASR 实时识别文字！）；
  3. **修复 2 处布局瑕疵**：
     - 预设问题胶囊改为 `flex-wrap: wrap`（或带渐变遮罩与完整展示），彻底消灭 `收手机平` 被硬切半的问题；
     - 修复发送消息时出现空白白椭圆占位泡的渲染条件（`v-if="turn.content && turn.content.trim()"`，思考中改为清晰的「Dr Minna 正在思考…」气泡）；
  4. **升级通话舞台视觉**：顶部居中展示周博士真实圆形头像 + 呼吸声波圈 + 柔和绿底「免费实时语音 · 不消耗面对面分钟」徽章。

### M-C2：升级看视频体验 `LibraryPage.vue`（从简陋列表 → 商业级育儿视频课程库）
- **涉及文件**：`cv-engine/frontend/src/pages/parent/LibraryPage.vue`
- **视觉与交互要求**：
  1. **顶部 8 大分类横向胶囊导航栏**（带图标与每类课程数量）；
  2. **置顶大屏课程播放器区（16:9 大圆角剧院卡）**：选中任一课程即在顶部大屏播放（带 `poster` 高清封面图、`controls`、`playsinline`），播放器下方清晰展示课程标题、分类标签、时长、30 字育儿要点摘要、以及 **「看完有困惑？立即问 Dr Minna」** 快捷按钮；
  3. **下方课程卡片网格（桌面 3 列 / 手机 1–2 列）**：每张卡片包含 **16:9 课程封面图 + 右下角深色半透明时长角标 + 播放图标悬浮层 + 标题与摘要 + 正在播放深绿高亮边框**；
  4. 保留视频播放结束 `@ended` 弹出 Dr Minna 定稿引导卡（看同类其他视频 / 和 Dr Minna 聊聊 / 返回首页）。

### M-B2：优化 `/admin/upload` 后台上传中心细节
- **涉及文件**：`cv-engine/frontend/src/pages/admin/UploadCenterPage.vue`、`cv-engine/frontend/src/pages/admin/AdminLoginPage.vue`
- **要求**：
  - `/admin/login` 登录成功默认进入 `/admin/upload`（不再进旧知识页）；
  - 检索结果卡片中，已入库的 18 本育儿书正确显示绿色「已发布 / 白名单内」徽标；
  - 音视频上传完成后，右侧清晰展示 **真实转写字数、真实中文逐字稿与结构化要点预览（非 mock）** + 原视频/音频播放器 + 一键页内 OpenViking 试搜命中！

### M-FE-E2E：全模块 Playwright 回归 + 6 张全套高清截图
- 新增 `cv-engine/frontend/e2e/wave10-full-modules.spec.ts`，覆盖并截取 6 张高清图落盘 `docs/reports/screenshots/`：
  1. `w10_home_and_header.png`（含全新 `ParentHeader` + 首页直达提问框）
  2. `w10_video_course_library.png`（新版大屏播放器 + 封面图课程卡片网格）
  3. `w10_voice_realtime_polished.png`（精修实时语音页：无红框、无截断、无空泡、清晰字幕开关）
  4. `w10_avatar_call_cream.png`（全新奶油绿 `ParentAvatarCallPage` 面对面数字人通话页 + 计时栏 + 工具箱抽屉）
  5. `w10_admin_upload_real_asr.png`（新版后台上传中心：真实转写稿 + OpenViking `viking://` 命中）
  6. `w10_mobile_375_full.png`（375px 手机端首页与视频库）
- 门禁：`npm run build` 0 错 + `npx playwright test` 全绿（0 failed），提交并回报 commit SHA。

---

## 四、轨 3：派给 `3: ops`（独立 `cc-d` 运维验收 Agent · Zero-Mock 生产端到端真校验 + 上线 + 飞书归档）

> `0: main` 合并 `worker-be` 与 `worker-fe` 至 `main` 后，将本轨完整派发给 `3: ops`：

1. **编写并固化 Zero-Mock 生产端到端自校验脚本 `scripts/e2e_prod_verify.py`**：
   - 直接对着真实线上域名 `https://call-minna.hehaizhao.site`（零 Mock！）自动执行 **6 大模块真校验**，任何一项失败返回非零退出码：
     - **Check 1（登录注册 & 账号中心）**：注册随机测试手机号（不带 `+86`）→ 同意声明 → `GET /auth/me` 校验 1200s → 改密 → 退出重登；同时校验 4 组默认号（`parent/vip/admin/reviewer`）全通；
     - **Check 2（看视频与富媒体）**：`GET /catalog/home` 校验 16+ 条视频、4+ 条音频、4+ 套工具箱 PDF + 封面图全部 HTTP 200/206，且每条 MP4 `ffprobe` 校验 **包含真实音频流且时长 ≥ 10 秒**（彻底杜绝 4 秒无声彩条！）；
     - **Check 3（免费语音实时闭环）**：真实中文语音音频 → 旧 L2 语音回合接口（已于 Phase 3.1 下线）→ 断言 `transcript` 含真实中文识别字（非空、非 mock）、`reply_text` 非空、`audio_base64` 为有效音频、`remaining_seconds` 扣费恒 = `0`；
     - **Check 4（数字人建房与页面可达）**：校验 `/parent/avatar-call/test` 静态路由 200、真实创建百度曦灵房间返回 `baidu_xiling.iframe_url` 并立即释放房间；
     - **Check 5（后台音视频真转写 + OpenViking 入库零 Mock 闭环）**：用 `admin` 上传一份真实带清晰中文育儿口播的 `.mp3` 与 `.mp4`（`auto_publish=true`）→ **硬断言 `transcribe_degraded == False`、`transcribe_backend == "dashscope"`、`ov_mode == "selfhosted"`、`ov_resource_uri.startswith("viking://")`** → 调用 `POST /admin/knowledge/test-search` 断言命中刚传的音频/视频真实语义片段 → 清理测试探针资源（使用新 WebDAV 删除验证 204）；
     - **Check 6（全栈体检与 4C4G 内存）**：远端 `health_watchdog.sh --json` 12/12 PASS + `./scripts/swarm_ctl.sh --cloud status` 在线且 `available > 1.2Gi`。
2. **执行线上发布与重跑真媒体种子**：
   - 执行 `MINNA_SERVER_IP=134.175.154.244 ./deploy/deploy_tencent_full.sh --yes` 正式发版；
   - 在腾讯云生产环境运行新版 `seed_rich_media.py`（注入 `MINNA_STORE_BACKEND=postgres` 与 `MINIMAX_API_KEY`），把 16 条真实带周博士人声讲解的育儿微课 MP4 + 封面图落盘到生产；
   - 运行 `python3 scripts/e2e_prod_verify.py` 拿到 **6/6 PASS（0 Mock, 0 FAIL）** 的真实校验报告！
3. **更新验收台账与飞书图文汇报**：
   - 根据实测结果更新 [docs/07_验收对照表.md](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/docs/07_验收对照表.md) 中已通过的 `ACC-*` 项状态并提交推送 `origin/main`；
   - 用 `lark-cli` 将 Wave 10 完整成果、Zero-Mock 6/6 真校验结果表、以及 6 张新版高清截图写入 `https://zhihui-ai.feishu.cn/wiki/L9vDwRFkOikj31kVe1IcgpK5nwf?from=from_parent_docx`；
   - 清理全部临时文件与测试进程。
