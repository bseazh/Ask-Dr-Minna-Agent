# Spec：全库清理 Phase 2（codebase-cleanup-20261222）

- 状态：**accepted（2026-12-22 用户签核，Q1–Q3 已裁决，见第 9 节）**
- 上游：[intent.md](./intent.md)
- 执行计划：[docs/plans/codebase-cleanup-20261222/plan.md](../../docs/plans/codebase-cleanup-20261222/plan.md)
- 执行会话：另一个 cheaper 模型（glm-5.3-flash），按 plan.md 机械执行，遇断言失败即停。

## 1. 问题重述

线上只有一条语音链路在跑：浏览器 → LiveKit 房间 → voice-agent（brain + MiniMax 克隆音色）→ 百度曦灵 H5 数字人。引擎里为已退役的 omni 实时管道 / Direct WebRTC / 本地形象推理 / RAG / 任务队列 / 录制服务的约 2.4 万行 Go、230 个 Python 文件、前端一半分支还在，配置模板和文档还在描述它们。Phase 1 审计（2026-12-22）已逐条列出；本 spec 把「删什么、留什么、怎么验证」定死。

## 2. 需求（必做）

- **A** 删除全部 deadcode 不可达的引擎代码，`deadcode` 工具输出清零（唯一例外见 D-2）。
- **B** Python 侧删除 models/ 与退役插件/脚本/模板后，框架测试保持 95 passed / 2 skipped / 0 failed。
- **C** 前端只保留语音主干需要的路径，`vue-tsc` 0 错误、`vite build` 通过。
- **D** deploy/模板/闸测试同步收敛，`run_domain_tests.sh all` 的 scripts 闸（30 条）全绿。
- **E** 文档批次可 grep 验证：`3546221` 活文档清零、根 AGENTS.md「待清理清单」删除、文件地图与现状一致。
- **F** 全程红线不碰（intent 红线清单逐字有效）。

## 3. 当前基线（已验证的事实）

- 基线 commit：main `8b92179`，工作区干净。
- 生产事实：所有会话都是 livekit + standard；网关只放行 `sessions*`、`characters*`、`health`、`/rt/*`、`/ws/chat/*`；`MINNA_VOICE_TEST=true` 由 `minna_run.py:70` 设置（线上 systemd 同样走 minna_run.py），推理服务只注册 `llm.openai` + `tts.qwen` 且只有健康检查被调用。
- 目标状态已在 /tmp 模拟中**全量验证**（详见 plan.md「已验证的目标状态」节）：Go build/vet/7 包测试/deadcode(仅 1 项预期保留)/gofmt/U1000 全绿；Python 95/2/0；前端 vue-tsc 0 + build 通过；minna-core 闸脚本测试 30/30。
- 数字：引擎 Go 37,345 → 13,171 行；70 个引擎文件 + 3 个 stub 模块删除；Python 删 230 个跟踪文件（models/ 176 个）；前端改 7 个文件、删 package-lock.json；`deploy/tencent-voice.yaml` 79 → 37 行。

## 4. 设计（C 组决定，已定案）

### C1 · 会话模式收敛为 standard-only
`normalizeStreamingMode(mode)`：`""`/`"livekit"` → `"livekit"`，其余（含 `"direct"`）400。`handleCreateSession`：`mode != "standard"` 一律 400 `"only the standard pipeline mode is supported"`（取代 `MINNA_VOICE_TEST` 门，该门删除——生产实际由 minna_run.py 设 true，掩盖了真实的模式收敛）。`ModeOmni` 常量保留（注释标明 retired，`voice_llm` 别名仍指向它）。

### C2 · 引擎 WS 只做中继
`handleWebSocket` 仅保留 4 类：`text_input`/`interrupt` → 转发 voice-agent；`client_media_ready` → `EnqueueOrSend`（**红线：排队重放保留**）；`ledger_pause/ledger_resume` → 转发。signaling/visual 分支删除。`handleSendMessage`：无 voice-agent 时 503 `"voice agent not connected"`（引擎文本管道退役，HTTP 兜底改为如实报错）。

### C3 · 编排器只剩会话生命周期
`orchestrator.go` 重写为 119 行：`New(inference, wsHub, sessionMgr, pipelineCfg...)`、`AvatarIdleStrategy`、`AvatarEnabled`、`HealthCheck`、`SetupSession`（只建 LiveKit 房间 + metadata `{session_id, language}` + `SetState(StateConnected)`）、`TeardownSession`、`TeardownEndedSession`、`teardownSessionResources`（= `wsHub.CloseSession` + `StateClosed`；LiveKit 房间靠空房自清）。pipeline/peer/recorder/静默形象全部消失。`OnSessionCreated` 计费 admit 钩子随之退役（voice-agent 拥有账本生命周期）。

### C4 · 百度会话响应形状（红线区）保持并简化
`baidu_xiling` 配置块不变；`idle_video_url(s)` 改为固定取形象 `preview_video_url`（原来来自实时形象运行时的缓存分辨率目录，该运行时已删）；`idle_image_url` 逻辑不变。本地形象会话只回 `idle_image_url`（不再有 idle 视频/后台生成）。`visual_input` 字段与类型删除；`audio_input` 保留。**身份链（FR-005 verifyParentIdentity + SetMinnaCoreIdentity）原样保留**，`MinnaCoreIdentityFor` 唯一保留为 FR-005 契约测试的读取器（deadcode 唯一预期项）。

### C5 · API 路由收敛
删除 21 条路由（components、tasks ×5、internal/tasks ×2、internal knowledge、characters/test-voice、knowledge ×4、idle-videos ×2、settings ×3、config ×3、conversations/messages）。保留：health、baidu-xiling/figures、sessions ×4、`/ws/chat`、`/ws/agent`、characters CRUD + avatar/images + offline-videos ×5 + offline-video-tts、`avatars/{filename}`。offline-video 创建对非百度形象直接 400（本地形象管道退役）。`parsePositiveInt` 从删除的 tasks.go 搬进 offline_videos.go。

### C6 · 前端目标文件（7 个，全文见 attachments/frontend/）
`useChat.ts`（839→323：只处理 transcript/llm_token/assistant_message/kb_status/citations/avatar_warning/error/baidu_xiling_audio/avatar_status；删任务时间线、turn_seq、历史加载、信令、idle 视频、minna_tts_audio/anam_audio）；`services/api.ts`（483→109：只剩 createSession/deleteSession/sendMessage/getCharacters）；`types/index.ts`（645→69）；`utils/sessionLaunchState.ts`（192→129：删 query 构造、anam/idle_video/visual_input）；`useLiveKitVoice.ts`（删 `remoteAudioTrack` ref/导出；anam 过滤改 `!== 'baidu_xiling'`）；`ParentAvatarCallPage.vue`（1447 行：删 loadHistory/characterId/micReady/greetingSeen+watch/welcome 状态与三语 welcome 文案键、client_media_ready 注释改写——信号语义不变，仍发）；`i18n/messages.ts`（删 `statusWelcome`/`welcomeNote` ×3 语言）。**三语选择按钮、单房间复用、挂断小结等红线 UI 不动。**

### C7 · Python/inference 退化为健康检查壳
删 `models/`、`inference/pi_bridge/`、`inference/rag/`、`rag_service.py`（+ server.py 反注册）、voice_llm 6 插件 + persona/、avatar 3 插件、whisper/qwen_tts/litellm 插件、对应 14 个测试、`tests/integration/`、`infra/Dockerfile.*` + docker-compose、根 package*.json、上游脚本 4 个（inference.sh/inference_multi_gpu.sh/persona_subagent_e2e_verify.sh/start_services.sh）+ 3 个 chain/voice_chain 连通性脚本 + requirements-minna-avatar.txt；`minna_run.py` 删 `MINNA_FLOWACT_TAP`（tap 随 minna_audio.go 退役）。模板收敛：`infra/config/` 只留 cyberverse.yaml/minna-voice.yaml/env/llm_models/{openai,qwen}.yaml；`pyproject.toml` extras 删 litellm/rag/milvus/flash_head/live_act/asr。`e2e_livekit_voice_verify.py` 等 4 个 wave 验收脚本与 MiniMax/ov_cloud 工具**保留**（minna-core 闸测试仍引用 e2e_wave15）。

### C8 · 闸测试同步（唯一的 minna-core 改动）
`test_phase3_cleanup_baseline.py`：路由清单去掉 `GET /api/v1/sessions/{id}/tasks`、加入 `GET /ws/chat/{id}` + `GET /ws/agent/{id}`；deploy 断言从「必须含 whisper/qwen 默认」翻转为「必须不含 retired 键（whisper/qwen 插件、turn_password、recording:）」。`test_phase2_release_checks.py` 不改（引用的 e2e_wave15 脚本保留）。

### C9 · 配置收敛
`deploy/tencent-voice.yaml` 79→37 行（删 asr/tts/warmup/pipeline 直连键/recording，`avatar.enabled: false`）。引擎 `config.go` 309→192 行：PipelineConfig 锁死 standard+livekit（yaml 键忽略），RAG/VisualInput/TURN/ICE/Recording 字段与默认值删除。`infra/config/cyberverse.yaml`/`minna-voice.yaml`/`env` 同步瘦身。Makefile 删 conda 变量、docker、test-integration、inference 目标（build-go 变纯 Go，不再需要 opus/soxr）。`go.mod`：media-sdk/opus/sqlite 退出直接依赖，pion 系降为间接（livekit SDK 仍需）。

### C10 · 文档批次（D 组，grep 可验收）
D1 全库活文档（排除 archive/history/reports/plans/specs/devpack）`3546221`→`4016640`、「怡宁形象」措辞→「Minna 形象（figure 4016640）」；D2 根 README/AGENTS.md/cv-engine/AGENTS.md 改写为现状真话（AGENTS.md 删 L45 待清理清单、推理约定改 voice-agent 口径；cv-engine/AGENTS.md 重写文件索引 + 删 74-239 通用说教块）；D3 docs/08 过时测试页表、docs/13 文件地图、docs/00 现状、specs 05/08/09 加「已过时」头注；D4 归档移动（specs 10–16、devpack/、cv-engine/docs/、docs/refactor-plan.md、docs/refactor-spec.md、cv-engine/README 4 语言版 → archive/ 对应类目）+ archive/index.md 与 docs/README.md 编号说明同步；验收 = `python3 scripts/check_docs_index.py` 绿 + `grep -r 3546221`（活文档）= 0。

## 5. 政策落点（AGENTS.md 红线逐条对照）

- 问答必经大脑：不动 brain；引擎文本管道退役后，无 agent 即 503，不存在绕过大脑的新通道。
- 日志不落正文：新代码只有 `log.Printf` 房间号/语言/错误，无对话内容。
- 引擎不写业务：编排器删剩的恰是传输层。
- 生产 `MINNA_PERSISTENCE_DISABLED`：引擎侧对话历史读写已随 C3/C7 消失，该环境变量约定改为「历史性」并从 AGENTS.md 现行约定中移除（历史行为见 git tag）。
- 凭据不入库：本批不新增任何密钥；模板 env 只有占位符。
- 替换路径必须写下线清单：plan.md 每批带「下线了什么」。

## 6. Flagged concerns（需要签核人知情的 4 条）

| # | 事项 | 说明 | 建议 |
|---|------|------|------|
| F-1 | **`/rt/*` 网关路由疑为死路由** | 仓库 Caddy 只放行 6 类路径，线上多一条 LiveKit `/rt/*`；本批不动 Caddy。 | 部署前在服务器 diff 线上文件后另案决定 |
| F-2 | **prep 页直付不计量疑缺陷未修** | Phase 1 发现 prep 页可绕过 admit 直接开引擎会话（读代码推出未验证）。本批只删引擎入口的计费钩子残留，不修页面。 | 单独开 intent 修复，不混入清理 |
| F-3 | **`MINNA_VOICE_TEST` 门删除** | 该门曾是测试工作区闸；生产由 minna_run.py 设 true。删除后 omni/voice_llm 无条件 400，行为更严而非更松。 | 按本 spec 执行 |
| F-4 | **engine 建会话不再读历史/写历史** | D-5 决策落地：`PersistSessionConversation`/`HydrateVoiceDialogContext`/`LoadRecentMessages` 全删。上次通话原话按角色串家长的风险随之消失。 | 按本 spec 执行 |

## 7. 验收标准（全量闸门，执行会话逐条跑）

1. `cd cv-engine/server && go build ./... && go vet ./... && go test ./internal/... ./cmd/...`：0 失败。
2. `go run golang.org/x/tools/cmd/deadcode@latest ./...`：仅 `internal/orchestrator/minna_core_identity.go` 一行。
3. `gofmt -l ./cmd ./internal`：空；`staticcheck -checks U1000`：空。
4. `cd cv-engine && make build-go`：成功，产物 <40MB，无需 conda 库。
5. `cd cv-engine && .venv/bin/python -m pytest tests/unit -q`：95 passed / 2 skipped。
6. `cd cv-engine/frontend && npm run type-check && npm run build`：0 错误。
7. `cd minna-core && ./scripts/run_domain_tests.sh all`：全绿（重点 scripts 闸 30 条）。
8. `python3 scripts/check_docs_index.py`：0 missing / 0 broken；活文档 `grep -r 3546221` = 0。
9. `git status` 只含本批预期文件；红线目录零 diff（`git diff --stat -- 000-Assets private-workspace cv-engine/voice-agent minna-core/minna` 为空，除 C8 两个测试文件）。

## 8. 两分钟评审

- 删的是「线上唯一链路用不到的一切」，留的是这条链路的每一行（voice-agent、ws_bridge、agent_hub 排队重放、百度会话配置、三语路由）。
- 引擎从「六条管道的博物馆」变成「房间 + 中继 + 健康检查」；inference 进程暂时保留为健康壳，后续再整体退役（另案）。
- 文档只说真话：说了很久的「待清理」这次真的清完。
- 风险最大的一刀是 C2/C7（引擎不再自己接文本兜底、inference 只剩健康检查）——两者在生产均无调用方（Phase 1 grep + deadcode 双重验证）。

## 9. Open questions → 已裁决（2026-12-22 用户）

- Q1：F-2（prep 页计费疑缺陷）→ **单独开 intent 修**，不混入本清理批（plan 第 6 节 Out of scope 维持）。
- Q2：D4 归档移动 → **本批做，做好对应文档迁移，用 docs 索引校验兜底**（plan B5 第 6–7 步即此）。
- Q3：`e2e_wave15/16`、`e2e_livekit_voice_verify.py`、`e2e_openviking_chat_verify.py` 等 wave 验收脚本 → **里程碑收尾时清理**（本批保留，plan 第 6 节维持）。
