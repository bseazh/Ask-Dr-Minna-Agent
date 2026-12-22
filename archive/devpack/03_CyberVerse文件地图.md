# 03 CyberVerse 文件地图（每个文件→模块→功能）

> 给 AI Agent 定位用：改哪个功能 = 动哪几个文件。标注 ✅核心链路（勿动）/ 🔧可改 / 📦待建 / 🗄历史归档。

## 一、仓库总布局

```
github-repo/
├── cv-engine/          CyberVerse 引擎（Go+Python+Vue，本包主角）
├── minna-core/         brain（FastAPI 安全检查+回复）
├── admin-web/          管理后台（React，📦待建，见 devpack/05）
├── deploy/             生产配置（yaml/systemd/Caddy/同步脚本）
├── docs/               01-08 定版文档
├── devpack/            本开发包
└── archive/            已移出定版的厂商测试页/脚本（index.md 有说明）
```

## 二、cv-engine/server（Go 引擎，144 文件）

### internal/api/ — HTTP/WS 接线层

| 文件 | 对应功能 | 状态 |
| --- | --- | --- |
| router.go | 路由总注册 | 🔧 |
| handlers.go | 会话创建/WS 接入入口 | ✅ |
| baidu_xiling.go | 百度会话配置（签名 iframe_url、figureId） | ✅核心 |
| baidu_xiling_live.go | 百度直播组件路线（备用，服务端推流版） | 🔧备用 |
| baidu_xiling_video.go / video 相关 | 离线视频 | 🔧 |
| characters.go / components.go | 角色管理（backend/音色/情感/语速字段） | ✅ |
| conversations.go | 会话历史查询 | ✅ |
| knowledge.go | 知识上传/列表/重建索引 API（骨架已有，📦管道待接） | 🔧 |
| settings.go | 启动配置下发（sections） | 🔧 |
| duix.go / vidu_s1.go / offline_videos_xunfei.go | 历史厂商 | 🗄 |
| *_test.go | 对应单测 | 改代码必同步 |

### internal/orchestrator/ — 编排核心（最复杂，改前先读）

| 文件 | 功能 |
| --- | --- |
| orchestrator.go | 主循环：ASR→brain→TTS→推流管道；打断处理；per-vendor 分支 |
| session.go | 会话生命周期（创建/恢复/关闭/idle 300s 兜底） |
| minna_audio.go | 音频重分块/重采样（16k 主链路；历史厂商有 24k 分支） |
| duix_audio.go / silent_avatar_runtime.go | 历史厂商 |
| *_test.go | 15+ 个单测（打断/挂断/语音同步/问候） |

### internal/character/store.go — 角色存储（高频坑区）

backend 常量、**部分更新保留逻辑**（防 PUT 清空 backend/voice_type/speaking_style——issue#12 同族三个 bug 都在这）。

### internal/ 其他

| 包 | 功能 |
| --- | --- |
| inference/ | gRPC 客户端（asr/tts/llm/avatar/rag_client.go） |
| ws/ | WebSocket hub |
| rag/ | 向量检索服务端位（📦一期备用） |
| config/ | 配置加载（LoadDotenv 不覆盖已有 env——踩过坑） |
| pb/ livekit/ mediapeer/ direct/ kanshan/ agenttask/ recording/ | 上游原生/历史/其他业务，不动 |

### cmd/

| 命令 | 用途 |
| --- | --- |
| cyberverse-server | 主服务（生产跑的就是它） |
| baidu_xiling_smoke | 百度一键真机冒烟 ✅（`go run ./cmd/baidu_xiling_smoke -seconds 4`） |
| livekit_silence_user | 上游自带 |

## 三、cv-engine/inference（Python 推理，gRPC :15051）

| 路径 | 功能 | 状态 |
| --- | --- | --- |
| server.py | gRPC 服务入口（插件注册/白名单） | ✅ |
| plugins/asr/whisper_plugin.py | 本地 Whisper ASR（legacy 备用） | ✅ |
| plugins/tts/qwen_tts_plugin.py | 千问 TTS（DashScope WS，备用） | ✅ |
| ~~plugins/asr/qwen_asr_plugin.py~~ ~~plugins/tts/minimax_tts_plugin.py~~ | Phase 6 (6.5) 已下线：引擎侧识别/合成退役，语音走 voice-agent | 🗄已删除 |
| plugins/llm/* | LLM 客户端插件（实际 LLM 走 brain，这里为直连备用） | 🔧 |
| plugins/whisper_plugin.py / doubao/openai_tts | 备用插件 | 🗄 |
| rag/engine.py + vector_store.py | chunk(900/120)/pgvector 检索引擎 | 📦一期备用（检索走 OpenViking） |
| core/ services/ pi_bridge/ generated/ | 框架层 | 一般不动 |

## 四、cv-engine/frontend（Vue3）

| 路径 | 功能 |
| --- | --- |
| src/pages/SessionPage.vue | 通话页（余额/计时/挂断/字幕） |
| src/embed/baidu/BaiduTestPage.vue | 百度独立测试页 /minna/baidu（**验收入口**：选语言/情感→建会话→跳会话页） |
| src/components/BaiduXilingPlayer.vue | 百度 iframe 播放器（就绪检测 45s、AUDIO_STREAM_RENDER 音频中继） |
| src/components/ 其他 Player ×7 | 历史厂商播放器（SessionPage 按 backend 动态选，**不能删**） |
| src/i18n/messages.ts | 全部文案（中英双语，新增文案必须两语） |
| src/router/index.ts | 路由（现只挂 /minna/baidu /minna + 管理页） |
| src/stores/settings.ts / services/api.ts | 状态与 API 封装 |

## 五、cv-engine/scripts + 部署

| 文件 | 功能 |
| --- | --- |
| minna_run.py | **生产启动器**：systemd 调它拉起 engine+inference+brain，注入 private/*.env |
| minna_log.py | **生产日志监督器**（白名单事件→jsonl，脱敏；勿动红线） |
| voice_chain_connectivity_quick.py / chain_connectivity_quick_test.py | 全链路连通冒烟（改后必跑） |
| generate_proto.sh / inference.sh / start_services.sh | 上游构建/启动 |
| deploy/tencent-voice.yaml | **服务器运行时配置**（VAD/语速/插件注册都在这） |
| deploy/sync-tencent.sh | bundle 增量部署脚本 |
| deploy/minna-tencent@.service / call-minna.caddy | systemd 单元 / Caddy 配置模板 |

## 六、minna-core（brain）

| 文件 | 功能 |
| --- | --- |
| minna/brain/app.py | FastAPI：SYSTEM 提示词（育儿问答+医疗挡板+紧急话术）、输出检查（禁「已报警/保证治/我是周博士」）、语言指令注入（user 消息尾部）、降级话术；**S2 在这里接 OpenViking 检索** |
| minna/brain/test_app.py | 单测 |

## 七、quick locate 表（「我要改 X」→「动哪几个文件」）

| 需求 | 文件 |
| --- | --- |
| 换音色/情感默认 | 角色配置（characters API）或 deploy/tencent-voice.yaml tts.minimax 节 |
| 改断句灵敏度 | deploy/tencent-voice.yaml → asr.qwen.vad_silence_duration_ms |
| 改回答风格/安全规则 | minna-core/minna/brain/app.py SYSTEM |
| 改页面文案 | frontend/src/i18n/messages.ts（两语） |
| 加厂商 | 01 文档第七节模式（5 处文件） |
| 新增 HTTP API | api/router.go + handlers.go + Caddyfile 白名单（生产！） |
| 改计费/账本 | orchestrator 计费钩子 + （S3）minna-core ledger |
| 改上传/知识管道 | api/knowledge.go + 05 号文档方案 |
