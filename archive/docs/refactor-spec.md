# 数字人仓库重构 Spec

> 生成时间: 2026-12-09
> 访谈参与者: 小白、Buddy
> 状态: 草案。21 个决定点已逐点确认；本文件和配套的 `docs/refactor-plan.md` 经你明确批准后才开始改代码。
> 基线: `github-repo` 的 `main`，提交 `0a2b3c3`（2026-12-09 扫描）。
> 路径都相对于仓库根目录 `github-repo/`。

## 背景与目标

### 问题背景

- 数字人通话是客户的第一优先级，也是收费入口，但它跑在最旧的一条管线上：没有欢迎语，不带家长身份，身份靠浏览器报。
- 同一件事有多份实现：合成两份、识别三处、任务队列两套、会话编号四处生成、数据层内存和数据库两条路。
- 约定和红线写在文档里，没有机器检查；文档和代码已经不一致。
- 不在产品主路径上的代码约 1.9 万行，另有上游模型代码约 3.86 万行。

### 目标

1. 12-11 中期验收前，把影响演示的几处修好。
2. 试点前，两种通话共用一条语音管线，身份和计时以服务端为准。
3. 重构期，补上会话中心、数据层单路径、发布前检查这三块底座。

### 成功标准

- [ ] 进数字人通话后，不等家长开口，数字人先说欢迎语，文案与客户确认稿逐字一致，计时不启动。
- [ ] 不带登录令牌不能建会话；浏览器报上来的家长身份不被采信。
- [ ] 一次通话的内容、编号、耗时能用同一个会话号查到。
- [ ] 合成、识别、任务队列、会话编号在各处只剩一份实现。
- [ ] 发布前有一条命令跑完全部检查并留下记录；红线被违反时发布被拦下。
- [ ] 不在产品主路径上的代码从主仓移除。

## 范围与顺序

按你确认的顺序分六部分。每部分能单独合并和验收。

| 顺序 | 主题 | 时间点 |
| --- | --- | --- |
| 1 | 验收前必须先修 | 12-11 前 |
| 2 | 发布检查 | 紧跟第一部分，后面每一部分合并都用得上 |
| 3 | 冗余清理 | 验收后 |
| 4 | 数据层只留数据库一条路，任务队列合一，小结当场生成 | 清理之后 |
| 5 | 会话中心 | 第四部分之后 |
| 6 | 语音合一 | 最后，试点前完成 |

第 2 部分排在清理之前，是因为它检查的是「有没有留下旧入口」，后面每一部分合并时都要靠它。

## 功能性需求

### 第一部分：验收前必须先修

#### FR-001: 关闭知识库公网入口

- **描述**: 知识库检索入口不再从公网直接可达；后台书架改走一个要登录的接口。代码已在工作区改好，并通过了测试，还没有提交和部署。
- **验收标准**:
  - [ ] 不带登录令牌访问知识库入口，返回 404。
  - [ ] 后台登录后，书架页面正常显示。
- **优先级**: P0
- **代码锚点**: 修改 `deploy/call-minna.caddy`；修改 `minna-core/minna/domains/knowledge/router.py`；修改 `cv-engine/frontend/src/services/adminKnowledge.ts`
- **关联决策**: D-13
- **依赖**: 无。部署时网关文件要先和线上对比差异，见「边界条件」

#### FR-002: 数字人通话带上会话键

- **描述**: 数字人通话请求大脑时，带上会话键，不再和同一小时内的其他家长共用一份对话状态。代码已在工作区改好，并通过了测试，还没有提交和部署。
- **验收标准**:
  - [ ] 两个浏览器同时通话，大脑收到的会话键不同。
  - [ ] 对应的单元测试通过。
- **优先级**: P0
- **代码锚点**: 修改 `cv-engine/inference/plugins/llm/openai_plugin.py`；测试 `cv-engine/tests/unit/test_llm_plugin.py`
- **关联决策**: D-16
- **依赖**: 无

#### FR-003: 欢迎语

- **描述**: 进入数字人通话后，不等家长开口，服务端主动播放客户确认的欢迎语。计时不因欢迎语启动。
- **验收标准**:
  - [ ] 播放的内容与 `frontend-prototype/requirements/Spoken-copy-exact.md` 里的欢迎语逐字一致。
  - [ ] 家长第一次开口之前，账本里没有「首次开口」记录。
  - [ ] 页面不再显示「欢迎词播放中」却不出声。
- **优先级**: P0
- **代码锚点**: 修改 `cv-engine/server/internal/orchestrator/orchestrator.go`（第 4228 行现在只允许全双工模式播开场白）；修改 `cv-engine/frontend/src/pages/parent/ParentAvatarCallPage.vue`；新增 `minna-core/minna/shared/spoken_copy.py`；新增 `minna-core/minna/api/app.py` 里的一个只读接口
- **关联决策**: D-20
- **依赖**: 无

#### FR-004: 确认扣分钟开关

- **描述**: 到服务器上只读确认引擎进程是否配置了内部令牌。没有配置就补上并重启引擎。
- **验收标准**:
  - [ ] 打一通测试电话，账本里有对应的记录。
  - [ ] 通话结束后，排队位释放。
- **优先级**: P0
- **代码锚点**: 沿用 `cv-engine/server/internal/orchestrator/minna_core_hooks.go`（第 160 行判断开关）；部署配置在 `deploy/`
- **关联决策**: D-19
- **依赖**: 无

#### FR-005: 建会话时验明身份（过渡期做法）

- **描述**: 引擎收到建会话请求时，把登录令牌交给业务 API 校验，家长身份以校验结果为准。请求体里的身份字段不再采信。
- **验收标准**:
  - [ ] 不带登录令牌建会话，返回 401。
  - [ ] 请求体里伪造的家长身份不生效，账本记在令牌对应的家长名下。
- **优先级**: P0
- **代码锚点**: 修改 `cv-engine/server/internal/api/handlers.go`（第 438 到 440 行现在直接采信请求体）；修改 `minna-core/minna/domains/auth_consent/router.py`，新增一个内部校验接口；修改 `deploy/call-minna.caddy`，只放行只读的角色接口
- **关联决策**: D-18
- **依赖**: 无。语音合一完成后，引擎不再对外提供建会话入口

#### FR-006: 关闭固定验证码和默认账号

- **描述**: 固定验证码和默认账号改成由一个开关控制，生产环境关闭。登录密钥不再是默认值。
- **验收标准**:
  - [ ] 生产环境用固定验证码登录失败。
  - [ ] 默认密码登不进后台。
  - [ ] 生产环境的登录密钥不是代码里的默认值。
- **优先级**: P0（试点前）
- **代码锚点**: 修改 `minna-core/minna/domains/auth_consent/service.py`（第 51 行的固定验证码）；修改 `minna-core/minna/shared/security.py`（第 24 行的默认密钥）；默认账号的位置在执行前定位
- **关联决策**: D-13
- **依赖**: 真短信接通。短信服务没有接通之前不能关闭固定验证码，否则家长无法登录

### 第二部分：发布检查

#### FR-007: 红线检查

- **描述**: 新增一个脚本，发布前逐条检查红线。任何一条不通过，脚本以非零状态退出。
- **验收标准**:
  - [ ] 检查五项：网关不直通内部服务；引擎存档开关已设为关闭；登录密钥不是默认值；默认账号开关已关闭；内部令牌已配置。
  - [ ] 在预发环境故意违反其中一条，脚本退出状态非零，并指出是哪一条。
- **优先级**: P0
- **代码锚点**: 新增 `scripts/preflight_redlines.sh`；检查对象是 `deploy/call-minna.caddy` 和 `deploy/` 下的进程配置
- **关联决策**: D-13
- **依赖**: FR-006

#### FR-008: 一键体检

- **描述**: 新增一个脚本，按顺序跑完重新生成协议代码、引擎测试、推理服务测试、业务和大脑测试（连测试库）、语音接待程序测试、前端类型检查、前端构建。结果写入一份带时间戳的报告。
- **验收标准**:
  - [ ] 在一份干净的克隆上运行，能跑到结束并生成报告。
  - [ ] 报告里有每一类测试的通过数和跳过数。
  - [ ] 大脑的测试入口覆盖全部五个大脑测试文件。
- **优先级**: P0
- **代码锚点**: 新增 `scripts/check_all.sh`；修改 `minna-core/scripts/run_domain_tests.sh`（第 18 行只列了一个大脑测试文件）；修改 `minna-core/scripts/verify_stage.sh`；修改 `minna-core/tests/conftest.py`（改连测试库）
- **关联决策**: D-07、D-13
- **依赖**: FR-016（只留数据库一条路）。在 FR-016 完成之前，体检先同时跑内存和数据库两种方式，并在报告里标明

#### FR-009: 自动评分只出分数

- **描述**: 把现有的几个链路自检脚本的结果合成一份评分报告，含总分和与上次的对比。评分不拦截上线。
- **验收标准**:
  - [ ] 连续两次运行，都能在 `docs/reports/` 下留下评分报告。
  - [ ] 报告里安全底线一项不通过时，整体标为不通过。
  - [ ] 评分只出分数，不影响发布流程。
- **优先级**: P1
- **代码锚点**: 新增 `minna-core/scripts/eval_score.py`；输入来自 `minna-core/scripts/eval_22_questions.py` 和 `cv-engine/scripts/` 下四个链路自检脚本
- **关联决策**: D-13
- **依赖**: FR-008

#### FR-010: 线上自检改成只读

- **描述**: 线上自检不再往生产库写数据，也不再检查已经没人用的旧接口。
- **验收标准**:
  - [ ] 自检运行前后，生产库的用户数不变。
  - [ ] 自检脚本里没有旧语音接口。
- **优先级**: P1
- **代码锚点**: 修改 `scripts/e2e_prod_verify.py`（第 391 行附近会留下一个测试用户，第 544 行在调旧语音接口）
- **关联决策**: D-13
- **依赖**: 无

### 第三部分：冗余清理

每项清理都要在合并说明里写明删掉了什么，并用全仓搜索确认。

#### FR-011: 下线旧的浏览器语音回合

- **验收标准**:
  - [ ] 全仓搜索 `voice/session/turn`、`useRealtimeVoice`、`voiceTurn`，结果为零。
  - [ ] 全部测试通过。
- **优先级**: P1
- **代码锚点**: 删除 `minna-core/minna/domains/voice/`；删除 `minna-core/tests/domains/test_voice_l2.py`、`minna-core/tests/domains/test_voice_trilingual.py`；删除 `cv-engine/frontend/src/services/voiceTurn.ts`、`cv-engine/frontend/src/composables/useRealtimeVoice.ts`；修改 `scripts/e2e_prod_verify.py`
- **关联决策**: D-10
- **依赖**: FR-010

#### FR-012: 摘掉上游遗留页面和试验页面

- **验收标准**:
  - [ ] 路由表里没有角色编辑、角色列表、看山、启动配置、离线视频、旧会话页、设置页和三个试验页面的地址。
  - [ ] 前端类型检查和构建通过。
  - [ ] 前端端到端用例里没有这些地址。
- **优先级**: P1
- **代码锚点**: 修改 `cv-engine/frontend/src/router/index.ts`（第 22 到 90 行）；删除 `cv-engine/frontend/src/pages/` 下的 `CharacterEditPage.vue`、`CharacterListPage.vue`、`KanshanLandingPage.vue`、`LandingPage.vue`、`LaunchConfigPage.vue`、`MinnaTestPage.vue`、`OfflineVideoPage.vue`、`SessionPage.vue`、`SettingsPage.vue`；删除 `cv-engine/frontend/src/embed/`、`cv-engine/frontend/src/components/AnamAvatarPlayer.vue`、`cv-engine/server/internal/api/anam.go`；修改 `cv-engine/frontend/e2e/` 下引用这些地址的用例
- **关联决策**: D-10
- **依赖**: 无

#### FR-013: 移出上游模型代码和旧插件

- **验收标准**:
  - [ ] `cv-engine/models/`、`cv-engine/inference/plugins/voice_llm/`、`cv-engine/inference/plugins/avatar/` 三个目录不在主仓。
  - [ ] 引擎和推理服务能编译，测试通过。
  - [ ] 配置文件里没有引用这些插件。
- **优先级**: P1
- **代码锚点**: 删除上述三个目录；修改 `cv-engine/config/cyberverse.yaml`（第 52 行注册了旧语音插件）；删除 `cv-engine/infra/config/omni_models/`、`cv-engine/infra/config/avatar_models/`；移出前打一个 git 标签
- **关联决策**: D-10
- **依赖**: 无

#### FR-014: 引擎里的上游模块分批拆

- **描述**: 任务、检索、录制、看山四个模块被主程序、接口路由和编排器引用，要逐批解开引用后再删。
- **验收标准**:
  - [ ] 每删一批，引擎都能编译，测试通过。
  - [ ] 四批都完成后，全仓搜索这四个包的导入路径，结果为零。
- **优先级**: P2
- **代码锚点**: 删除 `cv-engine/server/internal/agenttask/`、`rag/`、`recording/`、`kanshan/`；修改引用它们的 `cv-engine/server/cmd/cyberverse-server/main.go`、`internal/api/router.go`、`internal/api/kanshan_owner.go`、`internal/api/knowledge.go`、`internal/api/tasks.go`、`internal/orchestrator/orchestrator.go`、`internal/orchestrator/offline_video.go`
- **关联决策**: D-10
- **依赖**: FR-008

#### FR-015: 引擎配置以线上为唯一来源

- **验收标准**:
  - [ ] 音色和合成参数只出现在 `deploy/tencent-voice.yaml` 里。
  - [ ] 本机配置文件只保留和线上不同的项。
- **优先级**: P1
- **代码锚点**: 修改 `cv-engine/config/cyberverse.yaml`、`cv-engine/infra/config/minna-voice.yaml`、`deploy/tencent-voice.yaml`
- **关联决策**: D-10
- **依赖**: 无

### 第四部分：数据层

#### FR-016: 只留数据库一条路

- **描述**: 删除每个业务域里「只用内存」的那一半代码，测试统一连测试库。
- **验收标准**:
  - [ ] 全仓搜索 `is_pg_enabled()`，结果为零。
  - [ ] 全部测试在测试库上通过，没有默认跳过的数据库测试。
- **优先级**: P1
- **代码锚点**: 修改 19 个含分支的文件，最多的是 `minna-core/minna/domains/sessions_ledger/router.py`、`plans_reports/service.py`、`knowledge/service.py`；修改 `minna-core/minna/shared/store.py`、`minna-core/minna/db/session.py`、`minna-core/tests/conftest.py`
- **关联决策**: D-07
- **依赖**: 有一个可用的测试库

#### FR-017: 任务队列合成一套

- **验收标准**:
  - [ ] 入队、领取、完成、失败、待处理计数五个操作各只有一处定义。
  - [ ] 线上后台任务进程不用改启动命令就能正常处理任务。
- **优先级**: P1
- **代码锚点**: 沿用 `minna-core/minna/worker/queue.py`；修改 `minna-core/minna/worker/report_gen.py`，删掉其中的队列代码
- **关联决策**: D-08
- **依赖**: FR-016

#### FR-018: 小结在挂断时当场生成

- **验收标准**:
  - [ ] 通话结束接口的返回里带小结内容。
  - [ ] 管理员手动触发小结的接口已删除。
  - [ ] 全仓搜索 `enqueue_report_job`，结果为零。
- **优先级**: P1
- **代码锚点**: 修改 `minna-core/minna/domains/plans_reports/router.py`（第 491 行是手动触发）；修改 `minna-core/minna/worker/report_gen.py`（第 341 行的生成函数保留）
- **关联决策**: D-09
- **依赖**: FR-017

### 第五部分：会话中心

#### FR-019: 统一会话登记

- **描述**: 会话中心发会话号，三条链路共用。跨通道切换沿用同一个号。一场对话 2 小时没有新消息就结束。
- **验收标准**:
  - [ ] 文字问答、免费语音、数字人通话拿到的是同一个会话号体系。
  - [ ] 从数字人通话切到免费语音，会话号不变，能接着上一句聊。
  - [ ] 2 小时没有新消息的会话被标记为结束，再来算新的一场。
  - [ ] 大脑不再按「首条消息加小时」猜会话号；没带会话号的请求各自使用一次性编号。
- **优先级**: P1
- **代码锚点**: 新增 `minna-core/minna/domains/session_center/`；修改 `minna-core/minna/db/models.py`（`chat_sessions` 表补字段）；新增 `minna-core/alembic/versions/` 下一个迁移文件；修改 `minna-core/minna/brain/app.py`（第 459 到 481 行的兜底规则）；修改 `cv-engine/frontend/src/pages/parent/TextChatPage.vue`（第 48 行自己生成编号）
- **关联决策**: D-04、D-06、D-14、D-15、D-17
- **依赖**: FR-016

#### FR-020: 家长身份随会话号传递

- **验收标准**:
  - [ ] 三条链路请求大脑时都带家长身份。
  - [ ] 浏览器请求里不再出现家长身份字段。
- **优先级**: P1
- **代码锚点**: 修改 `minna-core/minna/api/app.py`（第 184 到 188 行现在只有文字问答带身份）；修改 `cv-engine/voice-agent/agent.py`（第 263 到 268 行的请求头）
- **关联决策**: D-05、D-16、D-18
- **依赖**: FR-019

#### FR-021: 对话记忆存进数据库

- **描述**: 大脑里的对话阶段和要点从进程内存搬到数据库，服务重启不丢。
- **验收标准**:
  - [ ] 通话中途大脑服务重启，下一轮仍知道聊到哪个阶段、记下了哪些要点。
  - [ ] 一场对话的记忆在会话结束后按保留期清除。
  - [ ] 跨会话只保留家长主动保存的计划和小结，不保留完整对话。
- **优先级**: P1
- **代码锚点**: 新增 `session_memory` 表，定义在 `minna-core/minna/db/models.py`；修改 `minna-core/minna/brain/state_machine.py`（第 64 行的 30 分钟有效期）、`minna-core/minna/brain/memory.py`、`minna-core/minna/brain/app.py`
- **关联决策**: D-06、D-17、D-21
- **依赖**: FR-019

#### FR-022: 会话档案

- **描述**: 每一轮谁说了什么、各环节耗时、引用了哪些资料，由服务端写进数据库。保留 90 天。
- **验收标准**:
  - [ ] 用会话号能查到一次数字人通话的每一轮原话和耗时。
  - [ ] 浏览器不再上报对话记录。
  - [ ] 超过 90 天的记录被自动清除。
  - [ ] 运行日志里仍然没有对话正文。
- **优先级**: P1
- **代码锚点**: 修改 `minna-core/minna/db/models.py`（`chat_messages` 表补字段）；修改 `minna-core/minna/domains/sessions_ledger/router.py`，新增服务端写入对话记录的内部接口；修改 `minna-core/minna/worker/data_purge.py`；修改 `cv-engine/voice-agent/agent.py`
- **关联决策**: D-11、D-12、D-21
- **依赖**: FR-019、FR-016

#### FR-023: 撤回同意时全部清除

- **验收标准**:
  - [ ] 家长撤回同意后，对话记忆和会话档案一并删除。
  - [ ] 引擎不再往本地文件保存通话原话。
- **优先级**: P1
- **代码锚点**: 修改 `minna-core/minna/worker/data_purge.py`（第 38 行的清除名单）；引擎本地文件的写入点在 `cv-engine/server/internal/character/store.go`
- **关联决策**: D-11
- **依赖**: FR-022、FR-029

#### FR-024: 对话节奏按客户确认的流程

- **验收标准**:
  - [ ] 共情一句之后，就可以一次问一个问题。
  - [ ] 一次只问一个问题。
- **优先级**: P1
- **代码锚点**: 修改 `minna-core/minna/brain/state_machine.py`（第 65 行现在固定先满 3 轮共情）；测试 `minna-core/tests/domains/test_brain_state_machine.py`
- **关联决策**: 沿用已确认的 17 条决定中的第 3 条
- **依赖**: 无

#### FR-025: 文档和代码对齐

- **验收标准**:
  - [ ] `docs/02_开发与接口规范.md` 里的请求头名和服务间互认方式与代码一致。
  - [ ] `docs/07_验收对照表.md` 里登记了引擎存档开关这一项。
  - [ ] 架构文档的图 1 到图 3 按合并后的实际做法更新。
- **优先级**: P1
- **代码锚点**: 修改 `docs/02_开发与接口规范.md`、`docs/07_验收对照表.md`、`docs/diagrams/arch-20261209/`
- **关联决策**: D-16、D-19
- **依赖**: 每部分合并时同步做

### 第六部分：语音合一

#### FR-026: 数字人通话迁到语音接待程序

- **描述**: 数字人通话也进入 LiveKit 房间，由语音接待程序收音、问大脑、合成。返回的声音由浏览器喂给百度数字人。
- **验收标准**:
  - [ ] 数字人通话能完整走通一通电话，数字人有画面和口型。
  - [ ] 语音首响不超过 2.0 秒，打断响应不超过 500 毫秒。
  - [ ] 引擎不再承担识别、合成和问大脑。
- **优先级**: P0（试点前）
- **代码锚点**: 修改 `cv-engine/frontend/src/pages/parent/ParentAvatarCallPage.vue`；沿用 `cv-engine/frontend/src/composables/useLiveKitVoice.ts`、`cv-engine/frontend/src/components/BaiduXilingPlayer.vue`、`cv-engine/voice-agent/agent.py`；修改 `minna-core/minna/domains/sessions_ledger/router.py`
- **关联决策**: D-02、D-14、D-15
- **依赖**: FR-019、FR-020、FR-022

#### FR-027: 通话时长由语音接待程序上报

- **验收标准**:
  - [ ] 通话的准入、首次开口、暂停、恢复、结束由语音接待程序通知业务 API。
  - [ ] 浏览器不再上报通话时长。
  - [ ] 页面中途关闭，账本记录仍然完整。
- **优先级**: P0（试点前）
- **代码锚点**: 修改 `cv-engine/voice-agent/agent.py`；参考 `cv-engine/server/internal/orchestrator/minna_core_hooks.go` 里现有的六个回调；修改 `cv-engine/frontend/src/pages/parent/VoiceSessionPage.vue`
- **关联决策**: D-03、D-19
- **依赖**: FR-026

#### FR-028: 欢迎语和两分钟提醒由服务端播放

- **验收标准**:
  - [ ] 数字人通话里，欢迎语由语音接待程序播放，文案逐字一致。
  - [ ] 剩两分钟时，数字人口播提醒，文案与客户确认稿逐字一致，只提醒一次。
  - [ ] 免费语音的开场白改为同一段欢迎语文案。
- **优先级**: P1
- **代码锚点**: 修改 `cv-engine/voice-agent/agent.py`（第 58 到 62 行写死的开场白）；修改 `cv-engine/frontend/src/pages/parent/ParentAvatarCallPage.vue`（第 142 到 143 行现在是横幅）
- **关联决策**: D-20
- **依赖**: FR-003、FR-026

#### FR-029: 引擎里的语音部分下线

- **验收标准**:
  - [ ] MiniMax 合成只剩 `cv-engine/voice-agent/minimax_tts.py` 一份。
  - [ ] 实时识别只剩语音接待程序里的一份。知识入库的批量转写保留。
  - [ ] 全仓搜索引擎侧识别和合成客户端的引用，结果为零。
- **优先级**: P0（试点前）
- **代码锚点**: 删除 `cv-engine/inference/plugins/tts/`、`cv-engine/inference/plugins/asr/` 及其两个测试文件 `cv-engine/tests/unit/test_minimax_tts_plugin.py`、`test_qwen_asr_plugin.py`；删除或解开 `cv-engine/server/internal/inference/asr_client.go`、`tts_client.go` 的调用；删除 `cv-engine/server/internal/orchestrator/minna_core_hooks.go`；修改 `deploy/tencent-voice.yaml`
- **关联决策**: D-02
- **依赖**: FR-026 稳定运行之后

## 非功能性需求

### 性能

- 语音首响不超过 2.0 秒，打断响应不超过 500 毫秒，沿用现有门禁。
- 单机 4 核 4G，引擎配置的同时通话上限是 8 路。迁管线后要实测这台机器能同时带几路。

### 安全

- 家长身份只从登录令牌里取，校验一次。
- 服务之间调用内部接口统一带内部令牌。
- 会话档案只有开发排查和评分抽样可以查看；后台回看要另设权限。
- 运行日志不含对话正文、音频和令牌。

### 数据保留

- 会话档案保留 90 天，撤回同意时立即删除。
- 对话记忆在会话结束后清除。
- 不保存音频。

### 兼容性

- 已有的 `chat_sessions`、`chat_messages` 数据保留，只加字段，不删字段。
- 语音合一期间，旧管线在新管线验证通过之前不下线。

## 技术方案

### 架构设计

语音合一之后，三条链路的走向：

- 数字人通话和免费语音：浏览器进入 LiveKit 房间，语音接待程序在房间里收音、识别、问大脑、合成。免费语音把声音发回房间；数字人通话由浏览器把收到的声音喂给页面里的百度数字人。
- 文字问答：浏览器调业务 API，业务 API 转给大脑。
- 三条链路都先向业务 API 的会话中心拿会话号，家长身份由会话中心从令牌里取出，随会话号传递。
- 引擎只负责连接和转发。

### 数据模型

`chat_sessions` 表（已有，补字段）

- id: 字符串，主键，就是会话号
- school_id、user_id: 字符串，已有
- mode: 字符串，已有，取值是文字、纯音频、数字人
- channel: 字符串，新增，当前所在的通道
- status: 字符串，已有
- created_at、first_utterance_at、ended_at: 时间，已有
- last_active_at: 时间，新增，最后一次有新消息的时间
- end_reason: 字符串，新增，结束原因
- billable_seconds: 整数，已有

`chat_messages` 表（已有，补字段）

- session_id、role、content、created_at: 已有
- turn_no: 整数，新增，第几轮
- asr_ms、first_token_ms、tts_first_chunk_ms、total_ms: 整数，新增，各环节耗时
- citations: JSON，新增，引用的资料
- model_version: 字符串，新增
- language: 字符串，新增

`session_memory` 表（新增）

- session_id: 字符串，外键，指向 `chat_sessions`
- school_id: 字符串
- stage: 字符串，聊到哪个阶段
- facts: JSON，记下的要点
- summary: 文本，滚动小结
- updated_at: 时间
- expires_at: 时间，超过即清除

### 接口设计

带给大脑的请求头（名字以代码为准）

- `X-Minna-Session-ID`：会话号，1 到 128 个字符，字符限定为字母、数字、点、下划线、连字符。
- `X-Minna-Language`：语言。
- `X-Minna-Channel`：通道。
- `X-Parent-User-Id`：家长身份，由服务端填写，三条链路都带。
- `Authorization`：内部令牌。

会话相关的接口（沿用现有路径）

- 家长端：`/api/v1/sessions/admit`、`/queue/me`、`/queue/cancel`、`/{session_id}/first-utterance`、`/pause`、`/resume`、`/tick`、`/finish`、`/messages`，以及 `/api/v1/ledger/me`。都带登录令牌。
- 服务之间：`/api/v1/internal/sessions/admit`、`/{session_id}/first-utterance`、`/pause`、`/resume`、`/finish`。都带内部令牌。
- 新增服务之间的接口：
  - `POST /api/v1/internal/sessions/{session_id}/messages`：语音接待程序写入每一轮对话记录。
  - `GET /api/v1/internal/sessions/{session_id}/memory`：大脑每轮开始时读取对话记忆。
  - `PUT /api/v1/internal/sessions/{session_id}/memory`：大脑回答后写回对话记忆。
  - `POST /api/v1/internal/auth/verify`：业务 API 校验登录令牌，返回家长身份。

固定文案

- 欢迎语和两分钟提醒的文案集中存放在 `minna-core/minna/shared/spoken_copy.py`。
- 业务 API 提供一个只读接口返回这些文案；引擎和语音接待程序启动时读取。

## 边界条件与异常处理

| 场景 | 处理方式 |
| --- | --- |
| 通话中途断网或页面关闭 | 语音接待程序检测到离开房间后，通知业务 API 结束这场通话，账本记录到断开那一刻 |
| 大脑服务重启 | 对话记忆在数据库里，下一轮开始时读回来 |
| 业务 API 不可用 | 语音接待程序重试通知；重试失败记一条不含正文的错误日志，由每日对账发现 |
| 没带会话号的请求 | 大脑为这次请求生成一次性编号，不与其他通话共用 |
| 跨通道切换 | 沿用会话号，更新当前通道；两小时内没有新消息就结束 |
| 会话档案写入失败 | 不影响通话，记一条不含正文的错误日志 |
| 语音合一期间新管线出问题 | 旧管线在新管线验证通过之前保留，可以切回 |
| 部署网关配置 | 先和线上文件对比差异，只改要改的地方，校验语法后再重载 |
| 家长撤回同意 | 清除会话档案、对话记忆、计划、小结和账本以外的个人数据 |

## 权衡与决策记录

| 决策点 | 选择 | 原因 | 替代方案 | 关联需求 |
| --- | --- | --- | --- | --- |
| Spec 的用途和拆法 (D-01) | 给蜂群的 Agent 执行；按六个主题分部分，顺序是先修、检查、清理、数据层、会话中心、语音合一 | 每部分能单独合并和验收；检查放在清理之前 | 合成一份不分部分 | 全部 |
| 语音管线 (D-02) | 两种通话都走语音接待程序，引擎里的识别和合成一并下线 | 数字人通话的质量问题都出在旧管线上；只留一条管线 | 两种通话都走引擎；不合并管线，只共享对接代码 | FR-026、FR-029 |
| 通话时长 (D-03) | 由语音接待程序上报 | 服务端为准，可以和账本对账 | 继续由浏览器上报 | FR-027 |
| 会话号 (D-04) | 会话中心统一发；跨通道切换算同一场对话 | 一次通话能用一个号查全 | 各服务各发各的，另建对照表 | FR-019 |
| 家长身份 (D-05) | 服务端从登录令牌里取 | 浏览器报的身份可以伪造 | 浏览器报、服务端核对 | FR-005、FR-020 |
| 对话记忆时长 (D-06) | 2 小时没有新消息就结束 | 家长中途去看工具箱再回来还能接着聊 | 24 小时；维持 30 分钟 | FR-019、FR-021 |
| 数据层 (D-07) | 只留数据库一条路，测试连测试库 | 测试跑的就是生产走的那条路 | 先收拢，内存那条以后再删 | FR-016 |
| 任务队列 (D-08) | 合成一套 | 两套写同一张表 | 保持两套 | FR-017 |
| 通话小结 (D-09) | 挂断时当场生成 | 家长马上能看到，不用管理员触发 | 排队、后台自动处理；不要小结 | FR-018 |
| 冗余清理范围 (D-10) | 上游遗留页面、上游模型代码、引擎里的上游模块、旧插件，四类都清 | 不在产品路径上的代码比产品页面还多 | 只清其中一部分 | FR-011 到 FR-015 |
| 会话档案保留期 (D-11) | 90 天；撤回同意立即删除 | 兼顾排查需要和存储 | 30 天；180 天 | FR-022、FR-023 |
| 会话档案权限 (D-12) | 开发排查和评分抽样可以看 | 家长原话敏感 | 后台运营也能直接看 | FR-022 |
| 发布检查 (D-13) | 做红线检查和一键体检；评分只出分数；线上自检只读 | 及格线还没有依据 | 评分也作为上线门槛；只做红线检查 | FR-007 到 FR-010 |
| 会话中心位置 (D-14) | 放进业务 API | 能直接用登录校验、内部令牌校验和数据库 | 单独一个服务 | FR-019 |
| 开场接口 (D-15) | 沿用现有两组接口 | 不新增路径，改动小 | 新设一组接口 | FR-019 |
| 请求头命名 (D-16) | 以代码为准，改文档 | 已有的测试和三条链路都按代码里的名字 | 以文档为准，改代码 | FR-002、FR-020、FR-025 |
| 数据表 (D-17) | 扩展已有的两张表，新增一张 | 已有数据不用迁移 | 全部新建表 | FR-019、FR-021、FR-022 |
| 身份校验位置 (D-18) | 只在业务 API 验一次 | 只有一处校验逻辑 | 引擎用公钥自己验证 | FR-005、FR-020 |
| 服务间互认 (D-19) | 统一用内部令牌 | 代码现状，语音接待程序已支持 | 改成签名加事件编号 | FR-004、FR-025 |
| 固定文案来源 (D-20) | 固定文案，由服务端播放 | 和客户确认稿逐字一致 | 由大脑生成 | FR-003、FR-028 |
| 记忆和档案的写入 (D-21) | 都经业务 API 的内部接口 | 表结构只向业务 API 公开 | 直接读写数据库 | FR-021、FR-022 |

## 待确认问题

需要上服务器只读确认的：

- [ ] 引擎进程有没有设置存档关闭开关（`MINNA_PERSISTENCE_DISABLED`）。没设的话要立刻处理，因为它关系到家长之间会不会串话。（关联 FR-023）
- [ ] 引擎进程有没有配置内部令牌。（关联 FR-004）
- [ ] 线上登录密钥有没有覆盖默认值。（关联 FR-006）
- [ ] 内容库的存储目录是不是持久位置。
- [ ] 线上网关文件和仓库里的差在哪。（关联 FR-001）

需要你或客户确认的：

- [ ] 真短信用哪家服务。签名和模板审核要 1 到 3 个月，是试点的关键路径。（关联 FR-006）
- [ ] 后台的两个上传页是不是重复的。（`UploadCenterPage.vue` 和 `KnowledgeUploadPage.vue`）
- [ ] 家长本人能不能回看自己的通话记录。（关联 FR-022）
- [ ] 评分的及格线和评分表。等合同附件的验收清单拿到后再定。（关联 FR-009）
- [ ] 默认账号在代码里的位置，执行 FR-006 之前要先定位。

## 不做的事

- 四个试验工作区（anma-direct、anam-mvp、anam-livekit、Anma）不在范围内。
- 不替换知识库里的内容，但换内容时要同步修改 `minna-core/minna/brain/knowledge.py` 里写死的书名对照。
- 不做安全告警的通知渠道，试点期先记录、每天查看。
- 后台运营功能保持现状，不再投入新的工作。
- 不保存音频，不让家长在通话里听到自己以前的录音。
