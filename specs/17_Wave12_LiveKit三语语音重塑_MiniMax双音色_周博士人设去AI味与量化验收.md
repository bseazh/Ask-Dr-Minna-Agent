# Spec 17 (Wave 12)：LiveKit 三语语音对话重塑、MiniMax 双克隆音色、周博士人设去 AI 味与量化验收

> **状态**：已与产品负责人通过 `/grill-me` 全部 5 项决策对齐（2026-12-03）
> **调度模式**：`haizhao` 4-Agent Swarm（`0:main` 纯统筹，并行派发 `1:worker-be` / `2:worker-fe` / `3:ops`）
> **部署目标**：腾讯云生产 `134.175.154.244`（`https://call-minna.hehaizhao.site`）

---

## 一、核心目标与五大硬决策（已锁定）

1. **MiniMax 双克隆音色 + 全站新 Key 统一生效**：
   - 新 `MINIMAX_API_KEY` 已写入腾讯云 `/home/ubuntu/Project/Ask-Dr-Minna-Agent-private/minimax.env` 与 `/etc/minna/env`（严禁入 Git、严禁打印密钥）。
   - **音色映射（全站 L2 语音、L3 数字人、后端 TTS 统一生效）**：
     - 普通话 (`zh-CN`) & 英语 (`en`) → `minna_cn_clone03`（`speed=1.0`, `model=speech-2.8-hd`, `transport=bidi`）
     - 粤语 (`yue`) → `minna_yue_clone01`（`speed=1.0`, `model=speech-2.8-hd`, `transport=bidi`）
   - 废除旧音色 `minna_cn_clone02` 的所有硬编码残留。
2. **彻底废除旧语音链路与机械音，唯一走 LiveKit**：
   - 腾讯云 `livekit-server` 已在 `127.0.0.1:7880` 运行；`/etc/caddy/Caddyfile` 已为 `call-minna.hehaizhao.site` 开启 `handle_path /livekit/* -> 127.0.0.1:7880`；凭据已写入 `/home/ubuntu/Project/Ask-Dr-Minna-Agent-private/livekit.env`（`LIVEKIT_URL=ws://127.0.0.1:7880`、`LIVEKIT_PUBLIC_URL=wss://call-minna.hehaizhao.site/livekit`、`LIVEKIT_API_KEY`、`LIVEKIT_API_SECRET`）。
   - `/parent/voice` **彻底删除**浏览器 `Web Speech API` (`SpeechRecognition` / `speechSynthesis`) 机械音兜底以及旧裸 WebRTC / REST 录音直传，唯一通过 `livekit-client` 接入 LiveKit 房间（`cv-engine` Go LiveKit Bot + Qwen 流式 ASR + Brain 流式 + MiniMax Bidi WS TTS）。
   - 任何链路异常时展示清晰温和的重试错误卡片，**绝不静默降级为浏览器机械音**。
3. **三语设置（普通话 / 粵語 / English）：通话前切换，通话中锁定**：
   - `/parent/voice`（及 `/parent/chat`、`/parent/avatar` 通话前）提供三语选择器：`普通话` (`zh-CN`) / `粵語` (`yue`) / `English` (`en`)。
   - 进入语音通话后，三语选择器**严格锁定禁用**（显示锁定态提示「通话中已锁定当前语言，结束通话后可切换」），不允许通话中切换。
   - `yue` 模式下 Brain **强制输出地道粤语口语字**（如 `唔使擔心`、`小朋友發脾氣嗰陣`、`我哋先唞啖氣陪住佢`、`佢`、`嘅`、`咗`、`點樣`），绝不用普通话书面语给粤语音色硬读。
4. **周博士专属内容加权 + 彻底去 AI 味 + 彻底零参考引用目录**：
   - OpenViking `:1933` 已入库周博士核心内容 `viking://resources/parenting-books/dr-minna-library-xian-lian-xin-zai-jiao-lu`（「先連心，再教路」，含大禹治水、孟母三迁、司马光砸缸与现代脑科学反应/调节思考系统）。
   - 检索时**优先加权置顶** `dr-minna-library-xian-lian-xin-zai-jiao-lu` 的命中片段，其余 17 本育儿书作为背景补充。
   - **彻底移除所有引用目录与 AI 腔**：
     - 绝对禁止输出 `(出处: ...)`、`viking://`、`【知识库参考】`、书名列表、Markdown 标记（`**`/`##`/`- `/`1. `）。
     - 绝对禁止说「作为AI」「作为人工智能」「根据知识库」「参考资料」「以下几点建议」「第1点/第2点」「希望这能帮到你」「综上所述」。
     - 采用**真人育儿顾问通话结构**：① 一句话温和接住家长情绪（共情）→ ② 用日常口语给 1 个马上能做的小动作（自然化用周博士「先连心，再教路」理念，不背书名）→ ③ 结尾自然抛 1 句轻追问。
     - 单轮语音回复严格控制在 **60–110 汉字**（硬上限 ≤ 130 字；英文 35–65 words，硬上限 ≤ 75 words），首句短小（≤ 20 字）以拉低 TTS 首音延迟。
5. **流畅度参数与严格量化验收门禁（全部 PASS 才算交付）**：
   - VAD 静音切句：`vad_silence_duration_ms: 2500 -> 1200`（真人对话节奏）。
   - 首音播报延迟（TTFA）：LiveKit + MiniMax Bidi WS 实测 `≤ 2.0s`（P50 ≤ 1.5s）。
   - 打断停播延迟（Barge-in）：`≤ 500ms`（cancel LLM + 清 TTS 队列 + 清 LiveKit 播放缓冲）。
   - 三语 15 轮真实评测（普通话 5 + 粤语 5 + 英语 5）：0 引用泄露、0 AI 套话、0 Markdown、100% 粤语地道口语、100% 音色 ID 路由实证、前端 0 处 `speechSynthesis`/`SpeechRecognition` 残留。

---

## 二、后端任务清单（`1:worker-be`）

### BE-1：环境加载与 `tencent-voice.yaml` 调优
- [cv-engine/scripts/minna_run.py](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/cv-engine/scripts/minna_run.py)：增加加载 `PRIVATE / 'livekit.env'`（文件存在时注入 `LIVEKIT_URL`、`LIVEKIT_PUBLIC_URL`、`LIVEKIT_API_KEY`、`LIVEKIT_API_SECRET`）。
- [deploy/tencent-voice.yaml](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/deploy/tencent-voice.yaml)：
  - `livekit` 增加 `public_url: ${LIVEKIT_PUBLIC_URL}`；
  - `inference.asr.qwen.vad_silence_duration_ms: 1200`；
  - `inference.tts.default: minimax`，`inference.tts.minimax.voice: minna_cn_clone03`，`speech_rate: 1.0`，`transport: bidi`，`model: speech-2.8-hd`；
  - 保留 `max_concurrent: 8`。

### BE-2：`cv-engine` Go Server + Python Inference 支持按会话 LiveKit 模式与三语双音色路由
- [cv-engine/server/internal/config/config.go](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/cv-engine/server/internal/config/config.go)：`LiveKitConfig` 增加 `PublicURL string` (`yaml:"public_url"`), 兼容环境变量 `LIVEKIT_PUBLIC_URL`。
- [cv-engine/server/internal/api/handlers.go](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/cv-engine/server/internal/api/handlers.go)：
  - `CreateSessionRequest` 增加 `Language string` (`json:"language"`, 枚举 `zh-CN` | `yue` | `en`, 默认 `zh-CN`) 和 `StreamingMode string` (`json:"streaming_mode"`, 支持 `"livekit"` / `"direct"`，当 `audio_only=true` 且未显式指定时默认 `"livekit"`；`livekit` 模式下 Room 名称加前缀 `minna-voice-<sessionID>` 以防与同机其他项目冲突)。
  - 返回的 `resp.LiveKitURL` 优先取 `r.cfg.LiveKit.PublicURL`（若非空），否则回退 `r.cfg.LiveKit.URL`；而服务端 `RoomManager` & `Bot` 仍连内网 `r.cfg.LiveKit.URL` (`ws://127.0.0.1:7880`)。
  - 将 `language` 写入 `session` 元数据，并按规则计算 `tts_voice`：
    - `language == "yue"` → `minna_yue_clone01`
    - 其他 (`zh-CN` / `en`) → `minna_cn_clone03`
- [cv-engine/server/internal/orchestrator/orchestrator.go](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/cv-engine/server/internal/orchestrator/orchestrator.go)：
  - `SetupSession` 根据 session 级 `streamingMode`（`"livekit"` vs `"direct"`）选择创建 `livekit.Bot` 还是 `direct.Peer`（确保 L2 语音走 LiveKit，L3 百度数字人不受破坏）。
  - 调用 LLM（Brain `/v1/chat/completions`）时透传 `language`（通过请求头 `X-Minna-Language` 及 body 可选字段 / system context）；
  - 调用 gRPC TTS (`SynthesizeStream`) 时透传 `tts_voice`（`minna_cn_clone03` 或 `minna_yue_clone01`），保证 `minimax_tts_plugin.py` 按会话锁定音色。
  - 确认打断逻辑（`Interrupt` / 用户开口 VAD start）：立即 cancel LLM + 清空 TTS 队列 + 停止 LiveKit Bot 音频帧推送，确保停播延迟 ≤ 500ms。
- [cv-engine/inference/plugins/asr/qwen_asr_plugin.py](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/cv-engine/inference/plugins/asr/qwen_asr_plugin.py)：
  - 支持从会话配置读取 `language` 提示（`zh` / `yue` / `en`）及 `vad_silence_duration_ms=1200`，优化粤语与英文识别准确率。
- [cv-engine/inference/plugins/tts/minimax_tts_plugin.py](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/cv-engine/inference/plugins/tts/minimax_tts_plugin.py)：
  - 默认音色更新为 `minna_cn_clone03`；
  - 确认 `request_config.voice` 生效（`minna_yue_clone01` / `minna_cn_clone03`），并在安全日志中只记录 `voice_id` 与首块耗时 `first_chunk_ms`（零原文、零密钥）。
- [minna-core/minna/domains/voice/service.py](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/minna-core/minna/domains/voice/service.py) 及全仓库角色卡/默认配置：
  - 将 `minna_cn_clone02` 全部更新为 `minna_cn_clone03`（国/英）与 `minna_yue_clone01`（粤）。

### BE-3：周博士内容加权 + 去 AI 味 + 彻底零引用（`minna-core/minna/brain/`）
- [minna-core/minna/brain/app.py](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/minna-core/minna/brain/app.py) 与 [minna-core/minna/brain/prompts.py](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/minna-core/minna/brain/prompts.py)：
  1. **彻底移除引用目录**：
     - 删除 `KNOWLEDGE_INSTRUCTION` 中要求点出书名/出处的语句；
     - `_absorb()` 严禁在 chunk 中拼接 `(出处: viking://...)` 或任何 URI/文件名；
     - 输出清洗函数 `_sanitize_spoken_reply(text)`（同步与流式逐句均经过）：强力剥离任何残留 `viking://\S+`、`（出处[^）]*）`、`(出处[^)]*)`、`【[^】]*参考[^】]*】`、Markdown 符号（`**`、`__`、`##`、列表符号 `^\s*[-*•]\s+`、`^\s*\d+\.\s+`）。
  2. **周博士内容优先加权检索**：
     - `_selfhost_search()` 查询 OpenViking `:1933` 时扩大召回（`limit=10`），对 `uri` 包含 `dr-minna-library-xian-lian-xin-zai-jiao-lu` 的条目给予最高优先级（置顶前 2 条，再补 1 条其他育儿书高质量片段）；若首查未命中周博士目录，补充一次针对 `dr-minna-library-xian-lian-xin-zai-jiao-lu` 的限定检索并合并。
  3. **去 AI 味真人对话 System Prompt + 三语指令**：
     - 重写 `SYSTEM`：设定为「周敏博士（Dr. Minna）的线上育儿陪伴」；自然温暖、像老朋友语音聊天；严格遵循「先共情接住情绪 → 给 1 个具体好操作的小动作（自然融入『先连心，再教路』等周博士核心理念，不掉书袋不背书名）→ 结尾一句轻追问」。
     - 严格字数：语音/通用模式下中文 60–110 字（硬上限 130 字），英文 35–65 words，首句简短自然。
     - 严格禁用词黑名单：`作为AI`、`作为人工智能`、`根据知识库`、`参考资料`、`以下几点`、`第一、`、`第二、`、`综上所述`、`希望这能帮到你`、`viking://`、`出处`。
     - 读取 `X-Minna-Language` 或请求体 `language`（`zh-CN` | `yue` | `en`）：
       - `zh-CN`：自然温暖的普通话日常口语；
       - `yue`：强制地道港式/粤语日常口语字（如 `唔使擔心`、`小朋友發脾氣嗰陣`、`我哋先唞啖氣`、`佢`、`嘅`、`咗`、`點解`、`試下`），严禁输出普通话书面语；
       - `en`：warm, natural spoken English。
  4. **L1 文字对话 `/api/v1/chat/text` 同步透传 `language`**，使文字对话与语音对话保持同一去 AI 味与三语标准。

### BE-4：量化端到端验收脚本（`scripts/e2e_livekit_voice_verify.py`）
新建并跑通 `scripts/e2e_livekit_voice_verify.py`，支持针对生产 `https://call-minna.hehaizhao.site`（及本机 loopback）执行以下硬门禁：
1. **LiveKit 建房 & 鉴权校验**：调用 `POST /api/v1/sessions`（`audio_only=true`, `streaming_mode=livekit`, 分别测试 `zh-CN` / `yue` / `en`），校验返回 `streaming_mode == "livekit"`、`livekit_url == "wss://call-minna.hehaizhao.site/livekit"`、有效 JWT `livekit_token`（解析 room 名含 `minna-voice-`）、`tts_voice` 严格匹配（`zh-CN/en -> minna_cn_clone03`, `yue -> minna_yue_clone01`）。
2. **LiveKit + MiniMax Bidi WS 真实首音时延 & 打断测试**：验证 `minna_cn_clone03` 与 `minna_yue_clone01` 真实流式合成首块 `TTFA <= 2000ms`；通过 WS 触发打断并测量停播响应 `<= 500ms`。
3. **15 轮三语 Brain 真实问答评测（5 普通话 + 5 粤语 + 5 英语）**：
   - 每轮校验：0 处 `viking://`/引用/书名目录、0 处 AI 套话黑名单词、0 处 Markdown/编号清单；
   - 长度校验：zh-CN / yue `<= 130` 汉字（理想 50–120 字），en `<= 80` words；
   - 粤语地道度校验：5/5 轮必须命中粤语口语特征字（`嘅`/`咗`/`唔`/`佢`/`點`/`嗰`/`我哋`/`試下` 至少出现 2 个不同特征字）；
   - 周博士知识库加权校验：育儿冲突/情绪爆发场景检索日志实证命中 `dr-minna-library-xian-lian-xin-zai-jiao-lu`。
4. **单测**：补齐 Go `handlers_test.go` / `orchestrator` 路由单测与 Python `pytest`（Brain 去 AI 味、三语、加权检索、零引用清洗、音色映射）。

---

## 三、前端任务清单（`2:worker-fe`）

### FE-1：新建 `useLiveKitVoice.ts`，彻底替换旧语音链路
- 新建 [cv-engine/frontend/src/composables/useLiveKitVoice.ts](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/cv-engine/frontend/src/composables/useLiveKitVoice.ts)：
  - 使用 `livekit-client` (`Room`, `RoomEvent`, `Track`, `ConnectionState`) 连接 `livekit_url` (`wss://call-minna.hehaizhao.site/livekit`) 与 `livekit_token`；
  - 发布本地麦克风（开启 `echoCancellation: true, noiseSuppression: true, autoGainControl: true`）；
  - 订阅远端音频轨自动挂接到 `<audio autoplay playsinline>` 播放周博士 MiniMax 克隆音色（兼容 Safari / 移动端用户手势解锁 AudioContext）；
  - 通过 `/ws/chat/{sessionId}` 实时收发字幕（流式 ASR 识别气泡 + Dr Minna 回复气泡）、对话状态（`connecting` / `listening` / `thinking` / `speaking` / `error`）与打断事件；
  - 支持用户开口自然打断（LiveKit 全双工）及手动点击「打断/停播」按钮；
  - 结束通话时完整 `room.disconnect()` + `DELETE /api/v1/sessions/{id}` + `finishSession()`（L2 计费恒 0）。
- 改造 [cv-engine/frontend/src/pages/parent/VoiceSessionPage.vue](file:///Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/cv-engine/frontend/src/pages/parent/VoiceSessionPage.vue)：
  - **彻底删除**所有 `SpeechRecognition` / `webkitSpeechRecognition` / `window.speechSynthesis` 代码与旧 `useRealtimeVoice` 裸 WebRTC / REST 录音降级路径；
  - 连接失败/麦克风被拒/网络中断时，展示清晰温和的奶油绿重试卡片与操作指引，绝不降级浏览器机械音；
  - 零 Emoji（全用精致内联 SVG 图标）。

### FE-2：三语切换 UI（通话前可切，通话中严格锁定）
- 在 `VoiceSessionPage.vue` 顶部/准备区增加清晰的三语分段选择器：
  - `普通话`（`zh-CN`）
  - `粵語`（`yue`）
  - `English`（`en`）
- **状态规则**：
  - 未开始通话（idle / ended）：可自由点击切换，同步显示当前语音说明（无技术黑话，不暴露内部 voice_id）；
  - 通话进行中（connecting / connected / listening / speaking）：选择器切换为**锁定禁用态**（`disabled` + 精致锁头 SVG + 文案「通话中已锁定语言，结束通话后可切换」），点击无响应、绝不切换。
- 同步在 `TextChatPage.vue` 与 `ParentAvatarCallPage.vue`（通话前）透传所选 `language` 到后端 API。

### FE-3：前端验证
- `npm run type-check` & `npm run build` 0 错误；
- 静态红线检查：`grep -rn "speechSynthesis\|SpeechRecognition" cv-engine/frontend/src/pages/parent/VoiceSessionPage.vue cv-engine/frontend/src/composables/useLiveKitVoice.ts` 返回 0 行；
- 更新 Playwright E2E（`cv-engine/frontend/e2e/07-voice-page.spec.ts`）：校验三语切换器通话前可切、通话中严格锁定禁用、建会话请求携带 `streaming_mode: 'livekit'` 与正确 `language`。

---

## 四、运维部署与全链路验证清单（`3:ops`）

1. 在 `haizhao` 编译前端静态产物（`npm run build`）及 Linux amd64 Go 二进制 `cyberverse-server`（**严禁在 4C4G 腾讯云跑 `npm run build` 或全核 `go build`**）。
2. 部署到腾讯云 `134.175.154.244`：
   - 更新代码、前端 `/srv/minna-test`、`cyberverse-server` 二进制；
   - 按序重启 `minna-tencent@brain`、`minna-tencent@inference`、`minna-tencent@engine`、`minna-api`；
   - 核实 `livekit-server` (`:7880`)、Caddy (`/livekit/*`)、OpenViking (`:1933`) 与 4 个 Minna 服务全部 `active (running)`。
3. 在真实公网 `https://call-minna.hehaizhao.site` 跑完并留存实证输出：
   - `scripts/e2e_livekit_voice_verify.py`（全部 4 大项 PASS，附 15 轮三语问答样本摘要与时延 P50/P95）；
   - `scripts/e2e_prod_verify.py`（全站回归 PASS）；
   - `scripts/health_watchdog.sh`（12/12 PASS）；
   - Playwright 真流测试 PASS。
