# Ask Dr Minna Agent

面向家长（儿童心理咨询场景）的实时语音与数字人互动原型。在 CyberVerse 的媒体与语音能力上进行二次开发，让家长通过自然对话获得育儿支持。系统定位是辅导与支持，不替代医疗诊断。

**当前进展（2026-11-17）：三条数字人通道上生产可测——百度曦灵（主力，怡宁形象）、讯飞、Vidu S2（余额冻结待充值）。语音链路：百炼 ASR（VAD 断句 2500ms）→ Minna brain（qwen-flash，通用问答+医疗安全栏）→ MiniMax TTS（用户声音克隆 `minna_cn_clone01`，普通话/粤语/英语三语）。** 已验证文字/语音双输入、三语切换、打断恢复、干净挂断；真人长通话与正式家长 UI 仍待验收。

## 接入逻辑：一条链路讲清楚

**核心原则：数字人厂商只负责"把声音变成会动的脸"，听和想都是我们自己的。**

```mermaid
flowchart LR
  MIC[浏览器麦克风] -->|WebRTC| ENGINE[CyberVerse Go 引擎]
  ENGINE -->|gRPC| INFER[Python 推理服务]
  INFER -->|流式识别| ASR[百炼 Qwen ASR<br/>server_vad 2500ms]
  ASR -->|文字| BRAIN[Minna brain<br/>qwen-flash + 安全栏]
  BRAIN -->|检查后回复| TTS[MiniMax TTS<br/>克隆音色·三语]
  TTS -->|PCM 16kHz| ENGINE
  ENGINE -->|音频驱动| AVATAR[数字人厂商<br/>曦灵/Vidu/讯飞]
  AVATAR -->|视频流| PLAYER[浏览器播放]
```

**怎样驱动数字人**：引擎把 TTS 合成好的 PCM（16kHz/16bit/单声道）按厂商协议推过去——
- **百度曦灵（云渲染交互-2D）**：iframe H5 渲染，前端经 `AUDIO_STREAM_RENDER` 中继 PCM（`server/internal/api/baidu_xiling.go` + `BaiduXilingPlayer.vue`；直播组件直推路线代码就绪备用）
- **Vidu S2 组件版**：WS 推 24kHz PCM（引擎自动重采样，`server/internal/viduavatar/client.go`）
- **讯飞**：`audio_driver` 指令分包推送（`server/internal/xunfeiavatar/client.go`）

换厂商=换"插座形状"，语音栈（ASR/brain/TTS）不动；换音色=改角色 `voice_type` 字段。

## 怎样在 CyberVerse 里保持通话（百度页为范本）

[`/minna/baidu` 独立测试页](https://call-minna.hehaizhao.site/minna/baidu)（`frontend/src/embed/baidu/BaiduTestPage.vue`）是接入范本，完整生命周期五步：

1. **选语言**（可选）：页面下拉选 普通话/粤语/英语/自动——会话级 pin，brain 跟着用该语言回复
2. **建会话**：`POST /api/v1/sessions`（`character_id` + `language`）→ 返回签名 iframe_url
3. **进会话页**：launch state 存 sessionStorage → `/session/{id}` → iframe 渲染数字人（冷启动最长 45s）
4. **对话**：麦克风→ASR→brain→TTS→PCM 推流；打字走 `POST /api/v1/sessions/{id}/message`；可随时打断
5. **挂断**：点红色「挂断」→ `DELETE /api/v1/sessions/{id}` → 引擎向厂商发关房，**计费即停**

| 关键接口 | 职责 |
|---|---|
| `POST /api/v1/sessions` | 建会话（`character_id`/`mode`/`language`） |
| `WS /ws/chat/{session_id}` | 信令、识别/回答事件、`text_input`、`interrupt` |
| `DELETE /api/v1/sessions/{session_id}` | 挂断并释放厂商并发（**记费通道必点**） |

空闲 300 秒自动兜底挂断。**Vidu 按连接时长计费（1.875元/分钟）且 `billed` 结束才落账**——中途查到 0 别误判。

## 测试入口矩阵

| 入口 | 状态 | 说明 |
|---|---|---|
| [`/minna/baidu`](https://call-minna.hehaizhao.site/minna/baidu) | ✅ **主力** | 怡宁形象+克隆音色+三语选择器 |
| [`/minna/xunfei`](https://call-minna.hehaizhao.site/minna/xunfei) | ✅ 可测 | 官方形象昭昭（qwen Maia 音色） |
| [`/minna/vidu`](https://call-minna.hehaizhao.site/minna/vidu) | 🔒 余额冻结 | 组件版已接通，待充值 |
| `/minna/volcengine` `/tencent` `/aliyun` `/duix` | 历史/待权益 | 各厂商验证入口 |

页面沿用测试访问认证，仓库不提供密码。冒烟工具（不进浏览器直接验厂商协议）：`go run ./cmd/baidu_xiling_smoke`（`vidu_s2_smoke`/`xunfei-avatar-smoke`/`kasamila_smoke` 同构）。

## 数字人供应商状态（2026-11-17）

完整调研（18 家、价格、并发、四件套文档）见飞书总表与本地 `private-workspace/vendor-docs/`。生产相关：

| 通道 | 状态 | 边界 |
|---|---|---|
| **百度曦灵·云渲染交互-2D** | **已接通上生产**（试用组件至 11-22，2 并发） | 正式采购 2,400 元/路/月起（直播组件 2,000 备选路线，代码就绪） |
| 讯飞 | 已接通 | 活动价 3,500 元/路/月，试用至 12-13 |
| Vidu S2 | 已接通、余额 26 积分冻结 | 组件版 1.875 元/分钟；充值 500 元=178 分钟 |
| DUIX / 小冰 / Kasamila | 代码/冒烟就绪 | 等账号权益（DUIX 时长/小冰并发/Kasamila 注册） |
| 火山/腾讯/阿里 | 暂缓 | 贵/无免费/停售 |

## 当前技术栈

| 层 | 技术 | 说明 |
|---|---|---|
| 引擎 | Go（cv-engine/server） | 会话、WebRTC、编排、厂商适配 |
| 推理 | Python（cv-engine/inference） | 插件制 ASR/LLM/TTS（gRPC 15051） |
| ASR | 百炼 qwen3-asr-flash-realtime | server_vad，`vad_silence_duration_ms=2500`（防抢话） |
| LLM | qwen-flash（经 Minna brain） | 通用问答+儿童心理场景安全栏；额度耗尽降级说话 |
| TTS | MiniMax speech-2.8-hd | 克隆音色 `minna_cn_clone01`，9.9 元克隆/7 天保活，≈0.15 元/分钟 |
| 数字人 | 百度曦灵/讯飞/Vidu S2 | 全部音频驱动模式 |
| 验证 | Go test、pytest、vue-tsc、Playwright | 单元/协议/构建/浏览器生命周期 |

## 仓库结构与启动

```text
Ask-Dr-Minna-Agent/
├── minna-core/          Minna brain（FastAPI：安全栏+LLM 代理）
├── cv-engine/           CyberVerse 完整源码及本项目改动（非子模块）
│   ├── frontend/       Vue 通话页、各厂商播放器、/minna/* 测试页
│   ├── server/         Go 引擎：编排、厂商适配、会话 API
│   ├── inference/      Python 推理：tts/asr/llm 插件
│   ├── scripts/        minna_run.py 启动器、冒烟、脱敏日志
│   └── AGENTS.md       ★ 数字人接入文件索引（总入口）
├── deploy/             腾讯云配置（tencent-voice.yaml/systemd/Caddy/sync）
└── docs/               三份统一维护的正式文档
```

1. 阅读 [开发与接口规范](docs/02_开发与接口规范.md) 与 [cv-engine/AGENTS.md 文件索引](cv-engine/AGENTS.md)。
2. 编译 Go、准备 Python 环境；凭据放 `private-workspace/*.env`（git 忽略，`minna_run.py` 自动注入；服务器在仓库外私有目录）。
3. 本地 `deploy/启动本地语音.command`；腾讯云用 `deploy/sync-tencent.sh`（git bundle 绕过 GitHub 直连超时）+ systemd 重启。
4. 验证：健康检查→建会话→语音/文字→打断→挂断；结果更新至 [验收文档](docs/03_实施计划与验收.md)，踩坑登记 GitHub Issues。

## 文档、验证与开发边界

正式资料三份（[01 产品架构](docs/01_产品与整体架构.md) / [02 开发规范](docs/02_开发与接口规范.md) / [03 实施验收](docs/03_实施计划与验收.md)）+ 本 README + cv-engine 索引，不新增平行版本。历史问题与修复记录在 GitHub Issues（closed 含修复 commit）。真实手机浏览器、长时通话、弱网、正式身份/安全数据体系仍待验收；开发测试使用虚构数据。CyberVerse 原 GPL-3.0 许可证保留在 `cv-engine/`。
