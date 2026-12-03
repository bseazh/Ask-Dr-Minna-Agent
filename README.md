# Ask Dr Minna Agent

> **接手这个仓库先读 [HANDOFF.md](HANDOFF.md)**：阅读顺序、四个核心要素在哪、红线、本地怎么跑。现状与排期见 [docs/16](docs/16_模块技术栈与任务时间线.md)。

面向家长（儿童心理咨询场景）的实时语音与数字人互动产品。在 CyberVerse 的媒体与语音能力上进行二次开发，让家长通过自然对话获得育儿支持。系统定位是辅导与支持，不替代医疗诊断。

**当前定版（2026-12 Wave 12）：数字人 = 百度曦灵（怡宁形象，云渲染交互-2D），TTS = MiniMax 双克隆音色 `minna_cn_clone03`（普通话/英语）+ `minna_yue_clone01`（粤语），ASR/LLM = 百炼 qwen，知识库 = OpenViking。** 讯飞、Vidu、火山、腾讯、阿里、DUIX、Kasamila 等通道已全部移出定版（源码归档于 `archive/`，见 `archive/index.md`）；已验证文字/语音双输入、三语切换、打断恢复、干净挂断；真人长通话与正式家长 UI 待验收。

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
  ENGINE -->|音频驱动| AVATAR[百度曦灵<br/>怡宁形象]
  AVATAR -->|视频流| PLAYER[浏览器播放]
```

**怎样驱动数字人**：引擎把 TTS 合成好的 PCM（16kHz/16bit/单声道）按厂商协议推过去——

- **百度曦灵（云渲染交互-2D）**：iframe H5 渲染，前端经 `AUDIO_STREAM_RENDER` 中继 PCM（`server/internal/api/baidu_xiling.go` + `BaiduXilingPlayer.vue`；直播组件直推路线代码就绪备用）

换厂商=换"插座形状"（适配层每个厂商一个独立包），语音栈（ASR/brain/TTS）不动；换音色=改角色 `voice_type` 字段。历史厂商适配器仍在 `server/internal/`（viduavatar/xunfeiavatar 等），页面与 smoke 脚本在 `archive/`。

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

空闲 300 秒自动兜底挂断。

## 测试入口

| 入口 | 状态 | 说明 |
|---|---|---|
| [`/minna/baidu`](https://call-minna.hehaizhao.site/minna/baidu) | ✅ **定版链路（验收对象）** | 怡宁形象+克隆音色+三语选择器 |
| `/minna` | ✅ 框架页 | MinnaTestPage |

> 其他厂商测试页（/minna/xunfei /vidu /duix /tencent /volcengine /aliyun）已下线，源文件在 `archive/frontend-test-pages/`。页面沿用测试访问认证（Basic Auth），仓库不提供密码。冒烟工具：`go run ./cmd/baidu_xiling_smoke`（历史厂商 smoke 归档于 `archive/go-smoke/`）。

## 数字人供应商定版（2026-11-18）

完整调研（18 家、价格、并发、四件套文档）见仓库外的 `../000-Assets/research/vendor-docs/` 与 docs/06；与定版相关的资料在 `docs/research/`。

| 通道 | 状态 | 边界 |
|---|---|---|
| **百度曦灵·云渲染交互-2D** | **定版，已上生产** | 试用组件至 **11-22**（2 并发）；正式 2,400 元/路/月（直播组件 2,000 备选路线） |
| TTS：MiniMax speech-2.8-hd | 定版 | 克隆音色 9.9 元/7 天保活，≈0.15 元/分钟 |
| 讯飞 / Vidu / 火山 / 腾讯 / 阿里 / DUIX / Kasamila | 移出定版 | 曾验证记录见 `archive/index.md`、《07》ACC-V 编号 |

## 当前技术栈

| 层 | 技术 | 说明 |
|---|---|---|
| 引擎 | Go（cv-engine/server） | 会话、WebRTC、编排、厂商适配 |
| 推理 | Python（cv-engine/inference） | 插件制 ASR/LLM/TTS（gRPC 15051） |
| ASR | 百炼 qwen3-asr-flash-realtime | server_vad，`vad_silence_duration_ms=2500`（防抢话） |
| LLM | qwen-flash（经 Minna brain） | 通用问答+儿童心理场景安全栏；额度耗尽降级说话 |
| TTS | MiniMax speech-2.8-hd | 双克隆音色 `minna_cn_clone03`（国/英）+ `minna_yue_clone01`（粤），≈0.15 元/分钟 |
| 数字人 | 百度曦灵 | 音频驱动模式 |
| 业务层（在建） | Python minna-core + PostgreSQL + OpenViking | S1-S5 期，见 docs/03 |
| 验证 | Go test、pytest、vue-tsc、Playwright | 单元/协议/构建/浏览器生命周期 |

## 仓库结构与启动

```text
Ask-Dr-Minna-Agent/
├── minna-core/          Minna brain（FastAPI：安全栏+LLM 代理）
├── cv-engine/           CyberVerse 完整源码及本项目改动（非子模块）
│   ├── frontend/       Vue 通话页、各厂商播放器、/minna/baidu 测试页
│   ├── server/         Go 引擎：编排、厂商适配、会话 API、smoke
│   ├── inference/      Python 推理：tts/asr/llm 插件
│   ├── scripts/        minna_run.py 启动器、链路连通测试
│   └── AGENTS.md       ★ 数字人接入文件索引（总入口）
├── deploy/             腾讯云配置（tencent-voice.yaml/systemd/Caddy/sync）
├── archive/            已移出定版的厂商测试页/smoke/调试脚本 + index.md 说明
├── devpack/            给 leader/Agent 的开发实施说明包
└── docs/               定版文档 01-08 + 执行方案 09-14（开发按 docs/10/11 跑）
```

1. 阅读 [开发与接口规范](docs/02_开发与接口规范.md) 与 [cv-engine/AGENTS.md 文件索引](cv-engine/AGENTS.md)。
2. 编译 Go、准备 Python 环境；凭据放 `private-workspace/*.env`（git 忽略，`minna_run.py` 自动注入；服务器在仓库外私有目录）。
3. 本地 `deploy/启动本地语音.command`；腾讯云用 `deploy/sync-tencent.sh`（git bundle 绕过 GitHub 直连超时）+ systemd 重启。
4. 验证：健康检查→建会话→语音/文字→打断→挂断；结果更新至 [验收对照表](docs/07_验收对照表.md)（ACC 编号），踩坑登记 GitHub Issues。

## 文档、验证与开发边界

文档分三层（总索引见 [docs/README](docs/README.md)）：**定版口径**（[01 产品架构](docs/01_产品与整体架构.md) / [02 开发规范](docs/02_开发与接口规范.md) / [06 架构定版](docs/06_技术选型定版与原型模块架构.md)）、**执行方案**（[09 整体框架](docs/09_整体框架与模块职责.md) / [10 任务卡](docs/10_开发任务卡.md) / [11 施工明细](docs/11_任务施工明细.md) / [12 知识库选型验证](docs/12_知识库选型验证.md) / [13 文件地图](docs/13_项目目录与文件功能地图.md) / [14 原型接入](docs/14_前端原型接入指引.md)）、**验收运维**（[03 计划验收](docs/03_实施计划与验收.md) / [05 知识库实施](docs/05_知识库与后台管理建设指南.md) / [07 验收对照](docs/07_验收对照表.md) / [08 部署入口](docs/08_部署与测试入口.md)）+ devpack/（leader/Agent 说明包）+ cv-engine 索引。历史问题与修复记录在 GitHub Issues（closed 含修复 commit）。真实手机浏览器、长时通话、弱网、正式身份/安全数据体系仍待验收；开发测试使用虚构数据。CyberVerse 原 GPL-3.0 许可证保留在 `cv-engine/`。
