# Project Guidelines

1. All code comments must be written in English.
2. Frontend changes must consider internationalization and include both Chinese and English user-facing text where applicable.
3. When modifying code, follow the minimum-change principle and keep edits narrowly scoped.

## 数字人接入文件索引（2026-12 清理后，只描述还在的代码）

架构一句话：数字人厂商只收音频；ASR→brain→TTS 全部在 voice-agent，引擎只建 LiveKit 房间和中继 WebSocket；换厂商不动语音栈。

### 会话与编排（引擎核心）
| 文件 | 职责 |
|---|---|
| `server/internal/orchestrator/orchestrator.go` | 房间生命周期（SetupSession/TeardownSession）+ HealthCheck；只建 LiveKit 房间和 metadata，不再跑任何推理管道 |
| `server/internal/orchestrator/session.go` | Session 结构（含 `Language` 语言 pin）、SessionManager，standard-only |
| `server/internal/character/store.go` | 角色 CRUD；`voice_type`、`avatar_backend`；**部分更新保留逻辑**（防字段重置） |
| `server/internal/api/handlers.go` | sessions 创建/删除/消息 + `GET /ws/chat/{id}`、`GET /ws/agent/{id}` 双腿 WS 中继 |
| `server/internal/api/router.go` | 现存路由清单（health、baidu-xiling/figures、sessions ×4、两条 WS、characters CRUD + avatar/images + offline-videos ×6） |
| `server/internal/api/offline_videos.go` | 百度专属离线视频（本地形象直接 400，本地形象管道已退役） |

### 语音栈（`voice-agent/`，livekit-agents）
| 文件 | 职责 |
|---|---|
| `voice-agent/agent.py` | 语音回合主程序：收音→问 brain→合成放音 |
| `voice-agent/qwen_streaming_stt.py` | 识别：qwen streaming STT（生产主路） |
| `voice-agent/qwen_stt.py` | 识别备用入口 |
| `voice-agent/minimax_tts.py` | 合成：MiniMax bidi 克隆音色（语速 1.0，音色不改） |
| `voice-agent/ws_bridge.py` | 与引擎的 agent WS 腿。**红线：`send_baidu_xiling_audio` + 队列 1024 + `is_final:true`** |
| `voice-agent/ledger_client.py` | 分钟账本客户端（账本生命周期归 voice-agent） |
| `voice-agent/preflight.py` | 启动自检 |

### 百度曦灵通道（当前主力，参照实现；figure `4016640` = Minna 形象）
| 文件 | 职责 |
|---|---|
| `server/internal/api/baidu_xiling.go` | 会话配置组装（签名 iframe_url、`idle_image_url`/`idle_video_url`、figureId） |
| `server/internal/api/baidu_xiling_video.go` | 高级离线视频客户端（`/video/submit`，参数 `LMV_10578`/`dhParams`/`transparent` 不改） |
| `frontend/src/components/BaiduXilingPlayer.vue` | H5 iframe 播放器：就绪信号检测（45s 超时）、事件桥 |
| `frontend/src/pages/parent/ParentAvatarCallPage.vue` | 家长通话页：三语显式选择 + 单房间复用（红线，不改页面结构） |

### 运维与验证脚本（`scripts/`）
| 文件 | 职责 |
|---|---|
| `generate_proto.sh` | 重新生成 `inference/generated/` 下的 pb2 文件。它们被 git 忽略，**全新克隆后必须先跑这个** |
| `minna_run.py` | 本地服务启动器（brain/inference/engine/前端）；凭据从 `private-workspace/*.env` 注入 |
| `minna_log.py` | 脱敏日志监督器（白名单事件→jsonl，**不留 raw 输出**） |
| `e2e_livekit_voice_verify.py` | LiveKit 语音链路端到端验收 |
| `minna_minimax_*.py` | MiniMax 克隆音色工具（全链路/语速对照/停顿探测） |
| `ov_cloud_*.py` | OpenViking 云端工具（上传/轮询/延迟基准） |

### 配置与部署
| 文件 | 职责 |
|---|---|
| `deploy/tencent-voice.yaml`（仓库根 deploy/） | **服务器运行时配置**（systemd `MINNA_CONFIG_SOURCE` 指向；改动要同步这份） |
| `infra/config/minna-voice.yaml` | 仅放本机与线上不同的配置项；启动脚本把它叠加到 deploy 配置上，音色和插件参数不在本文件写第二份 |
| `../minna-core/minna/brain/app.py` | brain：qwen 通用问答+医疗安全栏+紧急话术+额度耗尽降级；已接 OpenViking 云端检索 |

### 踩坑高发区（问题通常在哪）
1. **整体替换语义**：角色部分 PUT 不带字段曾清掉 backend/voice——改 Store.Update 时先看保留逻辑
2. **前端不认识新 backend**：遗留的启动页与角色编辑页已删除（Phase 3.2）；新增 avatar 后端只需核对家长端通话页的约定
3. **网络代理**：本机代理劫持国内 API TLS——httpx 插件一律 `trust_env=False`；调 API 失败先 `env -u HTTP_PROXY...` 对照
4. **凭据注入链**：dotenv 模板占位符可能覆盖真实值（加载顺序最后一个赢）
5. **协议想当然**：厂商回执不回显上行 id（百度 COMPLETE 固定 id=1）、握手与读循环竞态、心跳不发 60s 超时
6. **计费/超时默认值**：百度 H5 冷启动>15s（已放宽 45s）、ASR 断句 1s 太激进（已 2500ms）
7. **语言链路三层**：选择器→Session.Language→（LLM 指令注入 + TTS pinned boost），漏任何一层语言就不生效
