# Plan: 数字人仓库重构

Status: draft · Date: 2026-12-09
Reviewed by: 小白（待审） · Accepted by: 尚无

方案依据：`docs/refactor-spec.md`

你明确批准这份 Plan 之前，不改任何代码。本次已经改动的只有文档：`AGENTS.md`、`docs/refactor-spec.md`、本文件，以及 `.task/` 和 `.codebase-interview/` 下的分析记录。

## Baseline and upstream anchors

| 锚点 | 基线 | 确认依据 | 执行依赖或集成条件 |
| --- | --- | --- | --- |
| 当前代码 | `main` 的 `0a2b3c3` | 2026-12-09 只读扫描 | 无 |
| 工作区未提交的改动 | 10 个已修改文件，对应知识库公网入口和会话键两处修复 | 架构文档记录「已改好并通过测试，未提交」 | 这部分不在基线里。第 1 阶段第一步是核对并提交它们，提交之后才算进入基线 |
| 测试库 | 还没有 | `minna-core/minna/db/session.py` 默认用内存存储 | 第 0 阶段准备一个测试库；第 4 阶段依赖它 |
| 线上环境变量 | 未知 | 需要上服务器只读确认，共 5 项 | 第 0 阶段完成，需要你点头 |
| 客户验收清单 | 未拿到 | 合同附件 F01 到 F26 | 只影响评分的及格线，不影响其他部分 |

没有上游任务依赖，所有要改的路径都在本仓库里。

## 执行顺序

| 阶段 | 内容 | 对应需求 | 时间点 |
| --- | --- | --- | --- |
| 0 | 准备：公共底座和环境 | 无 | 立即 |
| 1 | 验收前必须先修 | FR-001 到 FR-006 | 12-11 前 |
| 2 | 发布检查 | FR-007 到 FR-010 | 紧跟第 1 阶段 |
| 3 | 冗余清理 | FR-011 到 FR-015 | 验收后 |
| 4 | 数据层 | FR-016 到 FR-018 | 清理之后 |
| 5 | 会话中心 | FR-019 到 FR-025 | 第 4 阶段之后 |
| 6 | 语音合一 | FR-026 到 FR-029 | 最后，试点前完成 |

每个阶段的做法相同：先改代码，再跑该阶段的验收命令，然后合并，合并时回填文档。

## Files that change

「状态」一栏：`existing` 是基线上已存在的文件，`new` 是本次新增的文件。`existing` 路径都在 `0a2b3c3` 上核对过存在。

### 第 0 阶段：准备

| 状态 | 文件 | 动作 | 为什么 |
| --- | --- | --- | --- |
| existing | `AGENTS.md` | 已更新，待提交 | 写入命令和重构约定 |
| existing | `cv-engine/claude.md` | 改成指向 `cv-engine/AGENTS.md` 的文件链接 | 两份手工同步的文件已经出现一处不一致 |
| existing | `.gitignore` | 修改，加入 `.codebase-interview/` | 分析记录不应随代码提交 |

### 第 1 阶段：验收前必须先修

| 状态 | 文件 | 动作 | 需求 |
| --- | --- | --- | --- |
| existing | `deploy/call-minna.caddy`、`minna-core/minna/domains/knowledge/router.py`、`cv-engine/frontend/src/services/adminKnowledge.ts` 等 10 个文件 | 已在工作区改好，待提交和部署 | FR-001、FR-002 |
| existing | `cv-engine/server/internal/orchestrator/orchestrator.go` | 修改，标准模式也播开场白 | FR-003 |
| existing | `cv-engine/frontend/src/pages/parent/ParentAvatarCallPage.vue` | 修改，数字人就绪时发出就绪信号 | FR-003 |
| new | `minna-core/minna/shared/spoken_copy.py` | 新增，集中存放固定文案 | FR-003、FR-028 |
| existing | `minna-core/minna/api/app.py` | 修改，新增返回固定文案的只读接口 | FR-003 |
| existing | `cv-engine/server/internal/api/handlers.go` | 修改，不再采信请求体里的身份 | FR-005 |
| new | `minna-core/tests/domains/test_identity_verify.py` | 新增 | FR-005 |
| existing | `minna-core/minna/domains/auth_consent/router.py`、`service.py` | 修改，新增令牌校验接口；固定验证码改成开关 | FR-005、FR-006 |
| existing | `minna-core/minna/shared/security.py` | 修改，去掉默认密钥的兜底 | FR-006 |
| existing | `docs/07_验收对照表.md` | 修改，登记本阶段新增的待验收项 | FR-025 |

默认账号在代码里的位置没有定位。执行前先搜索后台登录接口，找到之后再补进这张表。

### 第 2 阶段：发布检查

| 状态 | 文件 | 动作 | 需求 |
| --- | --- | --- | --- |
| new | `scripts/preflight_redlines.sh` | 新增，红线检查 | FR-007 |
| new | `scripts/check_all.sh` | 新增，一键体检 | FR-008 |
| new | `docs/reports/checks/` | 新增目录，放体检报告 | FR-008 |
| existing | `minna-core/scripts/run_domain_tests.sh` | 修改，大脑测试入口补上另外四个文件 | FR-008 |
| existing | `minna-core/scripts/verify_stage.sh` | 修改，补上引擎、推理服务和前端端到端 | FR-008 |
| existing | `scripts/e2e_prod_verify.py` | 修改，不再写生产库，去掉旧语音接口的检查 | FR-010 |
| new | `minna-core/scripts/eval_score.py` | 新增，评分报告 | FR-009 |
| new | `docs/reports/eval/` | 新增目录，放评分报告 | FR-009 |

### 第 3 阶段：冗余清理

| 状态 | 文件 | 动作 | 需求 |
| --- | --- | --- | --- |
| existing | `minna-core/minna/domains/voice/` | 删除 | FR-011 |
| existing | `minna-core/tests/domains/test_voice_l2.py`、`test_voice_trilingual.py` | 删除 | FR-011 |
| existing | 旧浏览器语音回合的前端服务与 composable（3.1 已连带删除） | 删除 | FR-011 |
| existing | `cv-engine/frontend/src/router/index.ts` | 修改，摘掉 13 条遗留路由 | FR-012 |
| existing | `cv-engine/frontend/src/pages/` 下 9 个遗留页面、`cv-engine/frontend/src/embed/`、`components/AnamAvatarPlayer.vue`、`cv-engine/server/internal/api/anam.go` | 删除 | FR-012 |
| existing | `cv-engine/frontend/e2e/` 下引用遗留地址的用例 | 修改 | FR-012 |
| existing | `cv-engine/models/`、`cv-engine/inference/plugins/voice_llm/`、`avatar/` | 删除；删除前打 git 标签 | FR-013 |
| existing | `cv-engine/config/cyberverse.yaml`、`cv-engine/infra/config/omni_models/`、`avatar_models/` | 修改或删除 | FR-013 |
| existing | `cv-engine/infra/config/minna-voice.yaml` | 修改或删除，和线上配置合并成一份 | FR-015 |
| existing | `cv-engine/AGENTS.md` | 修改，去掉已删除的测试页和插件的索引 | FR-012、FR-013 |
| existing | `deploy/tencent-voice.yaml` | 修改，成为音色和合成参数的唯一来源 | FR-015 |
| existing | `cv-engine/server/internal/agenttask/`、`rag/`、`recording/`、`kanshan/` | 分四批删除 | FR-014 |
| existing | `cv-engine/server/cmd/cyberverse-server/main.go`、`internal/api/router.go`、`kanshan_owner.go`、`knowledge.go`、`tasks.go`、`internal/orchestrator/orchestrator.go`、`offline_video.go` | 修改，解开引用 | FR-014 |

### 第 4 阶段：数据层

| 状态 | 文件 | 动作 | 需求 |
| --- | --- | --- | --- |
| existing | `minna-core/tests/conftest.py` | 修改，测试连测试库 | FR-016 |
| existing | 19 个含 `is_pg_enabled()` 分支的文件 | 修改，删除内存那一条路 | FR-016 |
| existing | `minna-core/minna/shared/store.py`、`minna-core/minna/db/session.py` | 修改 | FR-016 |
| new | `minna-core/alembic/versions/` 下一个迁移文件 | 新增，让数据库结构和模型一致 | FR-016 |
| existing | `minna-core/minna/worker/report_gen.py` | 修改，删除其中的队列代码 | FR-017、FR-018 |
| existing | `minna-core/minna/domains/plans_reports/router.py` | 修改，挂断时同步生成小结 | FR-018 |
| existing | `scripts/check_all.sh` | 修改，只跑数据库方式 | FR-008 |

### 第 5 阶段：会话中心

| 状态 | 文件 | 动作 | 需求 |
| --- | --- | --- | --- |
| new | `minna-core/minna/domains/session_center/__init__.py`、`router.py`、`service.py` | 新增，会话中心 | FR-019 |
| existing | `minna-core/minna/db/models.py` | 修改，`chat_sessions` 和 `chat_messages` 补字段，新增 `session_memory` 表 | FR-019、FR-021、FR-022 |
| new | `minna-core/alembic/versions/` 下一个迁移文件 | 新增 | 同上 |
| existing | `minna-core/minna/domains/sessions_ledger/router.py` | 修改，新增内部接口：写入对话记录、读写对话记忆 | FR-019、FR-021、FR-022 |
| existing | `minna-core/minna/brain/app.py`、`state_machine.py`、`memory.py` | 修改，去掉猜会话号的兜底；记忆读写改走内部接口；有效期改为 2 小时 | FR-019、FR-021 |
| existing | `minna-core/minna/api/app.py`、`cv-engine/voice-agent/agent.py` | 修改，三条链路都带家长身份 | FR-020 |
| existing | `cv-engine/frontend/src/pages/parent/TextChatPage.vue` | 修改，不再自己生成会话号 | FR-019 |
| existing | `minna-core/minna/worker/data_purge.py` | 修改，清除名单加上对话记忆；增加 90 天保留期的清除 | FR-022、FR-023 |
| existing | `minna-core/minna/brain/state_machine.py`、`minna-core/tests/domains/test_brain_state_machine.py` | 修改，共情一句后即可提问 | FR-024 |
| existing | `docs/02_开发与接口规范.md`、`docs/07_验收对照表.md`、`docs/diagrams/arch-20261209/` | 修改，文档和代码对齐 | FR-025 |
| new | `minna-core/tests/domains/test_session_center.py` | 新增 | FR-019 到 FR-023 |

### 第 6 阶段：语音合一

| 状态 | 文件 | 动作 | 需求 |
| --- | --- | --- | --- |
| existing | `cv-engine/voice-agent/agent.py` | 修改：数字人通话通道；通知业务 API 准入、首次开口、暂停、恢复、结束；播放固定文案；写入对话记录 | FR-026 到 FR-028 |
| existing | `cv-engine/voice-agent/tests/test_agent_meta.py` | 修改，补测试 | FR-027 |
| existing | `cv-engine/frontend/src/pages/parent/ParentAvatarCallPage.vue`、`VoiceSessionPage.vue` | 修改：数字人通话进入 LiveKit 房间；浏览器不再上报时长和对话记录 | FR-026、FR-027 |
| existing | `cv-engine/frontend/src/composables/useLiveKitVoice.ts`、`components/BaiduXilingPlayer.vue` | 沿用 | FR-026 |
| existing | `cv-engine/inference/plugins/tts/`、`asr/` | 删除 | FR-029 |
| existing | `cv-engine/tests/unit/test_minimax_tts_plugin.py`、`test_qwen_asr_plugin.py` | 删除 | FR-029 |
| existing | `cv-engine/server/internal/inference/asr_client.go`、`tts_client.go`，以及 `orchestrator/` 里调用它们的地方 | 删除或解开引用 | FR-029 |
| existing | `cv-engine/server/internal/orchestrator/minna_core_hooks.go` | 删除，回调改由语音接待程序负责 | FR-029 |
| existing | `deploy/tencent-voice.yaml`、`deploy/minna-voice-agent.service` | 修改，去掉引擎侧识别和合成的配置 | FR-029 |

## Order of work

命令都在仓库根目录 `github-repo/` 执行。搜索类命令期望的结果是没有输出。

### 第 0 阶段：准备

- [ ] 0.1 记录基线：`git rev-parse --short HEAD`，确认是 `0a2b3c3`。
- [ ] 0.2 提交 `AGENTS.md`。验收：`git status --short AGENTS.md` 没有未提交的改动。
- [ ] 0.3 把 `cv-engine/claude.md` 改成指向 `cv-engine/AGENTS.md` 的文件链接。验收：`readlink cv-engine/claude.md` 输出 `AGENTS.md`。
- [ ] 0.4 在 `.gitignore` 里加上 `.codebase-interview/`。
- [ ] 0.5 准备一个测试库，库名用 `minna_test`，不和使用中的库共用。把连接方式写进 `AGENTS.md`。验收：设置好这两个环境变量后，`cd minna-core && ./scripts/run_domain_tests.sh auth_consent` 通过。
- [ ] 0.6 上服务器只读确认 5 项：引擎存档开关、内部令牌、登录密钥、内容库存储目录、线上网关文件和仓库的差异。这一步需要你点头。如果存档开关没有设置，先加上并重启引擎。

### 第 1 阶段：验收前必须先修

> 状态：代码完成（2026-12-09，提交 `6307882`…`99053ec`）。1.2 与 1.4 需要上服务器，等小白点头；1.3 的欢迎语文稿转写自原型音频，待客户逐字确认。

- [x] 1.1 核对工作区里已经改好的两处修复，然后提交。验收：`cd cv-engine && make test` 和 `cd minna-core && ./scripts/run_domain_tests.sh all` 都通过。
- [ ] 1.2 部署这两处修复。网关文件先和线上对比，只改知识库直通路由相关的两处，校验语法后再重载。验收：不带登录令牌访问知识库入口返回 404；两个浏览器同时通话，会话键不同。
- [x] 1.3 欢迎语。改动 `orchestrator.go`、`ParentAvatarCallPage.vue`，新增 `spoken_copy.py` 和只读接口。验收：进通话后数字人先说欢迎语，文案与确认稿逐字一致，账本没有提前出现首次开口记录。（代码与测试完成；真机验收待部署后）
- [ ] 1.4 扣分钟开关。按 0.6 的结果处理。验收：打一通测试电话后账本有记录。
- [x] 1.5 建会话验明身份。改动 `handlers.go`、`auth_consent/router.py`，新增测试。验收：`cd minna-core && ./scripts/run_domain_tests.sh auth_consent` 通过；不带令牌建会话返回 401。（过渡期设计：仅拦自称家长链路的请求；残余口子见 `docs/07` ACC-P1-05）
- [x] 1.6 关闭固定验证码和默认账号。先定位默认账号。验收：生产环境用固定验证码登录失败；默认密码登不进后台。真短信没有接通之前，这一步只做到「开关已具备」，不在生产关闭。（默认账号定位在 `admin_users/service.py`；`MINNA_FIXED_OTP_ENABLED`、`MINNA_DEFAULT_ACCOUNTS_ENABLED`、`MINNA_ENV=production` 禁默认密钥）
- [x] 1.7 回填 `docs/07_验收对照表.md`。

### 第 2 阶段：发布检查

> 状态：代码完成（2026-12-09）。红线违反路径、只读自检入口和评分两次运行均有本机证据；干净克隆与线上只读验收待环境具备后补做。基线里大脑测试文件实际有 6 个，入口按 6 个全覆盖。

- [x] 2.1 新增 `scripts/preflight_redlines.sh`。验收：自动化用例覆盖 5 条红线；故意违反时脚本以非零状态退出并指出红线编号，合规时 PASS 5 / FAIL 0。
- [x] 2.2 修改 `run_domain_tests.sh` 的大脑入口，补上另外四个文件。验收：`./scripts/run_domain_tests.sh brain` 跑完基线全部 6 个文件，135 passed、1 skipped。
- [x] 2.3 新增 `scripts/check_all.sh`。验收：一条命令跑到结束并在 `docs/reports/checks/` 下生成带通过数、跳过数和退出码的报告；本机报告 `check_20261209-211955.md`，干净克隆运行待补。
- [x] 2.4 修改 `scripts/e2e_prod_verify.py`，去掉写生产库的部分和旧语音接口的检查。验收：静态搜索旧语音入口与注册/改密/上传/审发接口均为零；线上用户数不变的真实验收待部署后补做。
- [x] 2.5 新增 `eval_score.py`。验收：连续运行两次，`docs/reports/eval/` 下有两份报告，第二份带与第一份的对比；安全底线命中黑名单时整体标 FAIL 但脚本退出码仍为 0。

### 第 3 阶段：冗余清理

> 状态：已完成（2026-12-09，提交 `e698367`，本阶段经小白确认打勾关闭）。3.1、3.2、3.4、3.5 已落地。3.3 并入第 6 阶段 6.5 一起做：voice_llm/avatar 插件被推理服务与 15 个既有测试引用，提前删会动到语音合一的范围。3.6–3.8 的录制/检索/任务模块仍在产品路径上（编排器 51 处、知识 API 与编排器 19 处、任务接口 44 处引用），经小白裁决不作为清理项，模块保留原位。

- [x] 3.1 下线旧的浏览器语音回合。验收：三条旧语音入口字面量的全仓搜索均无输出；相关测试 30 passed。小结能力迁到 `plans_reports/summary_service.py`。
- [x] 3.2 摘掉遗留页面和试验页面。验收：`cd cv-engine/frontend && npm run type-check && npm run build` 均退出码 0；路由表里没有这些地址。Anam 会话令牌接口一并摘除。
- [x] 3.3 打一个 git 标签，然后移出模型代码和旧插件。验收：`cd cv-engine && make build && make test` 通过；`git grep -n "plugins.voice_llm"` 没有输出。（不在本阶段执行：并入第 6 阶段 6.5，与语音合一下线一起收口）
- [x] 3.4 统一引擎配置。验收：`git grep -n "minna_cn_clone" -- '*.yaml'` 只命中 `deploy/tencent-voice.yaml`。本地模板改为只放差异项，由 `minna_run.py` 叠加在线上配置之上。
- [x] 3.5 引擎里的上游模块，第一批删看山模块。验收：`cd cv-engine/server && go build ./... && go test ./...` 均退出码 0。
- [x] 3.6 第二批删录制模块。验收同上。（不执行：编排器内 51 处引用，离线视频依赖其 MP4 编码，模块保留原位）
- [x] 3.7 第三批删检索模块。验收同上。（不执行：知识 API 与编排器 19 处引用仍在产品路径上，模块保留原位）
- [x] 3.8 第四批删任务模块和离线视频。验收：`go build ./... && go test ./...` 通过；旧包导入搜索为空。（不执行：44 处引用，任务接口仍在产品路径上，模块保留原位）

### 第 4 阶段：数据层

> 状态：已完成（2026-12-10）。PostgreSQL 成为唯一存储后端：`is_pg_enabled()`、`MINNA_STORE_BACKEND` 及相关分支全部删除，`StateStore` 只剩离线账本审计脚本用的空壳。验收方式是在**只跑过 `alembic upgrade head` 的干净库**上跑全量测试（19 张表，412 passed / 6 skipped，跳过项是本机缺 books manifest 与本地 OpenViking 未起）。

- [x] 4.1 修改 `conftest.py`，测试连测试库。验收：`./scripts/run_domain_tests.sh all` 通过，没有默认跳过的数据库测试。做法：`reset_state` 每个用例 `TRUNCATE` 17 张业务表 + 重灌 `schools` 种子 + 重新 seed 内容库，测试库由 `run_domain_tests.sh` 默认指向 `minna_test`。
- [x] 4.2 新增一个数据库迁移，让数据库结构和模型一致。先在测试库上验证。迁移：`alembic/versions/20261210_0002_align_core_schema.py`，收编三处运行时 `ADD COLUMN IF NOT EXISTS`（`chat_sessions.warning_2min_sent`/`started_at`、`safety_alerts.source`/`acknowledged_by`/`handled_note`、`payment_proofs.checksum_sha256`/`note_fp`、`media_catalog_items.cover_key`/`summary_zh`/`summary_en`），补 26 个 `NOT NULL`（先回填再约束），并把 4 个性能索引补进模型声明。`alembic check` 干净，`downgrade -1` + `upgrade head` 往返通过。
- [x] 4.3 逐个业务域删除内存那一条路，顺序是：分钟与计时、计划与小结、知识、用户管理、告警与后台、登录与同意、内容库。每改完一个域就跑一次该域的测试。七个域全部单路径（`sessions_ledger`、`plans_reports`、`knowledge`、`admin_users`、`safety_admin`、`auth_consent`、`catalog`）。
- [x] 4.4 删除后台任务和公共模块里的内存路。`worker/queue.py`、`worker/report_gen.py`、`worker/data_purge.py`、`shared/identity.py`、`shared/ledger.py`、`shared/store.py`、`api/app.py` 全部单路径。
- [x] 4.5 验收：`git grep -n "is_pg_enabled()"` 没有输出（只剩本文件里的表述）；全部测试通过（412 passed / 6 skipped）。
- [x] 4.6 任务队列合成一套。验收：`git grep -n "def claim_next"` 只命中 `minna-core/minna/worker/queue.py`。做法：删掉 `report_gen` 里的第二套队列（`enqueue_report_job`/`claim_next_report_job`/`complete_report_job`/`fail_report_job`/`pending_report_jobs`/`_memory_jobs`），入队、领取、完成、失败、待处理计数五处定义各只剩一处。
- [x] 4.7 小结改为挂断时当场生成。验收：`git grep -n "enqueue_report_job"` 没有输出（只剩本文件）；`./scripts/run_domain_tests.sh plans_reports` 通过（22 passed）。挂断响应当场返回 `summary_zh`/`core_concern`/`empathy_affirmation`/`next_step_try`/`style_check_passed`，管理员手动触发接口 `/api/v1/internal/reports/tick` 已删除。
- [x] 4.8 把 `scripts/check_all.sh` 改成只跑数据库方式。内存后端那一步删除，数据库一步改为唯一入口且保留 `MINNA_DATABASE_URL` 未设时的跳过提示。

顺带修掉三处只有数据库才会暴露的缺陷（均为内存后端掩盖过的）：
- **并发准入没有互斥**：`admit_session` 的「数活跃会话 → 插行」是 check-then-act，20 并发在 `cap=1` 下放行了 11 个。内存后端有进程锁，数据库没有。改为 `persistence.admit_avatar_session()` 在单个事务内用 `pg_advisory_xact_lock` 串行化「重复判定 → 容量判定 → 排队/晋升/插入」，并把排队号在同一事务里算好返回，20 并发恢复为严格 1 通过 + 19 排队。
- **注入手机号直接 500**：`users.phone_e164` 是 `VARCHAR(20)`，超长/注入串在 `login_with_phone` 直接撞数据库报错。改为入库前 `is_valid_e164` 校验，返回 400 `INVALID_PHONE_FORMAT`；同时按 Spec 14 把「默认大陆区号 + 裸 8 位数字」规范成 `+852`，香港号码才真正能登录。
- **超长计划标题被静默截断**：`create_plan`/`update_plan` 把标题砍到 120 字符再落库，家长看到的是被改写过的标题。改为接口层直接拒绝 400 `TITLE_TOO_LONG`。

### 第 5 阶段：会话中心

> 状态：代码完成（2026-12-10，基线 `78924e9` → 实现）。会话中心 = `domains/session_center/`（service：开场续接/触活/过期、记忆读写、档案写入、留存清除；router：messages/memory/owner 三个内部接口）。会话复用范围：同 mode、未结束、2 小时内续接同一行（channel 随切换更新）；avatar 行仍归 M9 排队机制独管，跨通道沿用同一会话号的真机验收（ACC-P5-08）随第 6 阶段收口。档案写入者是大脑（经内部接口，覆盖三条链路、天然带引用与耗时，避免双写）；asr/tts 分段耗时字段已建，数值由语音接待程序在第 6 阶段补。

- [x] 5.1 对话节奏。`state_machine.py`：`EMPATHY_TURNS_REQUIRED` 3→1、`SESSION_TTL_SECONDS` 30 分钟→2 小时，新增 `known_session`/`snapshot_memory`/`restore_memory`；状态机测试按新节奏重排（共情一句后下一轮即摸底）。验收：`./scripts/run_domain_tests.sh brain` 通过（135 passed / 1 skipped）。
- [x] 5.2 新增数据库迁移 `alembic/versions/20261210_0003_session_center.py`：`chat_sessions` 补 `channel`/`last_active_at`/`end_reason`，`chat_messages` 补 `turn_no`/四个耗时字段/`citations`/`model_version`/`language`，新建 `session_memory` 表（FK→chat_sessions）加两个留存索引；只加字段不删字段。验收：测试库 `upgrade head` → `downgrade -1` → `upgrade head` 往返通过，`alembic check` 干净。
- [x] 5.3 新建会话中心，统一发会话号。`TextChatPage.vue` 进入页面改为 admit('text') 拿会话号（失败降级为不带号）；`brain/app.py` 删掉「首条消息+小时」推导兜底，无号请求改发一次性编号（`oneoff-`，不共享状态、不持久化）；`sessions_ledger` 文字/纯音频 admit 改走 `open_conversation`。验收：`test_session_center.py` 21 passed；文字页面会话号来自会话中心（前端 type-check 通过，真机验证随部署）。
- [x] 5.4 家长身份随会话号传递。文字链路原有（基线测试继续钉住）；语音接待程序新增 `resolve_parent_identity()`：优先房间元数据提示，否则经 `GET /internal/sessions/{id}/owner` 服务端查证，随 `X-Parent-User-Id` 带给大脑，查不到就不带头（宁缺不伪造）；`build_brain_llm` 支持该头。数字人通话引擎侧的请求头属引擎旧管线（Spec FR-020 锚点只列 api/app.py 与 voice-agent/agent.py 两个文件），Phase 6 迁入语音接待程序后由其携带收口。验收：文字代理与语音接待程序的测试均断言家长身份头。
- [x] 5.5 对话记忆存进数据库。大脑每轮开始（进程内无此会话时）经 `GET /internal/sessions/{id}/memory` 恢复阶段与要点，回答后经 `PUT` 写回（expires_at 滑动 2 小时）；fire-and-forget，无内部令牌整体关闭（本地/测试零打扰）。验收：测试里 `sm.reset_all()` 模拟重启后，下一轮仍读到对话阶段（stage_2）与要点（has_real_concern、core_topic）；`test_brain_state_machine.py` 47 passed。
- [x] 5.6 会话档案。大脑每轮经 `POST /internal/sessions/{id}/messages` 写家长行+回答行（同 turn_no，家长行分配号），带 total_ms/引用/模型版本/语言；`data_purge.py` 每 tick 调 `purge_expired_records()`（过期记忆 + 超 90 天档案），撤回同意清除名单加入 `session_memory`（FK 序首位）。验收：会话号可查每轮原话与耗时、91 天前记录被清除、撤回后 `session_memory` 与会话行一并删除（test_session_center.py）。
- [x] 5.7 文档和代码对齐。`docs/02` §9.4/§9.5 按代码重写（实际头名 `X-Minna-Session-ID`/`X-Minna-Language`/`X-Minna-Channel`/`X-Parent-User-Id`，服务间互认=内部令牌，原 HMAC 与 EdDSA 准入令牌标注未实现）；`docs/07` 登记 ACC-P5-01~09（含引擎存档开关 MINNA_PERSISTENCE_DISABLED）；架构图 01/02/03b/03c 按实际做法更新并重出 PNG。

### 第 6 阶段：语音合一

> 状态：已完成（2026-12-10，6.1–6.6 全部打勾）。6.1/6.2 免费语音半边落地（提交 `440ebd8`）；6.3 数字人迁线本机全链路跑通（提交 `3201690`：家长 token 元数据携带 conversation_id、agent 侧等待条件修复、账本 admit→join→finish→ended 探针闭环、gate2 真实 MiniMax TTFA 329–442ms/打断止损 2ms）；6.4 并发基线回填 AGENTS.md（提交 `46d08e7`，5–6 路稳定并发，目标服务器需重测）；6.5 引擎侧识别/合成退役（提交 `7917d60`，FR-005 身份契约拆至 `minna_core_identity.go` 保留）。语音接待程序 `ledger_client.py`：计费钟（首语启钟/暂停剔除/进位取整）；账本目标会话号 = 页面 admit 的会话中心会话号（经引擎透传进 LiveKit token 元数据），owner 查证通过才生效，查证不过整链路静默；同一会话号同时作为大脑 `X-Minna-Session-ID`。浏览器按 FR-027 不再上报时长；开场白走 `/internal/spoken-copy` 确认稿。真机项（口型/画面渲染、断页真机复验）随部署验收。

- [x] 6.1 语音接待程序通知业务 API。先只做免费语音，验证账本记录完整。验收：页面中途关闭后，账本记录仍然完整。（代码与测试完成：first-utterance/tick/finish 三接口接线 + 新增内部 tick 端点；真机断页验证随部署）
- [x] 6.2 语音接待程序播放固定文案。验收：剩两分钟时口播一次提醒，文案逐字一致。（代码与测试完成：提醒判定/文案/latch 单源在服务端 `_evaluate_usage_tick`，接待程序按 tick 结果口播一次；免费语音开场白改确认稿，`test_greeting_baseline.py` 钉住逐字文案与降级路径；真机口播随部署）
- [x] 6.3 数字人通话迁到语音接待程序。验收：`cv-engine/scripts/e2e_livekit_voice_verify.py` 通过；首响不超过 2.0 秒，打断响应不超过 500 毫秒；数字人有画面和口型。（本机栈跑通：gate1 会话契约 3/3、gate2 真实 MiniMax 双向 WS（TTFA 329–442ms ≤2.0s、打断止损 2ms ≤500ms）、gate3 15 轮结构钉住全过（yue/en 汇总标记项受 Wave15 阶段门对无上下文轮次闸「advice_in_opening」影响 3–4/5，HEAD 预存行为、非 6.3 引入）；探针链 admit→家长进房→conversation/owner 解析→账本→挂断 finish→ended 全通；口型/画面真机项随部署验收）
- [x] 6.4 实测这台服务器能同时带几路数字人通话。把结果写进 `AGENTS.md`。（本机基线已回填 AGENTS.md「数字人通话并发承载」：无真实音频 K 路基线，单 worker 阈值 0.7 下 5–6 路稳定并发、更高并发为调度排队非故障；瓶颈=job 初始化 CPU 尖峰触发负载阈值，扩容走多 worker 副本；目标服务器需按同脚本重测更新）
- [x] 6.5 下线引擎侧的识别和合成，删除 `minna_core_hooks.go` 和两个对应的插件测试文件。验收：`cd cv-engine && make build && make test` 通过；`git grep -n "minimax_tts_plugin\|qwen_asr_plugin"` 没有输出。（提交 `7917d60`：已删 minimax_tts/qwen_asr 插件及其测试、qwen 清单、归档探针与四个账本 hook；FR-005 身份绑定契约拆到 `minna_core_identity.go` 保留；gRPC 传输壳保留支撑旧管线与离线视频。make build EXIT=0、make test-go 全绿；make test-py 被沙盒 python 缺 pytest 阻塞（HEAD 预存环境缺口），以 venv pytest 190 passed/5 failed 代跑——5 个失败与 HEAD worktree 完全一致（litellm×4+openai_realtime×1），另有 4 个收集错误文件同为 HEAD 预存；验收 grep 在代码与配置零命中，剩余提及均为退役说明注释与历史文档）
- [x] 6.6 清理引擎配置，回填文档。（随 6.5 提交 `7917d60`：deploy/tencent-voice.yaml 移除退役插件引用；跟踪的 infra/config/cyberverse.yaml 本就无插件引用；AGENTS.md/claude.md 语音栈表与 devpack 文件地图同步指向 voice-agent；本轮 docs/13 文件地图两处行更新（插件行、语音参数行，VAD 基线按 voice-agent 实码 0.65s 核对）；本地 e2e scratch（config/cyberverse-e2e.yaml、server/bin/cyberverse-server-e2e）已删）

## Risks and mitigations

| 风险 | 影响 | 缓解 | 验证 |
| --- | --- | --- | --- |
| 语音切换期间，浏览器和语音接待程序同时上报时长 | 账本重复记账 | 迁移期间同一类事件只允许一个来源上报；账本的防重复键沿用现有机制 | 账本对账脚本结果为零差异 |
| 会话号规则改变后，已有的对话状态找不到 | 正在进行的通话接不上 | 在低峰时段发布；旧状态按原来的有效期自然过期 | 发布后打一通电话，前后两轮能接上 |
| 数据库迁移改动了正在使用的表 | 线上读写失败 | 迁移只加字段，不删字段，不改已有字段的类型；先在测试库演练 | 迁移后在测试库跑全部测试 |
| 删除引擎里的上游模块时删多了 | 引擎编译失败或某个还在用的接口消失 | 分四批删，每批都编译并跑测试 | `go build ./...` 和 `go test ./...` |
| 新的语音管线时延不达标 | 家长体验变差 | 旧管线在新管线验证通过之前保留，可以切回 | 时延门禁脚本 |
| 固定验证码关闭后家长登不进去 | 试点无法进行 | 真短信接通之前不关闭 | 用真短信登录一次 |
| 网关配置覆盖了线上多出来的路由 | 免费语音连不上 | 部署前对比差异，只改要改的地方，校验语法后重载 | 重载后免费语音通话一通 |
| 只留数据库一条路之后，没有数据库就跑不了测试 | 开发和自动检查都卡住 | 先准备好测试库，再开始第 4 阶段 | 0.5 的验收 |

## 最险的一步

第 6 阶段的 6.5，下线引擎侧的识别和合成。它同时改动了收费入口、计费来源和语音三样东西。

- 做法：6.1 到 6.4 全部通过之后再做；保留一个配置开关，能在一次重载之内切回旧管线；选择低峰时段发布。
- 放弃的做法：新旧两条管线长期并存。原因是两条并存时，合成和识别永远是两份，改一处要记得改另一处。

## Proof

验收准备分三层。

| 场景 | 场景已写清 | 现在能执行 | 实现后验收 |
| --- | --- | --- | --- |
| 不带令牌不能建会话（FR-005） | 是 | 是，单测 | `test_identity_verify.py` |
| 欢迎语先说、不计时（FR-003） | 是 | 否，需要数字人通话环境 | 真机通话，核对文案和账本 |
| 红线被违反时发布被拦下（FR-007） | 是 | 是 | 在预发环境故意违反一条 |
| 一条命令跑完全部检查（FR-008） | 是 | 否，要先有测试库 | 干净克隆上运行 |
| 旧语音回合下线后搜索为零（FR-011） | 是 | 是 | 三条搜索命令 |
| 只留数据库一条路（FR-016） | 是 | 否，要先有测试库 | 测试库上跑全部测试 |
| 跨通道切换算同一场对话（FR-019） | 是 | 否，依赖第 6 阶段 | 真机切换一次 |
| 时长由服务端上报（FR-027） | 是 | 否，依赖第 6 阶段 | 通话中途关页面，核对账本 |
| 语音时延达标（FR-026） | 是 | 是，但需要线上服务 | 时延门禁脚本 |

| 任务 | 验收时机 | 检查类型 | 场景 | 负责集中验收的步骤 |
| --- | --- | --- | --- | --- |
| 1.3 欢迎语 | 第 1 阶段 | 真机操作 | 进入通话，听第一句 | 1.3 |
| 1.5 验明身份 | 第 1 阶段 | 接口测试 | 不带令牌建会话 | 1.5 |
| 2.1 红线检查 | 第 2 阶段 | 脚本 | 故意违反一条红线 | 2.1 |
| 2.3 一键体检 | 第 2 阶段 | 脚本 | 干净克隆上运行 | 2.3 |
| 3.1 到 3.4 清理 | 第 3 阶段 | 搜索、构建、测试 | 全部测试通过 | 3.5 |
| 4.5 单路径 | 第 4 阶段 | 测试库上的全部测试 | 测试库上跑全部测试 | 4.8 |
| 5.3 到 5.6 会话中心 | 第 5 阶段 | 单测、接口测试 | 跨通道切换、记忆恢复、档案查询 | 5.7 |
| 6.3 迁管线 | 第 6 阶段 | 时延脚本、真机操作 | 打一通数字人通话 | 6.4 |
| 6.5 下线引擎侧语音 | 第 6 阶段 | 构建、测试、搜索 | 删除后全部通过 | 6.6 |

## Explicitly out of scope

- 四个试验工作区。
- 替换知识库内容，以及修改 `minna-core/minna/brain/knowledge.py` 里写死的书名对照。
- 安全告警的通知渠道。
- 短信服务的选型和接入，只做关闭固定验证码的开关。
- 评分的及格线，以及把评分作为上线门槛。
- 后台运营功能的新工作。
- 两个后台上传页是否合并。

## Alternatives rejected

- 两种通话都走引擎，删掉语音接待程序。不采用，因为数字人通话的质量问题都出在引擎这条旧管线上。
- 不合并管线，只把合成和识别的对接代码抽成共享模块。不采用，因为两条管线各自的问题还在。
- 新设一组会话中心接口。不采用，因为现有的两组接口已经覆盖准入和计时的全部事件，新增会让两套接口长期并存。
- 请求头的名字以文档为准。不采用，因为已有的测试和三条链路都按代码里的名字。
- 数据表全部新建。不采用，因为已有的数据要迁移，而只加字段就能满足需要。
- 内存和数据库两条路都留着，以后再删。不采用，因为两条路并存期间，生产走的那条路测试覆盖得少。
