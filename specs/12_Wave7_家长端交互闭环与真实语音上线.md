# Spec 12：Wave 7 家长端原型交互闭环修复 + 真实语音接入 + PR #26 合并与腾讯云上线

> 适用对象：`ssh haizhao` 上 `tmux` 会话 `minna-swarm`（`0: main` + `1: worker-be` + `2: worker-fe` + `3: ops`）。
> 目标分支：`feat/swarm-full-skeleton` → 验收全绿后合并 **PR #26** 至 `main` → 执行腾讯云生产部署上线。
> **强制汇报飞书文档（做完必须写入）**：`https://zhihui-ai.feishu.cn/wiki/L9vDwRFkOikj31kVe1IcgpK5nwf?from=from_parent_docx`

---

## 一、双轨并行施工拆分

### 轨 1：派给 `worker-fe`（对照 `User_requirements` 修复家长端 6 处路由与可点击交互）

参考原型决策：`000-Assets/User_requirements/02_HANDOFF/Confirmed-decisions-exact.md` 与 `Agent-handoff.md`。

#### 1.1 根路径 `/` 与登录后默认落点修正
- **涉及文件**：
  - `cv-engine/frontend/src/router/index.ts`（L24–L28）
  - `cv-engine/frontend/src/pages/parent/LoginPage.vue`（L86）
  - `cv-engine/frontend/src/pages/parent/ConsentPage.vue`（L48）
- **要求**：
  1. `path: '/'` 重定向到 `/parent`（原 `LandingPage.vue` CyberVerse 页面移至 `/cyberverse` 保留，家长打开根域名绝不能看到 CyberVerse）。
  2. `LoginPage.vue` 登录成功且无需同意时，默认跳转 `redirect || '/parent'`（不再默认跳 `/parent/chat`）。
  3. `ConsentPage.vue` 同意免责声明后，默认跳转 `redirect || '/parent'`（不再默认跳 `/parent/chat`）。

#### 1.2 家长首页 `HomePage.vue` 入口补全与 2 处 UI 精修
- **涉及文件**：`cv-engine/frontend/src/pages/parent/HomePage.vue`
- **要求**：
  1. **修复「和 Dr Minna 聊聊」主按钮路由（L103–L105）**：
     - 当月面对面余额 `> 0` 时，点击「和 Dr Minna 聊聊」进入 `/parent/call-prep`（L3 面对面数字人准备页）；
     - 余额 `= 0` 时，进入 `/parent/voice`（L2 免费语音聊）；
     - 同时在 Hero 区下方提供明确的次级入口按钮：**「免费语音聊聊」**（`/parent/voice`）和 **「文字聊聊」**（`/parent/chat`）。
  2. **补齐孤立页面的首页入口**：
     - 在首页底部导航栏 `.footer-nav`（或顶部栏）补充可点击入口：**「分钟账单」**（`/parent/billing`）与 **「紧急求助」**（`/parent/emergency`），确保家长端所有页面均可从首页触达、零孤岛。
  3. **修复 8 个视频分类图标（L46–L56）**：
     - `CATEGORY_ICONS` 的 key 必须与后端 `minna-core/minna/domains/catalog/service.py`（L35–L44）的 `VIDEO_CATEGORY_ORDER` 精确对齐：
       `emotion_behavior`、`adhd_attention`、`autism_spectrum`、`learning_difficulty`、`screens_games`、`family_relation`、`school_issues`、`adolescence`；
     - 8 个分类各配独立语义的线性 SVG 图标，彻底消灭后 7 个重复空心圆 `○`。
  4. **修复 375px 下主按钮折行（L389–L399）**：
     - `.talk-button` 增加 `white-space: nowrap` 并微调字号/左右 padding，确保 375px 下「和 Dr Minna 聊聊」单行居中不折行。

#### 1.3 视频库与音频页对齐原型 P1（选即播 + 播完引导）
- **涉及文件**：
  - `cv-engine/frontend/src/pages/parent/LibraryPage.vue`
  - `cv-engine/frontend/src/pages/parent/AudioPage.vue`
- **要求**：
  1. **视频库 `LibraryPage.vue`**：
     - 选中视频标题后 `<video>` 加 `autoplay`，并在 `playerUrl` 就绪后调用 `videoEl.play().catch(() => {})`（原型 P1：选标题立即播放）；
     - 监听 `@ended`：视频播放完毕后展示 Dr Minna 定稿引导卡片：
       - 话术：「看完这段视频，你有什么想聊的吗？如果你愿意，我们可以聊聊。你也可以再看看这个主题的其他视频。」
       - 3 个按钮：**「看同类其他视频」**、**「和 Dr Minna 聊聊」**（跳转 `/parent/call-prep`）、**「返回首页」**（`/parent`）。
  2. **给疲惫的你 `AudioPage.vue`**：
     - `onMounted` 加载完列表后读取 `route.query.item`，命中则自动调用 `listen(target)` 展开并尝试自动起播（修复首页点「听一听」带 `?item=` 进来未展开的问题）；
     - 监听 `<audio @ended>`：播完后展示 P1 引导卡片，提供 **「听另一段录音」**、**「和 Dr Minna 聊聊」** 与 **「返回首页」** 按钮。

#### 1.4 对话结束串联「行动计划保存」（P0 红线）与工具箱返回联动
- **涉及文件**：
  - `cv-engine/frontend/src/pages/parent/VoiceSessionPage.vue`（L244–L257）
  - `cv-engine/frontend/src/pages/parent/ToolboxPage.vue`
  - `cv-engine/frontend/src/pages/SessionPage.vue`
- **要求**：
  1. `VoiceSessionPage.vue` 点击「结束对话」并调用 `finishSession` 后，跳转至 `/parent/call-summary?session_id=<id>&duration_seconds=<sec>`，让家长主动选择 opt-in（「记下来，下次接着聊」/「这次不保存」，默认不勾选）。
  2. 核对 `SessionPage.vue` 挂断 L3 通话后同样跳转 `/parent/call-summary?session_id=...&duration_seconds=...`。
  3. `ToolboxPage.vue` 支持 `?from=session&session_id=...` 参数：从通话进入时，顶部返回按钮文案显示「返回继续聊天」并跳回原会话，不丢失当前对话。

---

### 轨 2：派给 `worker-be` + `worker-fe`（L2 网页语音切真实周博士音色 & 微信兼容）

- **背景**：当前 `/parent/voice`（`VoiceSessionPage.vue`）使用浏览器原生 `Web Speech API + speechSynthesis` 机械音，微信内置浏览器大多不支持且不是周博士克隆音色（`minna_cn_clone02`）。
- **要求**：
  1. **后端（`worker-be`）**：在 `minna-core` 或 `cv-engine` 提供稳定的 L2 纯音频语音对话接口（录音上传/音频流 → 百炼 ASR → Brain `:18100` → MiniMax `minna_cn_clone02` 语速锁定 `1.0` 返回可播音频），严守全部红线：
     - 必须经 `minna/brain` 问答核心，严禁绕过直连大模型；
     - 日志零原文；
     - L2 语音会话 `minute_ledger` 扣减恒为 `0`；
     - 若外部 ASR/TTS 凭据缺失时保留本地兜底不阻断单测。
  2. **前端（`worker-fe`）**：
     - `VoiceSessionPage.vue` 优先采用 `MediaRecorder` 录音 + 后端 ASR/MiniMax 克隆音色播放（兼容 iOS Safari / Android Chrome / 微信内置浏览器），无后端音频时自动降级；
     - 保留：波形动效、字幕默认关闭 +「显示字幕」开关、文字输入 + 回复后「听一听」播报、拒麦时优雅降级打字。

---

## 二、全量验收门禁、PR #26 合并与腾讯云上线（`0: main` + `3: ops`）

1. **自动化门禁（0 FAIL）**：
   - `cd minna-core && .venv/bin/python -m pytest tests/ -q`（189+ passed，0 failed）；
   - `cd cv-engine/frontend && npm run build`（0 错）；
   - `cd cv-engine/frontend && npx playwright test`：补齐并跑通本轮 6 项交互回归（`/` 重定向、登录后进 `/parent`、8 分类图标全命中 + 主按钮单行、视频播完弹窗、音频 `?item=` 自动展开、语音结束跳 `/parent/call-summary` 且 opt-in 默认未勾选），截取 375px 新首页高清图落盘 `docs/reports/screenshots/w7_home_mobile_final.png`；
   - `./scripts/swarm_ctl.sh verify all` 全绿。
2. **推送并合并 PR #26 到 `main`**：
   - 合并 `worker-be` 与 `worker-fe` 改动到 `feat/swarm-full-skeleton`，push 更新 PR #26，确认检查通过后正式合并进 `main`。
3. **腾讯云上线部署与探活**：
   - 先预演 `./deploy/deploy_tencent_full.sh --dry-run`，再正式执行 `./deploy/deploy_tencent_full.sh --yes`（注意保留服务器 `/etc/minna/env` 中已开通的真实服务配置，严禁覆盖或把凭据写入 Git）；
   - 远端运行 `./deploy/health_watchdog.sh --json`，确认 **11/11 全部 PASS**，记录公网可访问 URL 与探活摘要。

---

## 三、强制要求：将完整成果写入指定飞书文档

**全部完成（或遇到任何需要人工配合的卡点）后，必须将本轮 Wave 7 完整成果写入以下飞书文档**：
- 目标文档：`https://zhihui-ai.feishu.cn/wiki/L9vDwRFkOikj31kVe1IcgpK5nwf?from=from_parent_docx`
- 写入方式：
  ```bash
  lark-cli docs +update --as user --doc "https://zhihui-ai.feishu.cn/wiki/L9vDwRFkOikj31kVe1IcgpK5nwf" --command append --doc-format markdown --content @./_phase_report.md
  rm -f ./_phase_report.md
  ```
- 汇报必须包含：
  1. 家长端 6 处原型交互修复明细 + 新版 375px 首页截图（`w7_home_mobile_final.png`）；
  2. L2 真实语音（百炼 ASR + Brain + MiniMax `minna_cn_clone02`）与 L3 数字人入口联通结果；
  3. 自动化测试数据（pytest 通过数、Playwright E2E 通过数、`verify all` 结果）；
  4. PR #26 合并到 `main` 的 commit SHA；
  5. 腾讯云部署与 `health_watchdog.sh` 11/11 探活结果（含公网访问地址与下一步真机验收清单）。
