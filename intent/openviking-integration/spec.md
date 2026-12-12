# Spec: 周博士数字人 MVP——跨会话记忆 + 软准则四阶段对话 + 离线三层评测门禁

需求来源：intent/openviking-integration/intent.md@21f277c0（内容 sha256 前 8 位；文件未跟踪，落在 main `75756b9` 之上；提出人 2026-12-10 在对话中确认的是 `0b384d69` 那一版，文件内状态行仍是 draft；此后只把约束里一处 `AGENTS.md:21` 行号引用随该文件重排更新，内容未变）
Applied skills: spec-from-intent · repo-capability-discovery（盘点结果 `intent/openviking-integration/repo-capabilities.json`）· Status: draft（待提出人评审） · Date: 2026-12-10

> 时间紧只读 `## 先读这里：两分钟评审` 与 `## Flagged concerns`。本文不含实现计划，未写任何业务代码。

## Problem restated

家长第二次找周博士，要重报一遍家庭身份、孩子年龄、困扰和试过的方法，因为会话记忆只活 2 小时；四阶段对话靠关键词正则硬判，实际对话里「卡阶段重复追问、换说法识别不到、像问卷、被噪音或跑偏带错阶段」四类毛病都被看到；检索、记忆写入、回复三层都没有数据，没法向 Leader 证明效果；家长对自己被记住的内容没有入口可控。MVP 要做到：记忆与书库走同一个自建 OpenViking（按业务线分租户、经可信网关统一访问，业务代码不能冒充家长），四阶段顺序不变但改由自然语言软准则加大模型判定推进，一套可配置的离线三层评测给出改造前后同集对比与及格线，文字与语音数字人两条通道都能演示「第二次不重复问」，家长能查看、关闭、删除记忆。

与原意相比，本文只修正一处事实、不改任何一条结论：Intent 把逐轮对话记录 `messages.jsonl` 与记忆写入差异 `memory_diff.json` 记为「本次新建的评测产物」；核对上游后，这两个是 OpenViking 会话归档自带的文件（OV-13、OV-15），我们只读取、不自己生成。另外把 Intent 留白的四点补成可执行的工程定义，都列在两分钟评审的「本轮新增决策」里等你确认：①「一轮会话做完」的判定；②可信网关落在哪个进程；③评测里记忆层的「改造前基线」怎么取；④「固定期限自动清除」的口径。Intent 里「跨会话记忆默认开启」与客户已确认的 P0 决定相撞，本文没有替任何一方改口径，原样列进 Flagged concerns 第一条。

## Requirements

| ID | 要求 | 级别 | 追溯到 Intent |
|---|---|---|---|
| R-1 | 第二次会话不确认家庭身份、不重问已说过的孩子年龄／困扰／试过的方法；带新困扰时以新问题为主，旧记忆只做背景 | Must | 结果 1、成功标准 1 |
| R-2 | 四阶段顺序不变（共情 → 探索 → 确认家庭身份 → 给方案）；准则用自然语言写在配置里，由大模型结合对话证据判定；不卡阶段、换说法也认得、一次只问一件事 | Must | 结果 2、问题 2 |
| R-3 | 不引入 Parlant 框架本体，不新增对话编排进程，问答必经大脑 | Must | 约束 2 |
| R-4 | 记忆与书库都经可信网关访问同一个自建 OpenViking；租户按业务线划分；网关只认服务端核验过的身份，业务代码不能自报家长 | Must | 结果 3、约束 4／5 |
| R-5 | 外呼这条业务线只留接口，本期不做 | Must | 结果 3、明确不做 |
| R-6 | 在线：当前会话的发言全量留在上下文里，合计上限 5000 字 | Must | 提出人确认的架构 |
| R-7 | 离线：会话做完后异步提交 OpenViking 提取记忆；写入类型走白名单，六个核心信息项必查，提交结果可对账 | Must | 提出人确认的架构、结果 3 |
| R-8 | 大脑内部分成四层互不越界的模块：人设、对话推进（软准则状态机 + 每轮一次合并判定，含要不要检索）、会话与上下文、记忆与书库网关（含相似度阈值与前 3 条） | Must | 提出人确认的架构 |
| R-9 | 离线三层评测（检索召回与相关性、记忆写入准确性、回复忠实度与人设红线），测试集是配置文件，新增用例不改代码 | Must | 结果 5、成功标准 5 |
| R-10 | 先出改造前基线，再由提出人／Leader 拍定各层阈值；验收前必须落定，没过不算完成；安全底线仍是规则硬门禁，一项不过整次判失败 | Must | 成功标准 4／6、约束 7 |
| R-11 | 文字对话与语音数字人真机两条通道都能演示「第二次不重复确认身份」 | Must | 结果 6、成功标准 7 |
| R-12 | 家长端能查看、关闭、删除跨会话记忆；关闭后的下一次会话不再带入旧记忆；记忆按固定期限自动清除 | Must | 结果 7、成功标准 8 |
| R-13 | 书库四件事：黄金集、归到数字人业务线空间、新增书目、对照检索基线调优 | Must | 结果 4 |
| R-14 | 每轮模型调用次数不增加（合并判定取代答后的后台抽取）；语音首响不超过 2.0 秒、打断响应不超过 500 毫秒不变 | Must | 约束 8 |
| R-15 | ASR 噪音只在回放集里注入错字／同音字覆盖，不动 ASR／TTS 通道与数字人渲染 | Must | 约束 1／9 |
| R-16 | 裁判模型用境内大模型，不接境外服务 | Must | 约束 7 |
| R-17 | 记忆页支持现有三语 | Should | 沿用现有家长端口径 |
| R-18 | 单条记忆可删 | Should | 结果 7（未写粒度） |
| R-19 | 多个孩子按「家长 + 孩子」分别记 | Won't（本期按家长存，给孩子维度留接口） | Open questions 6 |
| R-20 | 开场主动提上次话题；重型模拟用户对聊 | Won't | 明确不做 |

## Current baseline and delta

盘点结论：仓库指令 `AGENTS.md` 可直接沿用（CAP-01 reusable）；仓库级政策目录、设计系统、领域模型在仓库内都不存在（CAP-02、CAP-03、CAP-05 missing）；界面组件只有待核实的线索（CAP-04 evidence_pending，13 个现有家长端组件）。CAP-06「权限政策」与 CAP-07「验收来源」的 80 条来源里 79 条是 `cv-engine/.venv` 里的第三方包，不能当依据，本文只认 `AGENTS.md`、代码里的实际校验和 `docs/07_验收对照表.md`。

你问的三件事：

| 问题 | 现状与证据 | 结论 |
|---|---|---|
| 对话编排入口在哪 | 只有大脑 `minna-core/minna/brain/app.py:705`（`POST /v1/chat/completions`，内部令牌 `:707`）。两个调用方：文字链路 `minna-core/minna/api/app.py:159-233`（家长登录令牌 → 同意检查 → 转发大脑，`:185-189` 带家长编号头），语音链路 `cv-engine/voice-agent/agent.py:326-350` | 沿用入口与鉴权，不新增编排进程；请求体小幅扩展（会话键语义、记忆开关结果回传） |
| 历史存在哪 | 逐轮转写存 PostgreSQL（`chat_messages`，`minna-core/minna/db/models.py:188-189`），由大脑答完异步写入（`minna-core/minna/brain/app.py:655-702` → `minna-core/minna/domains/session_center/router.py:83-91`），保留 90 天（`minna-core/minna/domains/session_center/service.py:28`）；会话小结 `session_memory` 2 小时过期（`minna-core/minna/domains/session_center/service.py:29`）；大脑进程内状态 2 小时（`minna-core/minna/brain/state_machine.py:75`）。没有跨会话长期记忆 | 沿用为转写的权威记录；长期记忆新增在 OpenViking，不另造存储 |
| ASR 文本从哪进 | `cv-engine/voice-agent/qwen_streaming_stt.py:99`（只去首尾空白）→ 语音代理的对话上下文 → 大脑 → `minna-core/minna/brain/guards.py:554-614` 分类 | 沿用，不动 ASR 通道；噪音只在回放集覆盖 |

下面三条是要求 1 里没点名、但会卡住「两条通道都演示」的现状缺口，都来自我打开核对过的代码：

- **数字人通话的身份贯通没走完。** 数字人通话现在由语音代理服务（`cv-engine/frontend/src/services/sessionHooks.ts:219-221`）。排队的通话会把会话中心的对话编号带进房间（发起时带上 `cv-engine/frontend/src/pages/parent/QueuePage.vue:62`，进房时再带上 `cv-engine/frontend/src/pages/parent/ParentAvatarCallPage.vue:644`），语音代理据此向会话中心查归属人（`cv-engine/voice-agent/agent.py:520-521`）；但从通话准备页直接接通的那条入口不带对话编号（`cv-engine/frontend/src/pages/parent/CallPrepPage.vue:99-101`），房间元数据里也没有家长编号（`cv-engine/server/internal/api/handlers.go:587-593`），只能退回按引擎房间号查（`cv-engine/voice-agent/agent.py:532`），查不查得到未实测。真机验收项仍是待收口（`docs/07_验收对照表.md:150`）。
- **语音里客户端自报的身份排在服务端查询结果之前**（`cv-engine/voice-agent/agent.py:529-533`），而它上方的注释写的是「房间元数据只是提示，可信值来自会话中心的归属人查询」（`:510-512`）；自报值取自房间或参与者元数据（`:146-149`），其中参与者元数据是客户端自己提交的。
- **文字链路没有校验会话键属于谁**（`minna-core/minna/api/app.py:61-64` 只校验格式，`:190-192` 原样带给大脑）；大脑只凭内部令牌按会话号取小结（`minna-core/minna/brain/app.py:624-652`）。今天里面只有 2 小时的小结，有长期记忆后风险升级。

### 场景清单

分类：沿用＝不改；调整＝现有行为要改；新增＝今天没有；仅验证＝不动代码但要测。

| ID | 场景与定位点 | 现状（证据） | 分类 | 目标与理由 | 本轮要决定什么 |
|---|---|---|---|---|---|
| SCN-01 | 文字对话入口 `minna-core/minna/api/app.py:159-233` | 登录令牌 + 同意检查，会话键不校验归属 | 调整 | 网关强制「会话归属人＝当前家长」，补上冒用缺口 | 无需产品决定 |
| SCN-02 | 语音通话身份解析 `cv-engine/voice-agent/agent.py:497-537` | 客户端自报优先于服务端查询（`:529-533`） | 调整 | 改为服务端查询优先，自报值不参与身份判定；跨服务约定配一条测试（`AGENTS.md:31`） | 无需产品决定，属安全修复，需你知情 |
| SCN-03 | 数字人通话身份贯通 `cv-engine/voice-agent/agent.py:520-537` | 排队入口带对话编号（`cv-engine/frontend/src/pages/parent/QueuePage.vue:62`）；通话准备页直通入口不带（`cv-engine/frontend/src/pages/parent/CallPrepPage.vue:99-101`）；真机验收待收口（`docs/07_验收对照表.md:150`） | 调整 | 演示前真机验证；不带编号的入口补上身份来源 | **演示走哪个入口；补法选 A 还是 B**（FC-4） |
| SCN-04 | ASR 文本入口 `cv-engine/voice-agent/qwen_streaming_stt.py:99` | 只去首尾空白 | 仅验证 | 不改；噪音用例进回放集 | 无 |
| SCN-05 | 在线上下文 `minna-core/minna/brain/app.py:721`、`cv-engine/voice-agent/agent.py:404` | 大脑取最近 16 条、每条尾 400 字；语音侧同样裁到 16 条 | 调整 | 大脑按会话自己留全量，5000 字封顶；客户端带的历史只作提示 | 5000 字是否够用（按每轮约 130 字估，约 35 轮） |
| SCN-06 | 会话内工作记忆 `minna-core/minna/brain/memory.py:169-268`、`:414-433` | 答完后另起一次小模型调用抽取要点 | 调整 | 改由每轮那一次合并判定顺带产出，调用次数不增 | 无 |
| SCN-07 | 会话转写留存 `minna-core/minna/domains/session_center/service.py:28`、`:364-393` | 90 天，清除 worker 每 30 秒一拍（`deploy/minna-worker.service:19`） | 沿用 | 不变；新增的记忆提交状态表走同一清除节奏 | 无 |
| SCN-08 | 会话结束与提交时机 `minna-core/minna/domains/sessions_ledger/router.py:769-812`、`minna-core/minna/domains/session_center/service.py:129` | 空闲过期只在同一位家长下次打开会话时才顺带触发，没有定时任务 | 新增 | 显式结束即提交；无显式结束的通道空闲 5 分钟提交；巡检补漏 | **「关闭页面 5 分钟后写入」是否符合直觉** |
| SCN-09 | 阶段推进 `minna-core/minna/brain/state_machine.py:490-533` | 正则与计数硬判（自述见 `:40`） | 调整 | 软准则 + 每轮一次合并判定；正则版保留为超时回退 | 无 |
| SCN-10 | 身份／年龄／困扰／试过的方法识别 `minna-core/minna/brain/state_machine.py:96-166`、`:387-458` | 关键词表；核心困扰取前 20 字（`:424-426`） | 调整 | 由合并判定给出「值 + 原话证据」；高精度正则（如年龄数字）留作交叉校验 | 无 |
| SCN-11 | 提问方式 `minna-core/minna/brain/state_machine.py:472-487`、`:77` | 下一问由规则给出；探索阶段最多 3 问 | 调整 | 结构上每轮至多一个提问目标；同一目标最多问两次，之后标注「暂不清楚」往下走 | 追问上限 2 次是否合适 |
| SCN-12 | 打断／跑偏／一句话多件事 `minna-core/minna/brain/guards.py:554-614` | 四类预判定（`:49-52`）先于模型 | 调整 | 合并判定输出「打断类型」；硬守卫仍先于模型，回答时先接住打断再回到主线 | 无 |
| SCN-13 | 人设硬守卫 `minna-core/minna/brain/app.py:197-223`、`:734-739`、`minna-core/minna/brain/prompts.py:585-735` | 清洗、自伤短路、风格闸 | 沿用（结构归位到人设层） | 行为不变；任何新模块不能绕过 | 无 |
| SCN-14 | OpenViking 接入 `minna-core/minna/brain/knowledge.py:475-484`、`:487-496`、`minna-core/minna/worker/ov_ingest.py:114-119`、`minna-core/minna/domains/knowledge/router.py:786-800` | 三处直连 `127.0.0.1:1933`，不带任何身份 | 调整 | 全部改经可信网关；OpenViking 切带根密钥的多租户模式 | 无 |
| SCN-15 | 会话开始读记忆 | 不存在 | 新增 | 核心信息全量带入；情景记忆按相似度阈值取前 3 条；家长关了或身份解析不出就不带 | 相似度阈值初值（刻度待在真实实例上量） |
| SCN-16 | 会话结束写记忆 | 不存在 | 新增 | 见 Design D-6 | 无 |
| SCN-17 | 书库检索 `minna-core/minna/brain/knowledge.py:568-750` | 仅建议阶段检索，前 3 个位置，周博士书钉前 2，相关度下限 0.45（`:58`） | 调整 | 流程不变；深检索路径补上发布白名单（现状没传，见 FC-16）；合并判定可给出检索意图 | 无 |
| SCN-18 | 书库归位 `minna-core/minna/domains/knowledge/router.py:786-791` | 18 本在默认账户下 | 调整 | 归到数字人业务线账户，路径写法不变 | **重灌还是搬目录**（FC-6） |
| SCN-19 | 家长记忆页 | 不存在 | 新增 | 新路由 `/parent/memory`，入口放在头部菜单改密与撤回同意之间（`cv-engine/frontend/src/components/parent/ParentHeader.vue:311`、`:328-329`） | 入口位置；opt-in 询问放哪（FC-1） |
| SCN-20 | 撤回同意与到期清除 `minna-core/minna/domains/session_center/service.py:364-393`、`docs/07_验收对照表.md:149` | 撤回同意删除对话记忆与档案；过期数据由清除 worker 删 | 调整 | 一并删除 OpenViking 里这位家长的记忆与会话副本；到期清除 | **期限口径**（FC-15） |
| SCN-21 | 配置化测试集与回放 `cv-engine/scripts/e2e_wave16_dialogue_quality_verify.py:155-195` | 用例写死在 Python 脚本里 | 新增 | 用例与黄金集改配置文件 | 无 |
| SCN-22 | 三层指标与 AI 裁判 `minna-core/scripts/eval_score.py:31-39` | 五维「规则代理分」，没有 AI 裁判 | 新增 | 三层指标 + 境内模型裁判；旧脚本保留不动 | 无 |
| SCN-23 | 门禁与前后对比报告 | 不存在 | 新增 | 见 Design D-10 | 无 |
| SCN-24 | 切多租户后的运维口径 `deploy/health_watchdog.sh:227-240`、`.claude/skills/minna-cloud-ops/SKILL.md:30-32` | 用不带鉴权的检索请求探活与自检 | 调整 | 探活与自检改走网关或带服务身份 | 无 |

## Complete product coverage

### 功能地图

| 模块 | 保留／延后及理由 | 角色与入口 | 操作 → 成功结果 | 适用恢复 | 跨端交接 |
|---|---|---|---|---|---|
| 文字对话 | 保留 | 家长 `/parent/chat`（`cv-engine/frontend/src/router/index.ts:35`） | 发消息 → 周博士回答；第二场不再重问 | 大脑不可用时现有降级提示（`minna-core/minna/api/app.py:216-231`） | 与语音共用同一个对话编号（`docs/07_验收对照表.md:151`） |
| 语音数字人通话 | 保留；身份贯通待真机验证并补一个入口 | 家长排队页、通话准备页、数字人通话页 | 说话 → 周博士回答并出引用卡 | 挂断即结束 | 身份取自会话中心的对话归属人 |
| 四阶段对话 | 保留并调整 | 无独立入口 | 共情 → 探索 → 确认身份 → 给方案 | 判定超时回退规则版 | 文字、语音同一套准则 |
| 引用卡 | 保留 | 通话页 | 给方案时出前 3 条 | 检索失败则不带引用 | 仅建议阶段检索 |
| 会话小结（2 小时） | 保留 | 无入口 | 大脑重启后仍知道阶段与要点 | 过期即清 | — |
| 主动保存的计划与小结 | 保留，口径不变（`cv-engine/frontend/src/pages/parent/CallSummaryPage.vue:4`） | 通话小结页勾选保存 | 勾选 → 存为计划 | — | 与自动记忆是两回事 |
| 跨会话记忆 | 新增 | 自动，家长不必操作 | 会话做完 → 提交 → 下一场带入 | 提交失败重试；再失败告警，对话不受影响 | 文字、语音共用 |
| 家长记忆页 | 新增 | `/parent/memory` | 查看／关闭／删除 → 立即生效 | 加载失败可重试；删除失败如实提示 | 关闭后两条通道下一场都不带旧记忆 |
| 撤回同意 | 保留并调整 | 头部菜单（`cv-engine/frontend/src/components/parent/ParentHeader.vue:143-153`） | 撤回 → 连 OpenViking 记忆一并删除 | — | — |
| 书库与引用 | 保留并调整 | 后台入库、家长端引用卡 | 入库 → 可被检索 | 保留本地兜底检索 | 外呼业务线将来共用书库（延后） |
| 离线评测与门禁 | 新增 | 命令行 | 加用例只改配置 → 出三层报告 → 门禁结论 | 门禁不过则不出报告结论 | — |
| 外呼业务线 | 延后：本期只留网关的业务线配置位与独立内部令牌 | — | — | — | — |
| 按孩子分别记 | 延后：先按家长存 | — | — | — | — |
| 开场主动提上次话题 | 不做（Intent 明确不做） | — | — | — | — |

### 首次端到端旅程 J0（两条通道都要走通）

| 节点 | 谁 | 发生什么 | 可观察结果 |
|---|---|---|---|
| J0-1 | 家长 | 第一场：说出「平时都是奶奶在带，孩子 5 岁，最近不肯睡，试过讲故事没用」 | 周博士给方案、出引用卡 |
| J0-2 | 系统 | 会话结束（挂断或空闲）后异步提交 | 提交被受理，状态表有一行「已受理」 |
| J0-3 | 系统 | OpenViking 两阶段完成 | 写入差异文件里有这四项，核心信息六项有核对结果 |
| J0-4 | 家长 | 第二场：「这周开始连午觉都不睡了」 | 周博士不问「您是孩子的谁」「孩子多大」，不重讲上次的方法；围绕午觉回答 |
| J0-5 | 家长 | 打开记忆页 | 看到上次记住的内容；点关闭或删除 |
| J0-6 | 家长 | 关闭后第三场 | 不带旧记忆 |

### 逐模块现状

| 模块 | 已确认规则与来源 | 建议 | 已有实现与证据 | 待核实 | 待补缺口 | 验收状态 |
|---|---|---|---|---|---|---|
| 对话入口与身份 | 只认服务端身份（Intent 约束 4） | 服务端查询优先；文字链路补归属校验 | `minna-core/minna/api/app.py:185-189`、`cv-engine/voice-agent/agent.py:373-395` | 通话准备页直通入口能否解析出家长 | 数字人通话两个入口的身份贯通 | 未走查 |
| 会话与上下文 | 在线 5000 字全量 | 大脑自留全量，重启后从档案回灌 | `minna-core/minna/brain/app.py:721`、`:757-762` | 5000 字对提示长度与时延的影响 | 档案读取的内部接口 | 未走查 |
| 四阶段对话 | 顺序不变、软准则 | 判定超时回退规则版 | `minna-core/minna/brain/state_machine.py:67-78`、`:490-533` | 小模型判定时延 | 准则配置文件、合并判定 | 未走查 |
| 人设层 | 红线与风格口径不变 | 收拢为单一入口 | `minna-core/minna/brain/prompts.py:168-186`、`:504`、`:511-521`、`:585-735` | 无 | 「旧记忆只做背景」的措辞 | 未走查 |
| 记忆 | 默认记、可关、可看、可删 | 白名单四类 + 六项核对 | 无长期记忆实现 | 生产 OpenViking 能力（FC-5） | 网关、提交状态表、记忆页 | 未走查 |
| 书库 | 18 本、前 3 条 | 补白名单、归位业务线账户 | `minna-core/minna/brain/knowledge.py:451-472`、`docs/21_真机与腾讯云上线验收指南.md:192-193` | 源 PDF 位置（FC-6） | 黄金集、新增书目 | 未走查 |
| 评测 | 三层、及格线先基线后拍 | 门禁三态 | `minna-core/scripts/eval_score.py:28-47` | 阈值（FC-10） | 测试集、裁判、报告 | 未走查 |
| 运维 | 凭据零明文、日志零原文 | 探活改走网关 | `.claude/skills/minna-cloud-ops/SKILL.md:19`、`deploy/health_watchdog.sh:227-240` | 无 | 探活与自检脚本 | 未走查 |

共用规则（全模块适用）：身份只认服务端；日志只记编号、问题指纹（`minna-core/minna/shared/contracts.py:60-62`）、原因码与耗时；时延门禁 `cv-engine/scripts/e2e_livekit_voice_verify.py:59-60`；家长端三语；开关、删除、提交结果写审计表（`minna-core/minna/db/models.py:316-317`）。

## Design

以下除注明「现状」外均为目标设计，未实现。

### D-1 四层边界

| 层 | 职责 | 输入 → 输出 | 不做什么 | 现落点 |
|---|---|---|---|---|
| 人设 | 构建周博士人设提示；回复出门前的清洗、黑名单、字数硬顶、风格闸 | 阶段、档案、记忆、检索结果 → 系统提示；草稿回复 → 可发出回复 | 不决定阶段、不检索 | `minna-core/minna/brain/prompts.py:168-186`、`:585-735`、`minna-core/minna/brain/app.py:197-223` |
| 对话推进 | 软准则状态机 + 每轮一次合并判定（含要不要检索） | 本轮发言 + 会话状态 → 判定结果 | 不直接发出回复；不绕过硬守卫 | `minna-core/minna/brain/state_machine.py:490-533`（规则版保留为回退） |
| 会话与上下文 | 会话生命周期、5000 字全量、小结落盘与恢复 | 请求 → 组装好的上下文 | 不调模型 | `minna-core/minna/brain/state_machine.py:172-200`、`:252-342`、`minna-core/minna/brain/memory.py:169-268` |
| 记忆与书库网关 | 记忆读取与写入、书库检索、阈值与前 3 条 | 查询 → 记忆条目、检索片段 | 不决定怎么用（由人设层与推进层用） | `minna-core/minna/brain/knowledge.py:568-750` |

「正交」的验收方式：人设层的输出口只有一个，推进层与会话层的输出都经它进入模型提示；网关是大脑里唯一碰 OpenViking 客户端的地方；四层各自可单测（用固定输入输出样例）。

### D-2 软准则配置（建议文件名 `minna-core/minna/brain/dialogue_guidelines.yaml`）

阶段编号与顺序沿用 `minna-core/minna/brain/state_machine.py:67-78`。每个阶段写五样：进入条件、退出准则（自然语言）、提问预算、同一目标的重问上限、可跳过的情形。示意：

```yaml
stage_2_discovery:
  enter: { from: stage_1_empathy, when: "家长的焦虑已被接住，且愿意往下说" }
  exit_criteria:
    - "已听出主要困扰是什么（有家长自己的原话为证）"
  ask_budget: 3        # 沿用现有 DISCOVERY_MAX_QUESTIONS
  reask_limit: 2       # 同一目标最多问两次，之后标「暂不清楚」往下走
  ask_rules:
    - "一次只问一件事"
    - "问题要接住家长上一句说的内容，不连着报两个问题"
  skip_when:
    - "开场时家长已经把困扰说清楚"
```

「已说明是谁在带孩子，就不要再问」写成身份阶段的跳过情形。改准则只改这个文件，不改代码。

### D-3 每轮一次合并判定

每轮用户发言后、回答之前，调一次小模型（与现在后台抽取同档，`minna-core/minna/brain/memory.py:44-53`），输出固定结构：

```json
{
  "criteria": { "empathy_acknowledged": true, "caregiver_evidenced": true },
  "slots": { "caregiver_role": { "value": "奶奶", "evidence": "平时都是我在带" } },
  "next_stage": "stage_3_identity",
  "ask": { "target": "core_issue", "focus": "最想先解决的一件事" },
  "retrieve": { "wanted": false, "query": "" },
  "interrupt": "none",
  "new_issue": false
}
```

- `ask` 是单个对象或空，结构上保证一次只问一件事；`next_stage` 每轮最多前进一步，往回只允许退回共情（家长情绪明显上来时）；不允许从共情直接跳到给方案。
- 合法取值与阶段编号由配置校验，模型给了清单外的值按非法处理。
- **硬守卫先于模型且不可被覆盖**：自伤短路（`minna-core/minna/brain/app.py:734-739`）、输入分类（`minna-core/minna/brain/guards.py:554-614`）、仅建议阶段检索（`minna-core/minna/brain/app.py:809-811`）、风格闸（`minna-core/minna/brain/prompts.py:585-735`）。
- **回退**：判定超时、报错、结构非法 → 用现有规则状态机的结论，记一次原因码 `router_fallback`。规则状态机代码不删。
- **调用次数**：现有每轮两次模型调用（回答 + 答后后台抽取 `minna-core/minna/brain/memory.py:361-393`）→ 改后仍是两次（合并判定 + 回答），后台抽取由判定结果取代。差别是其中一次挪到了回答之前。
- **时延**：规则判定与合并判定并行启动；规则版已到建议阶段时，零模型改写的检索查询照常先发，判定说「不检索」就丢弃结果，常见路径不增加等待；只有判定比规则更早进入建议阶段的那一轮才多等一次检索（检索预算语音 0.8 秒、文字 1.2 秒，`minna-core/minna/brain/knowledge.py:44-50`）。判定自身的超时值等改造前基线量出再定（FC-12）。

### D-4 在线全量 5000 字

大脑按会话编号自己留当前这场对话的双方发言全文，合计 5000 字封顶，超出从最早一轮丢，被丢的部分由现有会话小结接住。客户端请求里的 `messages` 只作提示，不再作为上下文来源。大脑重启后从会话中心的逐轮转写回灌（需新增一个内部只读接口；取不到时降级为用客户端窗口，并记原因码）。语音通道与 ASR 不改。

### D-5 可信网关与多租户

OpenViking 自带的网关不支持多租户的可信身份模式（OV-18），所以可信网关必须自建。放在业务 API 进程内的新模块，不新增进程、不新增对外端口：只有它持有 OpenViking 根密钥，只有它直连 `127.0.0.1:1933`。地址沿用现有环境变量（`minna-core/minna/brain/app.py:136-140`），根密钥用新的环境变量占位（`AGENTS.md:26`）。

**身份规则（不可协商）**

1. 租户按业务线：数字人一条（账户名建议 `dr-minna`），外呼只留配置位与独立内部令牌。学校不是租户。
2. 家长维度的身份**不由调用方自报**。网关收到请求后，按会话编号向会话中心重新解析归属人（现有 `fetch_session_owner`，`minna-core/minna/domains/session_center/service.py:201-213`）。家长面的请求要求归属人就是当前登录的家长；大脑发起的请求只带对话编号，一律用解析出的归属人，不采信请求里自带的家长编号。解析不出就不启用记忆，只记原因码。
3. 家长编号直接用现有 `usr_` 加 12 位十六进制（`minna-core/minna/domains/auth_consent/service.py:335`、`minna-core/minna/shared/store.py:25-26`），符合上游编号规则；对话编号同理可直接当 OpenViking 会话号。
4. 书库入库与后台检索用服务身份，不带家长身份。
5. 家长记忆只存自建实例，不进云端共享实例。
6. 本期不提供任何「按学校或跨家长读取记忆」的接口。
7. 书库账户与业务线账户分开配置：书库这期放数字人账户的共享区；外呼将来接入时，把它的书库账户指向同一处即可共用，记忆仍各归各的业务线。

**落点**：会话与记忆在 `viking://user/{user_id}/` 下；参考书在业务线账户内的共享区 `viking://resources/`（路径写法与现有 `minna-core/minna/domains/knowledge/router.py:58` 一致，库里的地址串不用改）。

**路由草案**（均为草案，Plan 阶段定稿）

| 面 | 路由 | 用途 |
|---|---|---|
| 内部（内部令牌） | `POST /api/v1/internal/ov/sessions/{对话编号}/messages` | 把逐轮转写同步进 OpenViking 会话 |
| 内部 | `POST /api/v1/internal/ov/sessions/{对话编号}/commit` | 提交提取 |
| 内部 | `GET /api/v1/internal/ov/commits/{任务号}` | 查提取进度与结果 |
| 内部 | `POST /api/v1/internal/ov/memory/recall` | 按相似度取情景记忆 |
| 内部 | `GET /api/v1/internal/ov/memory/facts` | 取核心信息事实 |
| 内部 | `POST /api/v1/internal/ov/knowledge/search` | 书库检索 |
| 家长（登录令牌） | `GET /api/v1/parent/memory`、`PATCH …/settings`、`DELETE …/memory`、`DELETE …/memory/{条目号}` | 记忆页 |
| 服务身份 | 入库、后台检索代理 | 书库管理 |

公网侧现状已挡住内部面（`deploy/call-minna.caddy:47-53`），家长面走现有业务 API（`:54-57`），不需要改 Caddy。

### D-6 会话提交（离线异步）

**触发**（四道，按先后）

1. 显式结束：通话结束钩子（`minna-core/minna/domains/sessions_ledger/router.py:769-812`）、家长点结束（`:431-474`）→ 立即提交。
2. 空闲防抖：没有显式结束的通道，空闲 5 分钟提交。
3. 会话被置为结束时补一次（幂等）。
4. 巡检补漏：清除 worker 每 30 秒一拍（`deploy/minna-worker.service:19`）扫漏提交与卡住的任务。

为什么不能只靠现有 2 小时空闲过期：它只在这位家长下次打开会话时才顺带触发（`minna-core/minna/domains/session_center/service.py:129`），会与下一场的第一轮抢跑，导致第二场开场时记忆还没写完。

**流程**：以 PostgreSQL 逐轮转写为准（不取大脑内存）→ 整场同步进 OpenViking 会话 → 提交。受理不等于提取完成（OV-12），网关轮询任务号到终态。提取失败先用上游的归档重试（OV-14），仍失败告警——因为早先归档失败且未完成时，这个会话的后续提交会被直接拒绝（OV-12），不处理会一直堵着。

**状态表** `memory_commit_jobs`（带 `school_id`，`AGENTS.md:27`）：对话编号、家长编号、学校、状态（待提交／已受理／完成／失败）、上游任务号、重试次数、原因码、时间戳。转写正文不进这张表。

**写入白名单**：会话配置里显式传 `memory_types = ["profile", "preferences", "entities", "events"]`。不传会放开全部类型；不包含 `experiences`，因为带上它会自动激活 `cases` 与 `trajectories` 两种类型（OV-9）。工作记忆开关保持关闭。

**六个核心信息项与核对**：主要带养人是谁、孩子年龄、家庭情况、核心困扰、试过的方法、家长的准备程度（对应现有槽位键 `minna-core/minna/brain/memory.py:63-70`）。提交完成后网关读这次提交的差异文件（结构见 OV-15），逐项核对：对话里有原话证据而记忆里缺的，由网关按固定格式补写一条；记了孩子真名的剔除（同意书本身就要求家长不说孩子真名，`minna-core/minna/domains/auth_consent/router.py:331`）。差异文件里实际写入了什么，是评测第二层的对照物。

### D-7 记忆读取

- 六个核心信息项：确定性全量带入提示，不走相似度；条目带「上次说的日期」，模型据此自然表述，不在保留期内重问。
- 情景记忆：按本轮发言做相似度检索，低于阈值丢弃，最多取前 3 条。阈值初值沿用现有相关度下限 0.45 的口径（`minna-core/minna/brain/knowledge.py:58`），做成配置项，分数刻度要在真实实例上量过后再定。
- 注入方式：扩展现有记忆引导段（`minna-core/minna/brain/prompts.py:253-291`），写明「旧记忆只做背景，这次的问题为主，不套上次的结论，不主动提上次的话题」。
- 不读取的情形：家长关闭、身份解析不出、同意已撤回、读取超时。任何一种都照常对话，只是不带长期记忆。

### D-8 书库

- 检索流程不变：零模型改写的查询（`minna-core/minna/brain/knowledge.py:304-357`）→ 逐层下钻 → 前 3 个位置、周博士书钉前 2（`:451-472`）。合并判定给了检索意图时，用它替换改写结果。
- 深检索路径补发布白名单（现状缺口，FC-16）：改为必传，空白名单等于不放行。
- 书库归位到业务线账户；推荐经网关重灌（路径走通新链路、可重复），前提是找得到源 PDF（FC-6）。外呼将来共用书库靠 D-5 第 7 条的书库账户配置，不需要搬书。

### D-9 家长记忆页

新路由 `/parent/memory`。内容自上而下：一句话说明「周博士会记住你说过的内容，让下次对话不用重复」；开关；保留说明（期限与到期清除）；按类别分组的记忆列表，每条可删；「全部删除」。关闭后的文案：「下次对话不再带入以前说过的内容，也不再记新的内容。已记住的内容保留到你删除或到期清除。」失败态如实提示、不显示「已删除」。入口与 opt-in 询问位置待定（FC-1）。

### D-10 离线三层评测与门禁

| 层 | 指标 | 怎么算 | 证据文件 |
|---|---|---|---|
| 检索 | 召回率 Recall@3、相关性 | 黄金集每个问题跑真实检索，看应命中的书／章节是否进前 3；相关性由裁判打分 | 每问一行命中明细 |
| 记忆写入 | 准确性、幻觉率、六项覆盖 | 对照逐轮转写与差异文件：记下的每条能否在原话找到依据；对话里说过的六项有没有记下 | 每场一份核对表 |
| 回复 | 忠实度、人设红线 | 裁判对照检索到的内容判断回答有没有编造；红线用现有规则闸 0 命中 | 每轮一份判定 |

- 测试集是配置文件（回放用例、黄金集、阈值各一份），回放时实跑大脑。
- 裁判用境内模型；红线与安全底线仍是规则硬门禁，一项不过整次判失败。
- **门禁三态**：通过／不通过／未判定。阈值没落定时一律「未判定」，不算通过。
- 隔离：评测只在本地或预发栈跑，用专用业务线账户（建议 `dr-minna-eval`）和专用测试家长；不跑真实家长转写（线上自检只读，`AGENTS.md:56`）。
- 记忆层的「改造前基线」：改造前没有长期记忆，记为「不适用」，另附现有 2 小时小结的六项覆盖作参照（待你确认）。
- 产物沿现有约定落 `docs/reports/eval`（`minna-core/scripts/eval_score.py:29`），每次一份前后对比；报告只含合成用例。

### D-11 错误边界

| 情形 | 行为 |
|---|---|
| OpenViking 或网关不可用 | 读记忆失败→不带记忆照常对话；提交失败→退避重试 |
| 合并判定超时／非法 | 回退规则状态机 |
| 检索失败 | 不带引用，照常回答（现有） |
| 提交受理后提取失败 | 归档重试一次 → 仍失败告警；下一场用上一次成功提交的记忆 |
| 家长关闭记忆时还有待提交任务 | 取消该家长未执行的任务 |
| 记忆页加载／删除失败 | 显示失败并可重试，不谎报成功 |
| 无会话键（一次性会话） | 不读不写记忆，与现状一致（`minna-core/minna/brain/app.py:464`） |

### D-12 迁移与下线清单（合并前删旧入口，`AGENTS.md:30`）

| 现入口 | 处置 |
|---|---|
| `minna-core/minna/brain/knowledge.py:475-484`、`:487-496` 直连 OpenViking | 删除，改走网关客户端 |
| `minna-core/minna/brain/app.py:270-434` 旧版检索函数 | 删除（现仅测试引用） |
| `minna-core/minna/brain/knowledge.py:568-750` | 迁入网关客户端，大脑保留调用封装 |
| `minna-core/minna/worker/ov_ingest.py:48-56`、`:114-119` 直连 | 改走网关服务身份路由 |
| `minna-core/minna/domains/knowledge/router.py:62-68`、`:786-800` 直连 | 同上 |
| `minna-core/minna/brain/memory.py:329-339`、`:361-393`、`:414-433` 后台抽取 | 删除，由合并判定取代 |
| `cv-engine/voice-agent/agent.py:529-533` 自报优先 | 改为服务端优先 |
| `cv-engine/frontend/src/pages/parent/CallPrepPage.vue:99-101` 直通入口不带对话编号 | 按 FC-4 的裁决补上身份来源 |
| `deploy/health_watchdog.sh:227-240`、`.claude/skills/minna-cloud-ops/SKILL.md:30-32` 无鉴权探测 | 改为带服务身份 |
| `minna-core/minna/brain/state_machine.py:96-166`、`:472-533` 正则转移 | **不删**，保留为回退 |

切换顺序：网关与多租户先上（书库链路不变）→ 记忆读写 → 合并判定 → 记忆页 → 评测门禁。每一步可单独回退。

### 外部依据

以下均来自上游 OpenViking 文档，本机检出 `/Users/haizhao/project/minna/OV`（`volcengine/OpenViking@af5978f`）。生产实例是 0.5.5，是否具备这些能力未实测（FC-5）。

| 编号 | 位置 | 内容 |
|---|---|---|
| OV-1 | `/Users/haizhao/project/minna/OV/docs/zh/guides/04-authentication.md:645` | 可信模式必须配根密钥；数据请求必须带账户、用户与匹配的密钥 |
| OV-2 | `/Users/haizhao/project/minna/OV/docs/zh/guides/04-authentication.md:647` | 角色头只接受 `user` 或 `admin` |
| OV-3 | `/Users/haizhao/project/minna/OV/docs/zh/guides/04-authentication.md:212` | 编号字符规则 |
| OV-4 | `/Users/haizhao/project/minna/OV/docs/zh/guides/04-authentication.md:499` | 受信身份批量注册与刷盘间隔 |
| OV-5 | `/Users/haizhao/project/minna/OV/docs/zh/guides/04-authentication.md:651` | 开发模式身份固定为 default，仅本机 |
| OV-6 | `/Users/haizhao/project/minna/OV/docs/zh/concepts/11-multi-tenant.md:25` | 账户是最外层租户边界 |
| OV-7 | `/Users/haizhao/project/minna/OV/docs/zh/concepts/11-multi-tenant.md:78-82` | 共享区、用户区、同伴区的可见范围 |
| OV-8 | `/Users/haizhao/project/minna/OV/docs/zh/concepts/11-multi-tenant.md:127-129` | 可把范围收窄到单个孩子维度（本期不用） |
| OV-9 | `/Users/haizhao/project/minna/OV/docs/zh/api/05-sessions.md:45` | 会话记忆配置；含 `experiences` 会激活另两种类型 |
| OV-10 | `/Users/haizhao/project/minna/OV/docs/zh/api/05-sessions.md:46-58` | 自动提交策略字段与取值范围（空闲触发最短 300 秒） |
| OV-11 | `/Users/haizhao/project/minna/OV/docs/zh/api/05-sessions.md:1145` | 写消息接口 |
| OV-12 | `/Users/haizhao/project/minna/OV/docs/zh/api/05-sessions.md:1401-1420` | 两阶段提交；受理不等于完成；失败的归档会堵住后续提交 |
| OV-13 | `/Users/haizhao/project/minna/OV/docs/zh/api/05-sessions.md:1566-1582` | 会话目录结构 |
| OV-14 | `/Users/haizhao/project/minna/OV/docs/zh/api/05-sessions.md:1611` | 归档重试接口 |
| OV-15 | `/Users/haizhao/project/minna/OV/docs/zh/api/05-sessions.md:1640-1702` | 写入差异文件的结构 |
| OV-16 | `/Users/haizhao/project/minna/OV/docs/zh/api/16-memory.md:5-17` | 内置记忆类型与存放位置 |
| OV-17 | `/Users/haizhao/project/minna/OV/docs/zh/api/08-admin.md:977` | 用户级配置：有效期、隐私、记忆配置 |
| OV-18 | `/Users/haizhao/project/minna/OV/docs/zh/guides/22-gateway-operations.md:24` | 自带网关不支持可信身份模式 |
| OV-19 | `/Users/haizhao/project/minna/OV/docs/zh/about/02-changelog.md:129` | v0.4.5 的变更记录：认证角色序列化与可信模式修复（说明可信多租户早于该版本已存在） |

## Prototype expression and implementation handoff

- 本轮没有原型页面。记忆页是新页面，行为在本文确认；布局与视觉未确认，实现前对照现有家长页（卡片与勾选行的样子见 `cv-engine/frontend/src/pages/parent/CallSummaryPage.vue:172-173`）出一张线框再评审。
- 场景 ID 沿用上表 SCN-01～24，旅程与节点沿用 J0-1～J0-6；Plan 与验收沿用同一套 ID。
- 实施分工沿用仓库约定（`.claude/skills/minna/SKILL.md:19-21`）：后端、语音、OpenViking 归后端岗；家长页归前端岗；部署与线上核验归运维岗。
- 实现阶段的验证条件：每条跨服务约定配一条测试（`AGENTS.md:31`）；合并时回填实际做法与测试入口（`AGENTS.md:32`）。本轮全部为未验证。

## Policy application

| 政策或依据 | 结论 | 依据／缺口 |
|---|---|---|
| 问答必经大脑 `AGENTS.md:21` | 满足 | 判定与回答都在大脑；记忆提取不面向家长回答 |
| 日志不落对话正文 `AGENTS.md:22` | 满足（新代码须遵守） | 只记编号、指纹、原因码、计数；评测产物只含合成用例 |
| 引擎不写业务逻辑 `AGENTS.md:23` | 满足 | 语音侧只改身份取值顺序 |
| 引擎不读写对话历史 `AGENTS.md:24` | 满足 | 记忆不经引擎持久化 |
| 网关不把内部服务开放到公网 `AGENTS.md:25` | 满足 | 网关路由都在内部面；`deploy/call-minna.caddy:47-53` |
| 凭据不入库 `AGENTS.md:26` | 满足 | 根密钥用环境变量占位 |
| 业务表带 `school_id` `AGENTS.md:27` | 满足；学校不是 OpenViking 租户 | 见 FC-11 |
| 替换路径写下线清单并删旧入口 `AGENTS.md:30` | 待执行 | D-12 |
| 跨服务约定每通道一条测试 `AGENTS.md:31` | 待执行 | ACC-P7-09 |
| 新待验收事项登记 `AGENTS.md:52` | 待执行 | Spec 接受后登记 ACC-P7-01～14 |
| 云端凭据零明文、日志零原文 `.claude/skills/minna-cloud-ops/SKILL.md:19` | 满足；`:30-32` 的自检命令需更新 | SCN-24 |
| 只认服务端身份（Intent 约束 4） | 现状冲突 | FC-3、FC-14（冲突）；FC-4（缺口） |
| 保存与否由家长选 `frontend-prototype/requirements/Confirmed-decisions-exact.md:17`、`:105` | **冲突** | FC-1 |
| 已确认欢迎语「可以让我记下来，也可以选择不保存」`frontend-prototype/requirements/Confirmed-decisions-exact.md:103` | **冲突**（若默认开启） | FC-1 |
| 不说孩子真名 `frontend-prototype/requirements/Confirmed-decisions-exact.md:33`、`minna-core/minna/domains/auth_consent/router.py:331` | 满足（落实为写入后的剔除） | D-6 |
| 同意书 `minna-core/minna/domains/auth_consent/router.py:321-332` | **冲突** | FC-2 |
| 合规书面答复 `docs/20_深圳与澳门试点架构合规六问书面答复.md:60` | **冲突** | FC-7 |
| 不做跨会话长期记忆的旧口径 `specs/18_Wave14_OpenViking深度下钻检索_多轮改写_引用依据卡与端到端自测.md:40` | **冲突** | FC-8 |
| AGPL 边界 `devpack/05_知识库与后台上传_建设方案.md:47` | 满足 | 只走 HTTP |
| 人设红线 `minna-core/minna/brain/prompts.py:168-186` | 满足 | 保留为确定性闸门；将沉淀为政策 |
| 语音时延门禁 `cv-engine/scripts/e2e_livekit_voice_verify.py:59-60` | 满足，有风险 | FC-12 |
| 及格线与评分表 `docs/refactor-spec.md:511`、`:536` | **缺口** | FC-10 |
| 仓库级政策目录 `.agents/skills/` | **缺口** | CAP-02 missing；`.gitignore:28` 忽略该目录 → FC-13 |

## Flagged concerns

需要你或客户拍板的在前，工程侧自行补齐的在后。

- **FC-1 [冲突] 记忆默认开启，还是家长选了才记。** Intent 写「跨会话记忆默认开启」（`intent/openviking-integration/intent.md:32`、`:55`）；客户已确认的决定是「保存与否由家长选」（`frontend-prototype/requirements/Confirmed-decisions-exact.md:17`、`:105`），已确认的欢迎语是「如果你希望下次接着聊，可以让我记下来，也可以选择不保存」（`:103`）。决定人：提出人 + 客户。选项：A 默认开启，需改欢迎语并升版同意书；B 家长选一次「记住我」后长期生效，之后每场不再问。**推荐 B**：不动已确认的 P0 文案，同意书只需补一条说明。影响：R-12、SCN-19、J0-5。
- **FC-2 [冲突] 同意书里没有跨会话记忆条款，且有两句与之相抵触。** `minna-core/minna/domains/auth_consent/router.py:321-332` 的正文没有提到跨会话记忆；其中「你自己选择记下的计划，随时可以修改或删除」（`:329`）暗示只保存家长主动记下的内容，「我们会先删除里面的个人资料…再用这些记录」（`:327`）对聊天记录的去标识作了承诺，而 OpenViking 会话归档按家长编号保存整场转写。改同意书要把同意版本从 `2026.11-v2`（`minna-core/minna/shared/contracts.py:65`）升版，所有在试家长会重新看到同意页。决定人：提出人／客户合规。
- **FC-3 [冲突] 语音通道里客户端自报的身份优先于服务端查询。** `cv-engine/voice-agent/agent.py:529-533` 与其上方注释（`:510-512`）相悖，自报值来自房间或参与者元数据（`:146-149`），其中参与者元数据由客户端自己提交。今天里面只有 2 小时小结；有了长期记忆就是跨家长记忆串号。工程侧修复（服务端优先 + 一条测试），需你知情。
- **FC-4 [缺口] 数字人通话的身份贯通没走完，语音通道演示有风险。** 证据见 Current baseline and delta 里的三条现状缺口与 `docs/07_验收对照表.md:150`。选项：A 通话准备页的直通入口也带上对话编号（改动最小，但身份来源仍取决于发起页）；B 引擎经本机内部接口把它已核验并绑定的家长身份提供给语音代理查询（身份不出服务端，不依赖任何页面）。**推荐 A + B 兜底**。先在真机栈上把两个入口各走一遍再定。
- **FC-5 [缺口] 生产自建 OpenViking 0.5.5 的能力未实测。** 本机没有运行实例，1933／18100／18110／18080 四个端口均无响应。切多租户模式、记忆类型白名单、会话提交、差异文件是否都可用，Plan 阶段先做只读探针；若需升级，要评估对 18 本书与检索链路的影响。
- **FC-6 [缺口] 书库归位怎么做。** 重灌需要源 PDF（位置待查）；搬目录依赖上游是否提供账户级导入。另：新增哪些书、授权记录、对外服务的版权（`docs/15_数据库与知识库接入总纲.md:41`）未定，生产演示用什么内容待定。
- **FC-7 [冲突] 合规书面答复写 OpenViking「不含任何家长个人数据」。** `docs/20_深圳与澳门试点架构合规六问书面答复.md:60`。改造后 OpenViking 里有家长记忆与会话转写，答复与变更审批要更新。决定人：提出人／客户合规。
- **FC-8 [冲突] 三处旧口径要回写。** `specs/18_Wave14_OpenViking深度下钻检索_多轮改写_引用依据卡与端到端自测.md:40`、`docs/refactor-spec.md:290`、`docs/diagrams/arch-20261209/图文架构-正文.md:178` 与 `:275`。同一份架构文档还有一句已经过时：「只有文字链路带家长身份」（`:195`）——数字人通话在代码里已经由语音代理向会话中心查归属人（见 Current baseline and delta 里的三条现状缺口）。谁确认修改、客户侧是否另批，未定。
- **FC-9 [冲突／缺口] OpenViking 会话归档保存整场转写。** 与「不保留完整对话」的旧口径（`docs/refactor-spec.md:290`）相悖，留存期是否与 90 天一致未定。「不说孩子真名」（`frontend-prototype/requirements/Confirmed-decisions-exact.md:33`）需要落成写入后的剔除规则。
- **FC-10 [缺口] 及格线没有依据。** `docs/refactor-spec.md:511`、`:536` 写明等合同附件的验收清单；评分权重脚本与文档口径不一（`minna-core/scripts/eval_score.py:33-39`）。记忆层「改造前基线」的取法见 D-10。
- **FC-11 [冲突／缺口] 学校不是 OpenViking 租户，但全表要带 `school_id`（`AGENTS.md:27`），对客户的隔离答复按两校描述（`docs/20_深圳与澳门试点架构合规六问书面答复.md:70`）。** 本期靠家长编号全局唯一 + 网关归属校验保证隔离，不提供按学校或跨家长读取的接口，并补隔离测试。是否需要向客户说明口径，待定。
- **FC-12 [缺口] 合并判定进关键路径后的首响预算没量过。** 现有门禁 2.0 秒／500 毫秒（`cv-engine/scripts/e2e_livekit_voice_verify.py:59-60`）。先量改造前基线，再定判定超时值。
- **FC-13 [缺口] 仓库级政策目录进不了版本库。** `.gitignore:28` 忽略了 `.agents/` 整个目录，`.agents/skills/` 下目前没有任何跟踪文件。两条政策写进去也只在你的机器上。需要你裁决：收窄忽略规则，还是政策另放可跟踪的位置。
- **FC-14 [缺口] 文字链路会话键不校验归属。** `minna-core/minna/api/app.py:61-64`、`:190-192`。网关层强制「归属人＝当前家长」。
- **FC-15 [缺口] 「固定期限自动清除」的口径。** 按条过期还是按家长整体过期、多少天、到期是否提示，Intent 未答。上游用户级配置有有效期字段（OV-17），语义未核实。**推荐**按「最后一次对话起 N 天，到期整体清空」，实现确定、对家长好解释。单条删除能否可靠做到取决于上游记忆条目格式（R-18）。
- **FC-16 [缺口] 深检索路径没带发布白名单。** 调用处没传（`minna-core/minna/brain/app.py:813-826`），被调处空白名单等于不过滤（`minna-core/minna/brain/knowledge.py:685-691`），与 `docs/21_真机与腾讯云上线验收指南.md:193` 的声明不一致。现有缺陷，记忆与书库网关收口时一并修。
- **FC-17 [缺口] 交付时间点未给。**
- **FC-18 [缺口] 多孩。** 推荐本期按家长存，孩子维度的接口留着（OV-8）。

## Acceptance criteria

全部未实现，现在只能确认预期流程。编号为草案，Spec 接受后登记进 `docs/07_验收对照表.md`（现有模块号排到 M14，变更记录见 `docs/07_验收对照表.md:176-183`）。

| ID | 对应 | 可执行的验收 | 旅程／节点 |
|---|---|---|---|
| ACC-P7-01 | 成功标准 1、R-1 | 回放「会话 1 → 提交 → 会话 2」：规则断言列出第二场话里没有身份确认句与已答信息的提问；裁判判「新问题为主」 | J0-1～J0-4 |
| ACC-P7-02 | 成功标准 2、R-2 | 同一回放集上四类失败次数，改造后低于改造前 | — |
| ACC-P7-03 | 成功标准 3、R-15 | 注入错字／同音字的用例不出现「识别不到 → 重复追问」 | — |
| ACC-P7-04 | 成功标准 4、R-9 | 三层各一份改造前、改造后数据（记忆层改造前记「不适用」+ 参照值） | — |
| ACC-P7-05 | 成功标准 5、R-9 | 加一条回放用例和一个黄金集问题，只改配置即跑通 | — |
| ACC-P7-06 | 成功标准 6、R-10 | 阈值由提出人／Leader 书面落定；门禁结论为「通过」 | — |
| ACC-P7-07 | 成功标准 7、R-11 | 文字与语音数字人真机各录一段「第二场不重问」；数字人两个入口（排队、通话准备页直通）各走一遍 | J0-4 |
| ACC-P7-08 | 成功标准 8、R-12 | 记忆页三语截图：查看、关闭、删除；关闭后下一场不带旧记忆的回放断言 | J0-5、J0-6 |
| ACC-P7-09 | R-4 | 四条隔离测试：跨家长、跨业务线、自报身份、冒用会话键，均读不到他人记忆 | — |
| ACC-P7-10 | SCN-20 | 撤回同意后 OpenViking 里该家长的记忆与会话副本为空 | — |
| ACC-P7-11 | R-14 | 语音首响 ≤ 2.0 秒、打断 ≤ 500 毫秒的现有门禁照常通过 | — |
| ACC-P7-12 | 日志零原文 | 审计网关、提交、评测产物的日志样例，无对话正文与凭据明文 | — |
| ACC-P7-13 | R-3、AGENTS.md:30 | 下线清单逐项删除，仓库内不再有直连 OpenViking 的业务代码 | — |
| ACC-P7-14 | 口径回写 | 三处旧口径、合规答复、同意书按 FC-1／2／7／8 的裁决回写 | — |

## 先读这里：两分钟评审

**目标。** 让周博士第二次认得这位家长，把四阶段对话从关键词硬判改成软准则，并用一套可配置的离线评测向 Leader 证明效果；文字和语音数字人两条通道都能现场演示。

**三个代表场景**

1. 第二场不再重问（SCN-15、SCN-16）：第一场说完「奶奶在带、5 岁、不肯睡、讲故事没用」，会话结束后异步写进 OpenViking；第二场家长只说新情况，周博士不问身份、不问年龄，围绕新问题回答。
2. 对话不卡、不像问卷（SCN-09～12）：每轮一次小模型判定「准则够不够、记下了什么、下一步去哪、至多问一件事、要不要检索」；超时或乱答就退回现在的规则版，硬守卫一样不少。
3. 家长说了算（SCN-19、SCN-20）：记忆页能看、能关、能删；撤回同意连 OpenViking 里的一并删。

**范围。** 不做外呼、不做模拟用户对聊、不引入 Parlant 框架、不新增对话编排进程、不动 ASR／TTS 与数字人渲染；多孩按家长存。

**已确认方向（继承自 Intent 与你的架构，不在本轮重问）**：四阶段顺序；租户按业务线、经可信网关、不认自报身份；书在共享区、记忆按家长隔离；在线 5000 字 + 离线提交 + 类型白名单 + 六项核对 + 差异文件；四层正交；三层评测与「先基线后拍阈值」。

**本轮新增决策（Spec 补的，需要你确认）**

| # | 决策 | 为什么 |
|---|---|---|
| N-1 | 可信网关做成业务 API 进程内的模块，全仓库只有它持有 OpenViking 根密钥；家长身份由它按会话编号重新解析，不认调用方自报 | 上游自带网关不支持可信身份模式；语音里现有自报优先是串号隐患 |
| N-2 | 「会话做完」＝显式结束立即提交；没有显式结束的通道空闲 5 分钟提交；30 秒巡检补漏 | 只靠 2 小时空闲过期会与下一场首轮抢跑 |
| N-3 | 写入类型只开四类（档案、偏好、实体、事件），不含 `experiences` | 带上它会连带多出两种类型 |
| N-4 | 每轮的合并判定取代现在答后的后台抽取，调用次数不变；判定超时回退规则版 | 不增加模型成本，只挪了位置 |
| N-5 | 评测门禁三态，阈值没定＝「未判定」，不算通过 | 及格线目前没有依据 |
| N-6 | 撤回同意与到期清除都覆盖 OpenViking 里的记忆与会话副本 | 现有撤回只删库内数据 |

**下一个评审问题。** FC-1：记忆是默认开启，还是家长选了才记？这条决定欢迎语、同意书要不要升版、记忆页首屏怎么设计；其余 Flagged concerns 可逐条批注。

## Open questions

- FC-1：默认开启还是 opt-in？（提出人 + 客户）
- FC-2、FC-7：同意书与合规答复的修改由谁确认，客户是否另批？
- FC-4：数字人通话身份贯通选 A、B，还是 A + B 兜底？
- FC-6：书库重灌还是搬目录；新增书目与授权。
- FC-8：三处旧口径由谁确认回写？
- FC-10：各层及格线数值；记忆层改造前基线取「不适用 + 参照值」是否认可。
- FC-11：学校不是租户这一点是否要向客户说明。
- FC-13：`.agents/` 被 `.gitignore:28` 忽略，政策怎么入库。
- FC-15：记忆期限口径与天数；是否需要单条删除。
- FC-17：交付时间点。
- N-1～N-6 六条新增决策是否接受。

Intent 的 11 个待决问题在本篇的去向：

| Intent 待决问题 | 去向 |
|---|---|
| 1 记忆期限多久、谁清、是否提示 | FC-15（推荐按最后一次对话起 N 天整体清空） |
| 2 各层阈值 | FC-10（改造前基线出来后拍） |
| 3 新增书目与版权 | FC-6（未解，需客户） |
| 4 会话何时算做完 | N-2（已给工程定义，待确认） |
| 5 语音数字人通道如何确定家长 | 代码里已接上，两个入口与真机验证见 FC-4 |
| 6 多孩按谁存 | FC-18（推荐按家长） |
| 7 生产 OpenViking 版本是否支持 | FC-5（未实测，Plan 阶段先做只读探针） |
| 8 书库归位是否重灌、外呼如何共用 | FC-6（推荐重灌）；共用靠书库账户配置（D-5 第 7 条） |
| 9 旧口径回写由谁确认 | FC-8 |
| 10 交付时间点 | FC-17（未解） |
| 11 两个评测产物的命名与落盘 | 已解：它们是 OpenViking 归档自带的文件（OV-13、OV-15）；评测报告落 `docs/reports/eval`（D-10） |

两条政策（「周博士人设红线」「OpenViking 租户隔离规范」）按你要求的顺序，在这份 Spec 评审收敛后走 policy-as-skill 生成；其中的规则来源分别是 `minna-core/minna/brain/prompts.py:168-186`、`:504`、`:511-521`、`:585-735` 与本文 D-5 的七条身份规则。FC-1、FC-2、FC-13 没裁决之前，政策里对应条款只能标「待对齐」，不能转正。
