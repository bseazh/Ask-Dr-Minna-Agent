# 跨服务契约总表

全部由 `tests/contract/`（pytest，秒级）钉住；任何一侧改字面量会立刻红。红线条目加粗。

| 契约 | 两侧 | 内容 | 钉住 |
|---|---|---|---|
| **WS 中继（红线）** | 浏览器↔引擎↔voice-agent | 浏览器发 `text_input / interrupt / client_media_ready / ledger_pause / ledger_resume`；引擎 `handleWebSocket` 仅这 5 类转发；agent 全部消费；agent 发 `transcript / avatar_status / error / baidu_xiling_audio / kb_status / citations`（浏览器端 llm_token/assistant_message 为容忍的历史路径） | `test_ws_message_contract.py` |
| **client_media_ready 排队（红线）** | 引擎内部 | 早到信号经 `AgentHub.EnqueueOrSend` 入 `pending`，agent 注册时重放；绝不丢弃 | 同上 + `TestAgentHubEnqueueOrSendReplaysOnRegister` |
| **账本钩子** | voice-agent↔minna-core | `POST /api/v1/internal/sessions/{id}/{first-utterance|pause|resume|tick|finish}`，头 `X-Internal-Token`；引擎侧 `/ws/agent` 入口有 `MINNA_INTERNAL_TOKEN` 门 | `test_ledger_contract.py` |
| **引擎 REST** | 前端↔引擎 | 前端 4 个调用（建/删会话、消息、角色列表）⊆ 引擎注册路由；引擎只接受 standard+livekit | `test_rest_contract.py` + `TestNormalizeStreamingModeTable` |
| **业务 API 契约快照** | 前端/后端↔文档 | `docs/api/openapi.json` 必须等于当前 `minna.api.app`（`export_openapi.py --check`） | `test_rest_contract.py` |
| **协议生成物** | 引擎↔推理壳 | `make proto` 重跑后 `server/internal/pb` 与 `inference/generated` 零漂移（generated 不入库，快照在 proto/） | `make proto`（CI job） |
| **lossless PCM（红线）** | voice-agent↔浏览器 | `send_baidu_xiling_audio` + 队列 1024 + `is_final:true`；16k 单声道 PCM16 base64 | voice-agent 测试 + useChat 单测 |
