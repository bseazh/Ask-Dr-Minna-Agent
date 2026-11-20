# 执行计划 · Leader 对齐（2026-11-19）

> 用途：今天下午对齐会的主讲稿。按本页顺序讲即可，每节标注了展开文档。**原则：每节落在一张图或一张表，不念文档。**

---

## 0. 开场：先演示，再讲理（5 分钟）

**现场演示**：`call-minna.hehaizhao.site/minna/baidu` 打一通真电话——怡宁画面、Dr Minna 克隆声、三语切换、随时打断。

演示前自查清单：
- [ ] 百度试用组件是否可用（**11-22 到期**，今天是免费演示窗口）
- [ ] 没有其他会话占着 2 路并发（另一路没挂断会报「暂时无法连接」）
- [ ] Basic Auth 密码在手（private-workspace/public-test-access.json）

**定调一句话**（全场围绕它）：
> 「一个知识库问答核心，提供文字、语音、数字人三种交互。数字人厂商只负责把声音变成会动的脸，**听和想都是我们自己的**——所以换厂商不动大脑，换声音改一个配置。」

---

## 1. 整体框架（5 分钟）

架构图（展开版：docs/09_整体框架与模块职责.md）：

```mermaid
flowchart TB
  UI["家长前端：聊天、数字人、视频库"] --> API["Minna 业务 API：身份、会话、内容权限"]
  UI <-->|语音与画面| CV["CyberVerse：实时交互编排"]
  CV <-->|声音转文字 / 文字转声音| VOICE["百炼 ASR + MiniMax TTS"]
  CV -->|音频经前端播放器中继| BD["百度数字人"]
  BD -->|数字人画面| UI
  API --> BRAIN["Minna brain：安全检查与回答生成"]
  CV -->|识别后的问题| BRAIN
  BRAIN -->|检查后的回答| CV
  BRAIN <-->|检索片段和出处| KB["知识服务：RAGFlow 候选 / 原 OpenViking"]
  ADMIN["内容后台：上传、审核、发布"] --> API
  API -->|知识发布与管理| KB
  API --> DB["PostgreSQL：用户、版本、权限、视频目录"]
  API -->|授权播放地址| MEDIA["对象存储：视频、音频、原始文件"]
  MEDIA -->|媒体直传播放| UI
```

Intruction {string : 有情感 , 节奏 } - { 音调平 }

**参考goal Minimax - TTS - 打电话（Worktree）**

算一下成本（OpenViking 部署 Vs 在线）

讲图三句话：**LiveKit**

1. **实时链路（左半）已上生产**：CyberVerse 引擎编排 ASR→brain→TTS→百度，打断/挂断/计费防护都有

2. **业务层（右半）待建**：身份/内容/审核/视频目录在 minna-core + PostgreSQL，与媒体链路**物理隔离**——业务怎么改都不碰稳定运行的通话链路

3. **知识服务只有一个生产实现**：RAGFlow 是待验证候选（开源部署）、OpenViking 是现定版（第 3 节展开）

  一条语音问答的完整数据流（背下来，随口能讲）：
```
家长说话 → 百炼ASR(断句2.5s防抢话) → brain安全检查 → 查知识库 → 生成回答
→ 输出检查(禁"已报警/保证治") → 逐句 MiniMax 克隆声 → PCM推给百度 → 口型画面
打断=停音频+发指令+丢旧轮；挂断=关房+释放并发+计费即停；闲置300s兜底
```

---

## 2. 功能范围（3 分钟）

模块职责（展开版：docs/09 §3）：

| 模块 | 职责 | 处理方式 |
| --- | --- | --- |
| 家长前端 | 文字问答、语音通话、数字人、字幕/来源、视频库 | 沿用 Vue，收到原型后复用 |
| CyberVerse | 麦克风、ASR/TTS 编排、打断、数字人会话 | 复用已有能力，**不把审批塞进引擎** |
| 百度数字人 | 接收合成声音，输出画面 | 沿用音频驱动路线 |
| Minna brain | 输入安全、检索、生成、引用、输出检查 | **所有问答入口共用一套** |
| 知识后台与检索 | 上传、解析、分块、检索测试 | 优先验证 RAGFlow 二开 |
| 内容业务 API | 账户、版本、审核发布、权限、视频目录 | minna-core 轻量业务层 |
| 对象存储/播放器 | 保存并播放视频音频原件 | 不经数字人或 LLM 转发 |

最小页面（MVP 边界，主动说省争论）：**「MVP 先用后台独立入口复用开源 UI，不为统一外观重做整个后台。」**

关键口径：「能播放视频」和「AI 理解视频内容」是两件事——首版只用审核后的转写参与问答。

---

## 3. 选型：技术栈、中间件、开源项目（8 分钟）

### 3.1 总表（展开版：devpack/02）

| 层 | 选型 | 为什么 |
| --- | --- | --- |
| 引擎 | Go | CyberVerse 原栈，并发模型适合音频流 |
| 推理/业务 | Python 3.11+ | AI 生态、插件制 |
| 家长端 | Vue3（已生产验证） | 不重写；管理后台才用 React 新建 |
| 数据库 | **PostgreSQL + pgvector** | 向量同库/账本约束/jsonb |
| 进程管理 | systemd 三服务 | 单机最简，4G 内存省着用 |
| 反代 | Caddy | TLS 自动 + API 白名单门卫 |
| 服务间 | gRPC + WS | 音频流低开销 |
| 实时传输 | WebRTC/BRTC（厂商托管） | 我方不自建 SFU |

**Q：为什么不是 MySQL？** ① pgvector 让业务表和向量同库（省一套 Milvus）② 分钟账本要「只增不改删+审计」，PG 约束更成熟 ③ 角色配置是动态 JSON，jsonb 可索引 ④ 无迁移成本 ⑤ Leader 坚持的话腾讯云托管 PG 一键迁，应用层无方言绑定。

**Q：Redis/Kafka/K8s 呢？** 刻意不用——排队并发在引擎内存（单机单实例）、事件走 WS 推送、Caddy 覆盖 Nginx 职能。**上量再引入，不为简历驱动开发。**

RAGFlow：

OpenViking：代替 pgvector

差异、成本、前端（接入方便）

### 3.2 云厂商绑定（全已定，凭据只在服务端 env、不进 git）

| 厂商 | 用途 | 备注 |
| --- | --- | --- |
| 腾讯云 | 服务器/COS/短信/ICP 备案 | 客户主体采购 |
| 百度智能云 | 曦灵云渲染交互-2D（怡宁） | 试用至 11-22；正式 2,400/月/路；**时长包 6000min/1800 元不限并发为主推** |
| 阿里百炼 | ASR + LLM（qwen） | 三语 |
| MiniMax | 克隆音色 TTS | ≈0.15 元/分钟；语速定版 1.0 |

### 3.3 知识库开源选型（展开版：docs/12，本轮核心决策）

**话术：「不锁死，先验证再二选一。」**

| | RAGFlow（优先验证候选） | OpenViking（现定版） |
| --- | --- | --- |
| License | Apache 2.0 ✅ 无风险 | AGPL-3.0（已定进程隔离部署，无分发即无开源义务） |
| 上传管理后台 | **内置完整 UI（省一层自建）** | 无，需自建 |
| 解析/分块/检索 | 内置完整链，SDK 接 brain | 只管上下文组织，解析自建 |
| 资源 | 4C/16G 独立实例（勿与语音主机混部） | 轻 |
| 验证任务 | **T02**：10 份代表性文档上传→解析→检索→来源，重启/撤权/恢复全测 | — |

**两条路线共同必须有（这是我们的领域规则，不外包给开源项目）**：内容版本、上传者≠审批人、发布/下架 60 秒生效、授权范围控制、故障提示。T02 通过→T03 记录选型变更→只建选定 adapter，**不双写**。

---

## 4. 执行计划：任务卡与检查（8 分钟）

### 4.1 十二张任务卡（展开版：docs/10）

| 批次 | 任务 | 干什么 |
| --- | --- | --- |
| 第一批 | T01 核实现有链路 ＋ **T02 RAGFlow 候选验证** | 并行启动：T01 保护存量；T02 定知识底座 |
| 第二批 | T03 选型收敛 → T04 上传管理 → T05 审核发布 → T06 核心问答 | 知识闭环：上传→审→发布→**有出处的回答** |
| 第三批 | T07 接回语音数字人 → T08/T09 视频后台与播放 | 三种交互同一回答核心 |
| 第四批 | T11 原型接入 → T12 联合验收与试点门禁 | 替换假数据；身份/同意/安全过门禁才接真实家长 |

每张卡都有：主要位置（改哪些文件）/ 完成标准 / 依赖（docs/10）；逐项施工明细拆在 docs/11（抽 T05 审核发布念一段示范：状态三分离、批准绑定版本 hash、下架先业务撤权再异步清索引、缓存失效 60 秒）。



今天下午核心任务：RAG 选型问题：

### 4.2 阶段检查三层（展开版：devpack/07）

1. **每次提交**：go build/test + vue-tsc + 密钥扫描
2. **每期出口 gate**：该期 TC 用例全过 + ACC 编号登记证据 + 用户真人演示
3. **里程碑回归**：14 条通话首轮用例复跑 + 全链路冒烟脚本
4. 硬线：**安全类评测 100% 通过**（紧急召回 100%、误报 ≤1、隐私不复述、注入全拒）

---

## 5. 文件框架（6 分钟，含目录树走读）

### 5.0 仓库总览（展开版：docs/13 §1）

```text
Ask-Dr-Minna-Agent/
├── cv-engine/              [原] Go + Python + Vue：实时语音与数字人（生产主力）
├── minna-core/             [原/拟] brain 已有，业务 API/内容/worker 待建设
├── admin-web/              [拟] 审核与视频管理扩展页（React）
├── deploy/                 [原/拟] 运行配置、服务、网关、知识服务部署
├── frontend-prototype/     [拟/待] 原型原件与页面接线表，不作生产源码
├── docs/                   [原] 定版文档 01-08 + 执行方案 09-14
├── devpack/                [原] 开发实施说明包（本页在此）
└── archive/                [备] 其他厂商历史页面/脚本/客户端
```

标记口径：**[原]** 已存在 ｜ **[拟]** 规划新建 ｜ **[备]** 备用历史 ｜ **[待]** 待资料。**文档说有 ≠ 源码审计过**，T01 干的就是核实。

### 5.1 cv-engine 目录树（讲「媒体链路在哪、新增功能往哪放」）

```text
cv-engine/
├── server/
│   ├── cmd/
│   │   ├── cyberverse-server/              [原] Go 服务启动入口（生产跑的就是它）
│   │   └── baidu_xiling_smoke/             [原] 百度开房/推流/打断/关房验证
│   └── internal/
│       ├── api/
│       │   ├── router.go                   [原] HTTP/WS 路由注册
│       │   ├── handlers.go                 [原] 会话创建、接入与结束
│       │   ├── baidu_xiling.go             [原] 百度会话参数和签名 iframe URL
│       │   ├── baidu_xiling_live.go        [备] 直播组件服务端推流（非当前 H5 主线）
│       │   ├── knowledge.go               [原] 旧上传/索引 API 骨架（只作兼容）
│       │   ├── characters.go / components.go / settings.go   [原] 角色/组件/配置
│       │   └── conversations.go           [原] 历史查询（禁普通正文持久化）
│       ├── orchestrator/
│       │   ├── orchestrator.go            [原] ASR→brain→TTS→数字人编排与打断（最核心）
│       │   ├── session.go                 [原] 会话生命周期、空闲回收 300s
│       │   └── minna_audio.go             [原] 音频重采样、分块
│       ├── minna/                         [拟] 业务准入/事件/控制最小适配层
│       ├── character/store.go             [原] 角色存储（部分更新保留旧配置——踩过坑）
│       ├── inference/  ws/  config/       [原] gRPC 客户端 / WS / 配置加载
│       └── rag/                           [备] 内置检索入口，非本轮生产主线
├── inference/
│   ├── server.py                          [原] Python gRPC 服务与插件注册（:15051）
│   ├── plugins/
│   │   ├── asr/qwen_asr_plugin.py          [原] 实时识别（VAD 2500ms）
│   │   ├── tts/minimax_tts_plugin.py       [原] 克隆音色 TTS（bidi 流式）
│   │   └── llm/                           [原] LLM 适配（正式回答必须指向 brain）
│   └── rag/ engine.py + vector_store.py   [备] 内置切片/pgvector，保持关闭
├── frontend/src/
│   ├── pages/
│   │   ├── SessionPage.vue                [原] 通话页（扩展来源卡片/视频入口）
│   │   ├── VideoLibraryPage.vue           [拟] 教学视频分类列表
│   │   └── VideoDetailPage.vue            [拟] 视频详情/字幕/提问入口
│   ├── embed/baidu/BaiduTestPage.vue       [原] 百度测试入口（非正式准入）
│   ├── components/
│   │   ├── BaiduXilingPlayer.vue          [原] iframe 就绪/音频中继/事件桥
│   │   ├── AnswerSources.vue              [拟] 回答来源卡片
│   │   └── ContentVideoPlayer.vue         [拟] 教学视频播放器（与数字人播放器分开！）
│   ├── services/  api.ts [原] · knowledge.ts [拟] · videos.ts [拟]
│   ├── stores/    settings.ts [原] · mediaSession.ts [拟] 通话/视频暂停协调
│   ├── router/index.ts  i18n/messages.ts  [原] 路由 / 中英文案
├── proto/                                 [原] 服务协议（改动后两端重新生成）
├── scripts/
│   ├── minna_run.py                       [原] 生产启动器（凭据注入）
│   ├── minna_log.py                       [原] 结构化事件过滤（脱敏红线组件）
│   └── voice_chain_connectivity_quick.py  [原] 全链路连通冒烟
└── infra/config/minna-voice.yaml          [原] 本地运行配置模板
```

**两个容易改错的点（讲给 Leader 听 = 写给 AI 看）**：
- `BaiduXilingPlayer.vue` 播**数字人**；新增 `ContentVideoPlayer.vue` 播**教学视频**——`baidu_xiling_video.go` 不是现成的视频内容管理，不能看名字像就接
- `knowledge.go` 旧骨架不许长出审批/账号/视频权限——业务一律转 minna-core，不两边各存一份发布状态

### 5.2 minna-core 目录树（讲「业务层怎么长」）

```text
minna-core/minna/
├── brain/
│   ├── app.py                   [原] FastAPI 入口（安全分级+生成+输出检查）
│   ├── service.py               [拟] 一轮问答统一编排
│   ├── contracts.py             [拟] 问题/证据/回答/状态数据结构
│   ├── retrieval.py             [拟] 调知识 adapter（过滤范围/控制证据量）
│   ├── grounding.py             [拟] 引用存在性、版本核验
│   └── safety.py                [拟] 从 app.py 拆出输入分级与输出检查
├── api/routers/
│   ├── knowledge.py             [拟] 上传/任务/审批/发布后台接口
│   ├── videos.py                [拟] 视频目录/播放授权
│   ├── citations.py             [拟] 家长查看来源（重新验权）
│   └── sessions.py              [拟] 业务会话准入/暂停/恢复/结束
├── domain/
│   ├── content.py               [拟] 版本/审批/发布下架规则唯一入口
│   ├── video.py                 [拟] 视频可见性与播放资格
│   └── session.py               [拟] 业务会话状态
├── vendors/
│   ├── knowledge_provider.py    [拟] 知识服务统一接口（ingest/status/retrieve/disable）
│   ├── ragflow.py / openviking.py  [拟/条件] T03 二选一，只建选定的
│   ├── file_asr.py              [拟] 离线长文件转写（区别于实时 ASR）
│   └── object_store.py          [拟] 原件/视频/封面对象存储封装
├── knowledge/
│   ├── normalize.py             [拟] 可审核文本/规范 MD
│   └── source_map.py            [拟] 段落→原件页码/视频时间点映射
├── worker/
│   ├── ingest.py                [拟] 导入编排、状态同步（不复制平台解析队列）
│   ├── transcribe.py            [拟] 离线转写任务、失败重试
│   └── publication.py           [拟] 发布同步、下架清理、幂等补偿
└── db/ + migrations/            [拟] 审批事实与平台 ID 映射
```

一句话原则：`domain` 不依赖前端、`brain` 不碰后台审核、`vendors` 不决定谁能看什么；已有同职责文件优先复用，**不机械创建全部文件**。

### 5.3 admin-web / deploy / 原型（半分钟带过）

```text
admin-web/src/features/   assets 原件 · knowledge 审核发布 · videos 视频管理   [拟]
deploy/                   tencent-voice.yaml [原] 服务器实际配置 · call-minna.caddy [原] 网关白名单
                          + knowledge/ [拟] 知识后端配置 · content-worker.service [拟] 内容任务进程
frontend-prototype/       original/ 原件 [待] · page-mapping.md 页面映射 [待]（docs/14 有模板）
```

### 5.4 功能 → 文件速查（展开版：docs/13 §5，念三行示范）

| 想改什么 | 先找的文件 | 配套验证 |
| --- | --- | --- |
| 断句灵敏度 | `qwen_asr_plugin.py` + `deploy/tencent-voice.yaml` | VAD 基线 2500ms，先测再调 |
| 回答风格与安全 | `brain/app.py` → 拆分后 `safety.py/service.py` | 安全评测过才交 TTS |
| 新 API 线上 404 | 业务 router 或 `api/router.go` + `deploy/call-minna.caddy` | 分清业务 /api 与媒体 /rt |
| 知识上传审核 | `api/routers/knowledge.py` + `domain/content.py` | 旧 `knowledge.go` 只作兼容不双写 |

### 5.5 一次改动穿过文件（docs/13 §6，三条线挑一条讲）

**问一个知识问题**：SessionPage → ASR → brain/app.py → service.py → retrieval.py → 选定 adapter → grounding/safety → 前端来源卡片 + TTS + 百度播放器。每一跳有文件名、有验证，AI 照此施工不会乱。

---

## 6. 日志系统与纠正调错（6 分钟）

### 6.1 两层日志（展开版：devpack/06）

| 层 | 是什么 | 给谁用 |
| --- | --- | --- |
| journald 全量 | 引擎/推理/brain stdout，按服务隔离 | 人工排查 |
| minna_log 白名单 jsonl | **监督器包住进程，白名单外不落盘** → 对话正文物理上进不了日志 | AI 排查 + 隐私合规 |

**隐私追问一句话挡**：脱敏是启动器层面的物理机制，不靠事后清洗、不靠人自觉。

### 6.2 排错打法：症状速查 + 病历本

- 10 行症状表（听不到声音→查 TTS 链路+代理劫持；不对口型→查 COMPLETE 时序；线上 404→Caddy 白名单……）
- **12 条真实踩坑病历本**（devpack/04）：Caddy 白名单 404、bundle 静默失败、部分 PUT 清空配置、dotenv 覆盖、握手竞态……每条对应修复 commit，**这就是 AI 的先验知识库**
- 通用三连：journalctl 找第一个错误锚点 → 对号病历本 → 最小复现（smoke/单测），不猜

### 6.3 AI 辅助排查三档

| 档 | 内容 | 成本 |
| --- | --- | --- |
| A（今天可用） | 脱敏日志导出 + 病历本喂给 AI 编码代理，自定位 | 零开发 |
| B（S3 期） | 诊断机器人：粘会话 ID → 自动拉日志 → 按已知模式分类 → LLM 出结论+建议命令（人保留执行权） | 2-3 天 |
| C（S4 期） | 事件流规则告警：同类错误 N 次 → LLM 压缩成一句人话推送 | 顺手 |

---

## 7. 怎样指挥 AI 干活（5 分钟）

**四板斧：**

1. **红线先立**（违反=返工）：回答必经 brain 不可绕过 / 凭据仅服务端 / 日志不落正文 / 生产禁 dev 入口
2. **先写验收标准再写码**：docs/10 每张卡先有「完成标准」列，AI 按规格生成、人按规格验收
3. **机器 gate 不商量**：单测 + 编译 + 类型检查 + 三语评测集 + ACC 编号人工登记证据（docs/07，35 项）
4. **病历本喂先验**：12 条踩坑 + 文件地图 + 数据流编号链路，Agent 开工前先读（devpack/00 就是 Agent 的上岗说明书）

**战绩背书**：GitHub Issues #9-#18——十个生产 bug（Vidu 握手竞态、计费口径、DELETE 幂等、PUT 清空配置等）全部 AI 定位+修复+单测回归，人类做的是验收。

---

## 8. 五问速答卡

| 追问 | 一句话答 |
| --- | --- |
| AI 代码质量可控吗 | 验收标准先行 → 机器 gate → 安全评测 100% 硬线 → 人工 ACC 登记，四层兜底 |
| 日志泄露隐私吗 | 白名单事件流物理脱敏，正文进不了盘 |
| 开源 License 风险 | RAGFlow=Apache 无风险；OpenViking=AGPL 进程隔离；T02 验证后二选一 |
| 钱花在哪 | 我方：百度 2,400/月（或时长包 1800/6000min）+ MiniMax 预存 500 + 服务器；客户侧：域名/ICP/公众号（另有客户配合文档） |
| 什么时候上线 | ICP 备案 1-2 个月是硬路径；开发侧知识闭环 2-3 周 → 登录 2 周 → 后台收费 2-3 周，备案下来即具备上线条件 |

---

## 附：今天会后立即动作

1. T01 + T02 并行启动（docs/10）——T02 需要：独立测试实例（4C16G，勿与语音主机混部）
2. 确认百度 11-22 续费口径（2,400 包月 vs 1,800 时长包）
3. 催前端原型文件夹（docs/14 交接要求已备好，收到即页面清点）
4. 客户侧采购并行推进（域名/ICP 是关键路径，1-2 个月）



















----





MVP：

1、前端原型（功能 —— 数字人、语音、知识库） 、视频能看

2、数字人 交互 流畅度（baidu + Minimax）

3、知识库 问答过程 正确索引 知识

​	用户端：校验回复内容是否跟周博士 话术相近

4、报告（对话之后保留下来）、对话 —— 保留用户之前聊天context（会话）



数据存储问题：

​	独立数据库（广州）；独立实例（澳门 - 分库分表 - 账务信息、会话记录）

六个问题  、云硬盘



