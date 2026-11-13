# Ask Dr Minna Agent

面向家长的实时语音与数字人互动原型。在 CyberVerse 的媒体与语音能力上进行二次开发，让家长通过自然对话获得育儿支持，并逐步形成“交流 → 主动保存行动计划 → 下次继续”的业务闭环。系统定位是辅导与支持，不替代医疗诊断。

**当前进展（2026-11-13）：腾讯云已跑通讯飞官方形象的完整技术链路：百炼 ASR → Minna brain → 千问 TTS → 讯飞音频驱动 → 网页音视频。** 已验证合成麦克风输入、回复、手动打断、后续恢复和结束释放；尚不代表真人长通话、正式家长 UI 或生产安全体系完成验收。

## 技术框架图：当前运行链路

下图实线表示当前讯飞通道，虚线表示其他适配或后续模块；这些模块不是全部已上线。

```mermaid
flowchart TB
  subgraph CLIENT[浏览器]
    UI[CyberVerse Vue 通话页：人物、字幕、文字输入、打断]
    MIC[麦克风]
    PLAYER[mpegts.js 音视频播放器]
  end
  subgraph CLOUD[腾讯云测试环境]
    GATE[Caddy：HTTPS、测试访问认证、反向代理]
    ENGINE[CyberVerse Go：会话、WebRTC、WebSocket、编排]
    INFER[Python 推理服务：ASR / LLM / TTS 适配]
    BRAIN[Minna brain：FastAPI / 安全检查 / 回答]
    AVATAR[讯飞 WebAPI 适配：分包、reset、stop]
    PROXY[同域 FLV 流代理]
    LOG[脱敏 JSONL：阶段耗时、包数、错误码、释放确认]
  end
  subgraph PROVIDERS[外部模型与数字人服务]
    ASR[百炼 Qwen ASR]
    LLM[百炼 qwen-plus]
    TTS[千问 qwen3-tts-flash-realtime：Maia]
    XF[讯飞云渲染：官方昭昭 / 音频驱动口型]
    OTHER[其他适配：火山、腾讯、阿里、百度、Vidu]
  end
  UI <-->|HTTPS / 信令与控制| GATE
  GATE <--> ENGINE
  MIC -->|WebRTC 音频| ENGINE
  ENGINE <-->|gRPC| INFER
  INFER <-->|识别| ASR
  INFER <-->|OpenAI 兼容接口| BRAIN
  BRAIN <-->|模型请求| LLM
  INFER <-->|检查后的回答合成| TTS
  ENGINE -->|PCM 16kHz / 16bit / 单声道| AVATAR
  AVATAR <-->|签名 WebSocket / audio_driver| XF
  XF -->|音视频流| PROXY
  PROXY --> GATE
  GATE -->|同域 FLV| PLAYER
  PLAYER --> UI
  ENGINE --> LOG
  AVATAR --> LOG
  ENGINE -.-> OTHER
```

浏览器媒体使用 WebRTC；控制与事件走 WebSocket；讯飞输出通过同域 FLV 代理播放。Caddy 不代理 WebRTC 的 UDP 媒体流，部署还需按配置处理 ICE/TURN 与网络端口。

**声音和形象来自不同供应商。** 当前声音是千问 Maia（四月），语速 `1.15`；讯飞接收已合成的 PCM 音频，用 `audio_driver` 驱动口型并输出视频，不承担本链路的语义问答。当前未接入按回答语义编排身体动作。上半身效果是前端裁切，源视频仍为 720×1280，不意味着云端渲染费用降低。

## 整体业务框架：当前底座与后续建设

```mermaid
flowchart TB
  P[家长 UI：正式界面待对齐原型]
  A[管理 UI：网盘式上传、预览、审核；预留]
  SESSION[会话管理：准入、防重复、计时、暂停、重连]
  CALL[已验证技术底座：CyberVerse + Minna brain + 语音 + 讯飞]
  ACCOUNT[用户管理：Email / 手机 / 微信、同意与权限]
  PLAN[行动计划：家长主动保存、修改、删除、下次接续]
  ASSET[素材管理：PDF / 音频 / 视频、提取、版本、审核]
  KB[知识库：审核后检索 / RAG；待接通]
  CONTENT[面向家长的内容库：独立发布]
  SAFETY[安全与数据：诊断边界、紧急转介、受控留存与删除]
  DATA[规划存储：PostgreSQL、对象存储、缓存、密钥管理]
  P --> ACCOUNT --> SESSION --> CALL
  P --> PLAN
  PLAN -.-> CALL
  A --> ASSET
  ASSET --> KB
  ASSET --> CONTENT --> P
  KB -.-> CALL
  CALL --> SAFETY
  SAFETY --> SESSION
  PLAN --> DATA
  ASSET --> DATA
  SAFETY --> DATA
```

当前核心优先级是完整数字人通话。正式会话计费/恢复状态机、账户体系、行动计划持久化和内容后台仍需实施，不能用引擎内存会话替代业务账本。知识检索与公开内容分开审核发布；安全记录不进入 RAG 或训练。当前配置关闭录制、视觉输入和引擎 RAG；后台完整功能不作为通话原型的前置条件。

## 当前技术栈

| 层 | 已使用技术 | 用途与边界 |
| --- | --- | --- |
| 通话前端 | Vue 3、TypeScript、Vite、Pinia、Vue Router、vue-i18n、Tailwind CSS | 当前运行的是 CyberVerse 测试 UI；React 家长 UI 尚未完成对接 |
| 浏览器媒体 | WebRTC、WebSocket、mpegts.js | 麦克风上行、信令/字幕/控制、讯飞 FLV 音视频播放 |
| 实时引擎 | Go 1.25、Pion WebRTC、gRPC / Protobuf | 会话与媒体编排、推理服务调用、供应商适配 |
| 推理与业务 brain | Python、FastAPI、OpenAI 兼容接口 | ASR/LLM/TTS 适配；Minna 回答与安全检查 |
| 语音与语言模型 | 阿里云百炼 Qwen ASR、qwen-plus、qwen3-tts-flash-realtime | TTS 音色 Maia；模型配置与数字人供应商解耦 |
| 当前数字人 | 讯飞 WebAPI、HMAC-SHA256 鉴权、PCM 音频驱动 | 官方昭昭；实时分包、reset 打断、stop 释放 |
| 部署运维 | 腾讯云 Linux、Caddy、systemd、SSH / rsync | HTTPS、服务运行与代码同步；TCCLI 用于云资源管理，不是媒体协议 |
| 可观测性 | 白名单 JSONL、轮转日志、阶段耗时与包统计 | 不记录真实对话、原始音频、密钥或签名 URL |
| 验证 | Go test、pytest、vue-tsc、Playwright | 单元/协议、构建、浏览器生命周期及合成音频端到端 |
| 后续业务栈（规划） | React、PostgreSQL、对象存储、缓存与任务队列 | 家长/管理 UI、行动计划、知识处理与安全数据体系；未整体上线 |

## 数字人供应商状态

状态依据截至 2026-11-13 的项目测试，不代表供应商当前可用性承诺；完整证据和失败记录见 [验收文档](docs/03_实施计划与验收.md)。

| 通道 | 项目当前状态 | 主要边界 |
| --- | --- | --- |
| **讯飞** | **真实端到端通过**：千问外部音频、视频/声音、打断及恢复、结束释放 | 单路试用；真人长通话、真机 Safari、弱网仍待验收 |
| 火山 FlowAct | 曾跑通外部音频原型，保留适配 | 后续出现初始化服务分配 `NO_ENDPOINTS`；不能据此断言欠费或保证当前可用 |
| 腾讯数字人 | 独立页面、SDK 与签名检查已完成 | 创建会话返回 `100014` 并发配额不足；尚未验证真实音视频 |
| 阿里数字人 | 独立入口与模拟生命周期测试已完成 | 官方试用探针未获首帧；正式 API 权益与真实通话待验证 |
| 百度曦灵 | 已有引擎适配，确认文档支持外部 PCM | 实时交互 API 应用/权益待补齐；视频制作额度不等于实时 API 额度 |
| Vidu | 独立探针与适配探索 | 未接入 Minna 正式问答链；需确认外部音频与安全检查链兼容性 |

TEN Framework、Pipecat、real-time-voice-sdk 等作为调研参考，不能将参考源码存在视为项目已采用这些运行框架。

## 测试入口与通话生命周期

- [讯飞独立页面](https://call-minna.hehaizhao.site/minna/xunfei)：当前优先测试通道。
- [原通话入口](https://call-minna.hehaizhao.site/minna)、[腾讯检查页](https://call-minna.hehaizhao.site/minna/tencent)、[阿里检查页](https://call-minna.hehaizhao.site/minna/aliyun)：保留不同供应商的验证入口。

页面沿用测试访问认证，仓库不提供密码。页面存在不代表相应供应商已联通；试用会话可能消耗分钟和并发。

| 接口 / 消息 | 职责 |
| --- | --- |
| `POST /api/v1/sessions` | 使用 `character_id=minna-xunfei`、`mode=standard` 创建会话 |
| `WS /ws/chat/{session_id}` | 信令、识别/回答事件、`text_input` 和 `interrupt` 控制 |
| `GET /api/v1/xunfei/sessions/{session_id}/stream.flv` | 返回同域音视频；不向浏览器暴露上游签名流 URL |
| `DELETE /api/v1/sessions/{session_id}` | 结束并触发供应商 `stop`，释放资源 |
| 讯飞 WebSocket `ctrl` | 同一连接发送 `start`、`audio_driver`、`reset`、`stop`；不是四个 HTTP API |

画面就绪前不启用麦克风；打断需同时取消服务端音频任务、清理供应商队列及本地播放缓冲。两次合成测试初始视频约 10–12 秒，仅为观测样本，不是时延 SLA。当前 40ms 音频分包也不意味着 40ms 端到端响应。

## 仓库结构与启动

```text
Ask-Dr-Minna-Agent/
├── minna-core/          Minna Python brain 与业务代码
├── cv-engine/           CyberVerse 完整源码及本项目改动（非子模块）
│   ├── frontend/       Vue 通话页与供应商播放器
│   ├── server/         Go 媒体服务、会话及供应商适配
│   ├── inference/      Python 推理服务
│   └── scripts/        启动、诊断与脱敏测试脚本
├── deploy/             本地入口、腾讯云配置、Caddy、systemd、同步脚本
└── docs/               三份统一维护的正式文档
```

普通 `git clone` 即包含引擎源码，不需要拉取子模块。`parent-web/` 和 `admin-web/` 是后续工程规划，不列为已交付目录。

1. 阅读 [开发与接口规范](docs/02_开发与接口规范.md) 及 [引擎说明](cv-engine/README.md)，安装 Node.js、Go、Python 和音频原生依赖。
2. 编译 Go 服务、准备 Python 环境及私有供应商配置；所需数字人权限和形象必须有效。参考 `deploy/tencent-voice.yaml`，不要把真实密钥填入已跟踪文件。
3. 本地使用 `deploy/启动本地语音.command`；腾讯云部署参考 `deploy/minna-tencent@.service`、`deploy/call-minna.caddy` 与 `deploy/sync-tencent.sh`。这些入口依赖已准备的运行环境，不是全新机器一键安装器。
4. 验证服务健康、视频首帧、语音回复、打断、结束释放，并将结果更新至统一验收文档；问题跟踪使用 GitHub Issues，脱敏运行日志留在私有目录。

私有配置默认使用被 Git 忽略的 `private-workspace/`，也可通过 `MINNA_PRIVATE_DIR` 指向仓库外目录。原始客户素材、凭据、媒体和运行日志不随源码发布。

## 文档、验证与开发边界

正式资料持续维护以下三份，不新增平行版本：

1. [产品与整体架构](docs/01_产品与整体架构.md)：业务目标、模块、家长/管理 UI 与需求。
2. [开发与接口规范](docs/02_开发与接口规范.md)：代码组织、协议、配置与安全边界。
3. [实施计划与验收](docs/03_实施计划与验收.md)：测试、供应商状态、已知问题与后续工作。

已经完成的讯飞技术验证包括后端相关 Go 测试、日志测试、前端类型检查/构建、真实浏览器合成语音链路，以及桌面/手机视口上半身显示。真实手机浏览器、长时通话、网络抖动、主观口型同步和正式身份/同意/安全数据留存仍待验收。开发测试使用虚构数据，不能据此宣布真实家长服务已具备上线条件。

CyberVerse 原 GPL-3.0 许可证与第三方声明保留在 `cv-engine/`。引擎源码直接纳入仓库，但业务服务仍通过独立进程接口调用；分进程并不自动免除适用的开源许可证义务。
