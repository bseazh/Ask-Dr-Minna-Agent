# Minna Voice Agent (livekit-agents)

Python `livekit-agents` worker replacing the retired Go+gRPC `standard+livekit` self-built voice pipeline.

## Architecture

- **VAD**: Silero VAD prewarmed once per worker process (0ms cold-start)
- **Endpointing & Barge-in**: `TurnHandlingOptions` dynamic endpointing (`min_delay=0.6s`, `max_delay=1.2s` aligned with Spec 17 1200ms silence boundary) + native VAD interruption
- **STT**: `QwenStreamingSTT` (DashScope streaming ASR with VAD-end forced flush)
- **LLM**: Minna Brain `/v1/chat/completions` (`X-Minna-Language` + `X-Minna-Session-ID` forwarded)
- **TTS**: `MinimaxTTS` (`wss://api.minimax.cn/ws/v1/t2a_v2_bidi`, `speech-2.8-hd`, single shared bidi WS session per call; `yue` -> `minna_yue_clone01`, `zh-CN`/`en` -> `minna_cn_clone03`)
- **Frontend Bridge**: Connects to Go server `ws://127.0.0.1:<port>/ws/agent/{session_id}` to relay `transcript`, `avatar_status`, `error`, `interrupt`, `text_input`, and `client_media_ready` with zero frontend changes.

## Setup

```bash
cd cv-engine/voice-agent
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

> pip ≥24 的默认解析器在这套依赖上会报 `dependency-resolution-too-deep`；加 `--use-deprecated=legacy-resolver` 安装（2026-12-22 实测）。

## Required Environment Variables

| Variable | Description | Default |
|---|---|---|
| `LIVEKIT_URL` | LiveKit server WS URL | `ws://127.0.0.1:7880` |
| `LIVEKIT_API_KEY` | LiveKit API key | (required) |
| `LIVEKIT_API_SECRET` | LiveKit API secret | (required) |
| `DASHSCOPE_API_KEY` | DashScope key for QwenStreamingSTT | (required) |
| `MINIMAX_API_KEY` | MiniMax key for `t2a_v2_bidi` | (required) |
| `MINNA_BRAIN_BASE_URL` | Minna Brain base URL | `http://127.0.0.1:18100/v1` |
| `BRAIN_INTERNAL_TOKEN` | Brain internal auth token (if enabled) | `""` |
| `MINNA_SERVER_WS_URL` | Go server WS base URL for `/ws/agent/{id}` | `ws://127.0.0.1:18080` |
| `MINNA_INTERNAL_TOKEN` | Shared internal token for `/ws/agent/{id}` (optional) | `""` |

## Run

```bash
cd cv-engine/voice-agent
.venv/bin/python agent.py start
```

## Test

```bash
cd cv-engine/voice-agent
.venv/bin/pytest -v
```
