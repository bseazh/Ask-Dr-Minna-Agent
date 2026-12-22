# 规格：语音主干（现状）

链路：浏览器 --LiveKit WS--> 房间 <--voice-agent(:8082, livekit-agents)；引擎(:18080) 建房间 + WS 中继；百度 H5 iframe 渲染，PCM 由 useChat 回喂。

## 会话创建（引擎 POST /api/v1/sessions）
- 请求：`character_id`、`mode:"standard"`（唯一）、`streaming_mode:"livekit"`（唯一）、`language`（zh-CN/yue/en）、`avatar_enabled`、`speaking_style`、`speech_rate`、`conversation_id`、可选 parent 身份（FR-005：Bearer token 服务端验证，请求体身份字段不被信任）。
- 响应：`session_id / mode / streaming_mode / audio_input / baidu_xiling{iframe_url,origin,figure_id,width,height,audio_sample_rate,audio_max_pcm_bytes} / livekit_url / livekit_token / idle_video_url(s=形象 preview) / idle_image_url / warnings`。
- 百度形象必须配 `figure_id`；无 H5 凭据 → 503（`TestCreateSessionBaiduCharacterRequiresH5Credentials`）。

## WS /ws/chat/{id}（中继 + 事件）
见 `cross-service-contracts.md`。页面挂断/卸载调 `DELETE /sessions/{id}`（404 容忍）。

## voice-agent（生产识别+合成）
- ASR：`qwen_streaming_stt`（DashScope 流式，VAD-end flush，静默边界 1200ms，打断止损 ≤500ms）。
- LLM：brain `/v1/chat/completions`，头 `X-Minna-Language`。
- TTS：MiniMax `t2a_v2_bidi`，speech-2.8-hd，双克隆音色按语言路由，语速 1.0。
- 账本：`ledger_client`（见账本契约）。

## 配置真源
`deploy/tencent-voice.yaml`（服务器 systemd `MINNA_CONFIG_SOURCE`）；本机 `scripts/minna_run.py start` 拉起 brain/inference/engine/前端。
