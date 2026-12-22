# REQ：语音主干（voice-trunk）

来源：specs/17（Wave12 LiveKit 三语语音）、cv-engine/AGENTS.md、清理 spec（C1–C4、C7）。

| # | 需求 | 出处 |
|---|---|---|
| VT-1 | 唯一链路：浏览器 → LiveKit 房间 → voice-agent（ASR→brain→TTS）→ 百度曦灵 H5 数字人。引擎只建房间 + WS 中继 + 健康检查 | 清理 spec C2/C3 |
| VT-2 | 会话模式只接受 `standard`；媒体传输只接受 `livekit`（`direct` 及 omni 退役） | 清理 C1 `[测试:TestNormalizeStreamingModeTable]` |
| VT-3 | 三语路由：粤=`minna_yue_clone01`，中/英=`minna_cn_clone03`；语速固定 1.0 | specs/17 |
| VT-4 | 无损 PCM 中继：voice-agent 经 `/ws/chat` 以 `baidu_xiling_audio` 事件转发 MiniMax 16k PCM16（红线：`send_baidu_xiling_audio` + 队列 1024 + `is_final:true`） | cv-engine/AGENTS.md 红线 |
| VT-5 | 红线：`client_media_ready` 早于 agent 连接时必须排队重放（`AgentHub.EnqueueOrSend` + pending） | 清理 C2 `[测试:TestAgentHubEnqueueOrSendReplaysOnRegister]` |
| VT-6 | 欢迎词由 voice-agent 开场播报；页面不再有「欢迎词播放中」状态（2026 清理 C6 删除） | 清理 C6 |
| VT-7 | 百度会话响应携带 `baidu_xiling` 配置 + 形象 `preview_video_url` 作为待机视频 | 清理 C4 `[测试:TestCreateSessionBaiduCharacterReturnsH5AudioConfig]` |
| VT-8 | 推理进程只作为 gRPC 健康检查壳；不再新增插件 | 清理 C7 |
