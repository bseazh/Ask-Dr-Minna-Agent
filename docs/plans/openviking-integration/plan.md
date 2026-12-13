# Plan: 周博士数字人 MVP——可信网关、跨会话记忆、软准则对话与离线评测（四阶段）

Status: draft · Date: 2026-12-10
Reviewed by: 待确认 · Accepted by: —（未接受；不得据此编码）
修订：修订 4（2026-12-10）。修订 1 是初稿；修订 2 只更正锚点；修订 3 写入撰写期间工作区发生的变化，并更正两处口径；修订 4 把 Phase 2 的「差异文件」统一写成上游的名字 `memory_diff.json`，并补上它在上游的位置。逐条见文末「修订记录」。

方案依据：intent/openviking-integration/spec.md@d2a8a0db

本 Plan 只覆盖提出人点名的四个 Phase。Spec 里其余的必做项（家长记忆页、数字人通话身份贯通、同意书与合规答复回写、三处旧口径回写、真机演示）列在「Explicitly out of scope」，不是漏掉，是等四个 Phase 之后单独排。撰写本文的会话没有改任何业务代码；工作区里正在出现的业务代码改动来自另一个会话，见下面「为什么是 draft」第 5 条。

## 先读这里

四个 Phase 沿 J0 一场会话的时间线排布，顺序与 Spec D-12 的切换顺序一致（记忆页除外）：

| Phase | 管这场会话的哪一段 | 一句话目标 | 对应 Spec 决策 | 可独立验收的里程碑 |
|---|---|---|---|---|
| 1 可信网关 | 这场会话用到的书库底座 | 全仓库只有网关持根密钥、只有它直连 1933；18 本书归到数字人业务线账户 | D-5、D-8、N-1、SCN-14、SCN-18、SCN-24 | M1：这场会话的每次检索都经网关、带业务线身份；无鉴权直连返回 401 |
| 2 记忆提交与读取 | 会话结束之后、下一场开场之前 | 会话做完后异步提交提取，下一场开场带入六项核心信息 | D-6、D-7、N-2、N-3、N-6、SCN-08、SCN-15、SCN-16 | M2：一场会话结束后 5 分钟内提交完成并有对账结果；下一场提示里带六项事实 |
| 3 软准则与上下文 | 会话进行中的每一轮 | 每轮一次合并判定推进阶段，大脑自留 5000 字全量，噪音轮在判定前短路 | D-2、D-3、D-4、N-4、SCN-05、SCN-06、SCN-09～12 | M3：每轮模型调用次数不变，四类对话失败在回放集上减少，语音时延门禁照常通过 |
| 4 离线评测 | 把这场会话录成用例后反复回放 | 用例进配置文件，一键出三层前后对比与三态门禁 | D-10、N-5、SCN-21～23 | M4：加一条用例只改 yaml；三层各一份改造前、改造后同集数据 |

**为什么是 draft，不是 accepted**

1. Spec 文件自身状态仍是 draft（提出人在对话里确认的是更早的 `0b384d69` 版，之后只更新过一处行号引用）。
2. 有 18 项需要提出人或技术负责人裁决，见文末「待确认清单」。其中四项会改变文件清单或执行顺序：`cv-engine/scripts/` 三个脚本由谁改（第 3 项）、白名单放行口径（第 5 项）、云端通道是否收口（第 6 项）、`AGENTS.md` 工作区改动的处置（第 16 项）。
3. 两个实现细节要在真实 OpenViking 上探测后才能定稿：`memory_diff.json` 从哪里读、补写与单条删除走哪个接口（Phase 2 步骤 2.1）；生产 0.5.5 在开发模式下是否认身份头（Phase 1 步骤 1.1）。
4. Phase 1 涉及鉴权与租户边界、Phase 2 涉及数据库迁移与跨家长隔离，按 plan-first 的分级属于高风险，需要技术负责人会签。
5. **另一个会话已经在按这份 Plan 的修订 1 实施。** 仓库根有一个未跟踪文件 `OVERNIGHT_REPORT.md`（2026-12-10 12:28；2026-12-13 起移到 `docs/reports/OVERNIGHT_REPORT.md` 入库），写明夜间无人值守执行把修订 1 当作「提出人本夜视为已批准」，正在做四个 Phase（本地提交到 main、不推送，不做 1.10 生产切换），并用「提出人预授权」代替技术负责人会签。下文把它叫作**并行执行**。撰写本 Plan 的会话没有参与它的任何一步，也没碰过它的文件。它的授权范围和「只输出计划、等审核」的说法对不上，需要提出人裁决（待确认第 18 项）；裁决之前本 Plan 仍是 draft。

**不触碰的边界**：数字人渲染（`cv-engine/frontend/` 下的数字人页面与百度曦灵推流）、ASR 与 TTS 通道（`cv-engine/voice-agent/`、`cv-engine/inference/` 的识别与合成插件）、Go 引擎（`cv-engine/server/`）。本 Plan 在 `cv-engine/` 下只动本地启动与自检脚本，以及一处无消费者的前端开发代理配置。

## Baseline and upstream anchors

| 锚点 | 修订/基线 | 确认依据 | 执行依赖或集成条件 |
|---|---|---|---|
| 当前代码 | `main@75756b9b9ce9400e69c4dd60e51f65b38cf53e73`（提交时间 2026-12-10 03:16:57 +0800） | 2026-12-10 只读扫描：`git rev-parse HEAD`、`git status --short` | 执行前重新核对 HEAD；若基线前移，先做一次只读 re-pin |
| 方案依据 Spec | `intent/openviking-integration/spec.md`，内容 sha256 `d2a8a0db`（470 行，未跟踪，文件内状态 draft） | 提出人 2026-12-10 在对话中确认的是 `0b384d69` 版；之后只把约束里一处行号引用随 `AGENTS.md` 重排更新 | **Spec 被明确接受之前，本 Plan 不得转为 accepted** |
| 上游 Intent | `intent/openviking-integration/intent.md`，内容 sha256 `21f277c0` | 同上 | 仅作背景，不直接消费 |
| 仓库指令 | `AGENTS.md`（工作区有未提交改动：17 增 55 删） | `git status --short` 显示 ` M AGENTS.md`；本 Plan 引用的行号按工作区版本 | 改动不是本任务产生的，不触碰；需提出人决定提交或还原 |
| 四岗分工 | `.claude/skills/minna/SKILL.md:19-21`（已被 git 跟踪） | 后端岗独占 `minna-core/`、`cv-engine/server/`、`cv-engine/inference/`；前端岗独占 `cv-engine/frontend/`；运维岗独占 `deploy/` | `cv-engine/scripts/` 未在分工表点名，归属见待确认第 9 项 |
| 政策目录 | `.agents/skills/` 在仓库内不存在 | `ls` 报 No such file；`.gitignore:28` 忽略整个 `.agents/` | Spec FC-13 未裁决；本 Plan 以 `AGENTS.md` 与 `.claude/skills/` 为准 |
| OpenViking 上游源码 | `volcengine/OpenViking@af5978f`（本机检出 `~/project/minna/OV`，无版本标签） | 只读核对鉴权、会话、检索接口与文档 | **只作契约参考，不作执行基线**：生产实例是 0.5.5，能力未实测（FC-5）；本机安装的是 0.5.6 |
| OpenViking 运行实例 | 生产 `127.0.0.1:1933`（systemd 单元 `openviking`，配置 `~/.openviking/ov.conf`），0.5.5，鉴权模式与身份头行为未实测，探活脚本现在不带任何身份直连。本机 1933：2026-12-10 03:16 基线扫描时无监听，同日 12:30 复查时已有监听，是 0.5.6、开发模式，由并行执行拉起，不属于本任务 | `deploy/health_watchdog.sh:227-240`、`docs/08_部署与测试入口.md:126`；本机复查用 `lsof -nP -iTCP:1933 -sTCP:LISTEN` | Phase 1 的本地验证需要一个本机实例：执行前先复查 1933，有就确认归属后复用，没有再自己起并在结束时收掉；生产只做只读探针 |
| 书库源文件 | 18 本 PDF 在本机 `~/project/minna/000-Assets/Parenting books`（含 `Incredible years` 子目录），合计约 80 MB；清单在上游检出目录的未跟踪文件 `books_manifest.json` | 只读 `ls` 与 `du`；`000-Assets/` 被 `.gitignore:14` 忽略 | 重灌脚本从本机路径读取，PDF 与清单不入库 |

本 Plan 没有 `upstream-expected` 条目：没有上游 Notma 任务，所有新增路径都由本任务拥有。

### 本 Plan 新造的四个名字

| 名字 | 在本 Plan 里的含义 | 为什么要先定义 |
|---|---|---|
| 网关（OpenViking Gateway） | 业务 API 进程内的 `minna/ov_gateway/` 包，路由前缀 `/api/v1/internal/ov` | 与 OpenViking 自带的网关区分：自带网关不支持可信身份模式（Spec 证据 OV-18，上游文档 `docs/zh/guides/22-gateway-operations.md:24`） |
| SessionManager | `minna/ov_gateway/session_manager.py` 里的类，封装「建会话、同步转写、提交、查进度、归档重试、读 `memory_diff.json`、删会话」 | 与 Go 引擎里的同名类 `cv-engine/server/internal/orchestrator/session.go` 无关，后者不触碰 |
| ContextAssembler | `minna/brain/context_assembler.py` 里的类，按会话编号维护 5000 字全量上下文 | 与上游 `openviking/retrieve/context_assembler/` 同名但无关；AGPL 边界下只走 HTTP，不 import |
| Dreaming | 会话结束后 OpenViking 的离线提取阶段：从提交被受理，到提取完成、对账结束 | 上游代码与文档里没有这个词，是提出人的叫法；闭环指「触发、同步、提交、轮询、对账、下一场带入」六步 |

### 配置位

全部用环境变量占位，不含任何真实值。密钥只进服务器 `/etc/minna/env`（`deploy/minna-api.service:11-14`）。

| 变量 | 新增或既有 | 使用方 | 说明 |
|---|---|---|---|
| `OPENVIKING_SELFHOST_API_BASE` | 既有 | 业务 API 进程（网关） | 自建 OpenViking 地址；生产已设为 `http://127.0.0.1:1933` |
| `OPENVIKING_ROOT_API_KEY` | 新增 | 业务 API 进程 | 根密钥，与 `ov.conf` 里 `server.root_api_key` 同值；切到可信模式后必填 |
| `MINNA_OV_ACCOUNT` | 新增 | 业务 API 进程 | 业务线账户名，默认 `dr-minna`；评测栈设 `dr-minna-eval` |
| `MINNA_OV_SERVICE_USER` | 新增 | 业务 API 进程 | 服务身份用户名，默认 `svc-minna` |
| `MINNA_OV_FIND_THRESHOLD` | 新增 | 业务 API 进程 | `find` 相似度阈值，默认 0.45。**这是未校准的占位值**：本机 0.5.6 上三个真实问题各取前 5 条，分数都在 0.73 到 0.79，0.45 一条也拦不住；要补测不相关问题、并在生产 0.5.5 上复测之后才能定 |
| `MINNA_OV_FIND_TOP_K` | 新增 | 业务 API 进程 | `find` 返回条数上限，默认 3 |
| `MINNA_OV_GATEWAY_BASE` | 新增 | 大脑、worker | 网关所在业务 API 的地址；未设时取 `MINNA_CORE_API_BASE`，再退到 `http://127.0.0.1:18110`；显式设为空串表示关闭自建检索这条腿（测试与熔断用） |
| `MINNA_CORE_INTERNAL_TOKEN` | 既有 | 业务 API、大脑、worker | 内部令牌（`minna-core/minna/domains/sessions_ledger/router.py:557`）；未配置时内部面整体关闭 |
| `MINNA_LONGTERM_MEMORY_ENABLED` | 新增 | 业务 API、大脑、worker | 长期记忆总开关，默认关 |
| `MINNA_MEMORY_COMMIT_IDLE_SECONDS` | 新增 | worker | 空闲多少秒算会话做完，默认 300 |
| `MINNA_MEMORY_RETENTION_DAYS` | 新增 | worker | 记忆保留天数；未配置则不做到期清除（等 FC-15） |
| `MINNA_ROUTER_ENABLED` | 新增 | 大脑 | 合并判定开关，默认关 |
| `MINNA_ROUTER_TIMEOUT_S` | 新增 | 大脑 | 判定超时秒数；初值等改造前基线量出后定（FC-12） |
| `MINNA_CONTEXT_MAX_CHARS` | 新增 | 大脑 | 在线上下文上限，默认 5000 |
| `EVAL_JUDGE_BASE_URL`、`EVAL_JUDGE_API_KEY`、`EVAL_JUDGE_MODEL` | 新增 | 评测进程 | 境内裁判模型 |
| `EVAL_BRAIN_BASE`、`EVAL_BRAIN_TOKEN` | 既有（`minna-core/scripts/eval_22_questions.py:64` 起） | 评测进程 | 被测大脑地址与令牌 |

### 上游接口参考（OpenViking 检出 `af5978f`，非执行基线）

| 用到的上游行为 | 位置 | 对本 Plan 的约束 |
|---|---|---|
| 可信模式校验根密钥与身份头 | `openviking/server/auth/plugins/trusted.py:139-151`、`:190-198` | 每个请求都要带 `X-API-Key`、`X-OpenViking-Account`、`X-OpenViking-User` |
| 开发模式也读身份头 | `openviking/server/auth/plugins/dev.py:31-44` | 决定「先重灌、后切换」是否可行。本机 0.5.6 上已实测生效（步骤 1.1）；生产 0.5.5 未实测 |
| 写消息会隐式建会话，写后可能触发自动提交 | `openviking/server/routers/sessions.py:847`、`:872-877`、`:903` | 必须先显式建会话并带上记忆白名单、关自动提交 |
| 单批最多 100 条；改会话配置可关自动提交 | `openviking/server/routers/sessions.py:170-174`、`:446-478` | 同步转写按 100 条分批 |
| 两阶段提交与归档重试 | `openviking/server/routers/sessions.py:736-776`、`:779-825` | 受理不等于完成；失败的归档会堵住后续提交 |
| 提交把记忆变更写进归档目录的 `memory_diff.json`，提交结果里带它的地址 | `openviking/session/session.py:2562-2576`、`:2590-2606`、`:3019-3037`、`:3110-3111`；人工核对见 `docs/zh/getting-started/09-memory.md:64` | 对账以这个文件为准，重点看 `skipped_operations`；归档里留有它而长期记忆一步没完成时上游拒绝继续（`openviking/session/session.py:2270-2276`）。服务端路由里没有同名的读取口（`openviking/server/` 下搜不到 `memory_diff`），能否经 HTTP 读到要在步骤 2.1 实测 |
| `find` 与 `search` 是不同服务方法 | `openviking/server/routers/search.py:128-149`、`:385-417`、`:493-528` | 书库继续走 `search`，`find` 只用于阈值与条数受控的取数 |
| 记忆策略只有四个字段，其中的类型名会按已知类型校验 | `openviking/session/memory_policy.py:18`、`:81-84`、`:128-135`；内置类型见 `docs/zh/api/16-memory.md:5-17` | 显式传 `profile`、`preferences`、`entities`、`events` 四类，不含 `experiences`（它会连带激活 `cases` 与 `trajectories`）；工作记忆开关保持关闭 |

## Files that change

路径相对仓库根。标「本任务」的都由后端岗实施，除非所有者列另写。`docs/07_验收对照表.md` 的登记四个 Phase 都要做，只在 Phase 1 表里列一次。**状态一律按基线提交 `75756b9` 判定，不看工作区**：并行执行从 2026-12-10 12:28 起在按修订 1 实施，工作区里已经陆续出现下表的新增路径（12:37 已见 `minna-core/minna/ov_gateway/` 下六个文件、`minna-core/minna/brain/ov_client.py` 与 `minna-core/scripts/ov_tenant_probe.py`），也开始改 `brain/app.py` 与 `brain/knowledge.py`。这些不是撰写本 Plan 时产生的，也不改变它们相对基线的状态。

### Phase 1：可信网关、多租户、书库归位、`find` 阈值与前 3 条

| 状态 | 文件 | 动作 | 所有者/来源 | 为什么 | 执行前核对 |
|---|---|---|---|---|---|
| new-by-this-task | `minna-core/minna/ov_gateway/__init__.py` | 新增 | 本任务 | 网关包声明（Spec D-5、N-1） | 父目录 `minna-core/minna/` 存在 |
| new-by-this-task | `minna-core/minna/ov_gateway/config.py` | 新增 | 本任务 | 全仓库唯一读取 OpenViking 地址、根密钥、账户名、`find` 阈值与条数的运行代码 | 目录 `minna/ov_gateway/` 当前不存在 |
| new-by-this-task | `minna-core/minna/ov_gateway/client.py` | 新增 | 本任务 | HTTP 客户端：注入根密钥与身份头、URI 白名单、原样转发 UTF-8 请求体、错误归一、延迟日志只记指纹 | 同上 |
| new-by-this-task | `minna-core/minna/ov_gateway/identity.py` | 新增 | 本任务 | 服务身份与家长身份；家长一律按对话编号重新解析归属人，不采信调用方自报 | 复用 `session_center/service.py:201-213` |
| new-by-this-task | `minna-core/minna/ov_gateway/knowledge.py` | 新增 | 本任务 | 书库方法：检索、`find` 前几条、取正文、书架、导入、查任务、删书 | 同上 |
| new-by-this-task | `minna-core/minna/ov_gateway/router.py` | 新增 | 本任务 | `/api/v1/internal/ov/*` 路由，全部校验内部令牌 | 复用 `sessions_ledger/router.py:584-593` |
| new-by-this-task | `minna-core/minna/brain/ov_client.py` | 新增 | 本任务 | 大脑里唯一碰网关的模块 | 同上 |
| new-by-this-task | `minna-core/tests/domains/test_ov_gateway.py` | 新增 | 本任务 | 网关单测，外加「运行代码零直连」静态扫描 | 放 `tests/domains/` 才进默认门禁 |
| new-by-this-task | `minna-core/scripts/ov_tenant_probe.py` | 新增 | 本任务 | 探针：版本、鉴权模式、身份头是否生效、记忆类型名、`find` 分数刻度 | 基线提交里不存在。**工作区当前已有同名未跟踪文件**，是并行执行在 2026-12-10 12:29 写的；接手时先读它、对齐，不要重复新建。它会建几个一次性会话，只能对本机或预发实例跑，不能对生产跑（步骤 1.1）；不打印密钥 |
| new-by-this-task | `minna-core/scripts/ov_reimport_books.py` | 新增 | 本任务 | 经网关把 18 本书重灌进业务线账户，带 `--verify-only` | PDF 与清单不入库 |
| new-by-this-task | `deploy/openviking/ov.conf.example` | 新增 | 本任务，运维岗 | 配置样例，占位无真值 | 父目录 `deploy/openviking/` 不存在 |
| new-by-this-task | `deploy/openviking/render_ov_conf.py` | 新增 | 本任务，运维岗 | 服务器侧合并渲染 `~/.openviking/ov.conf`：只改 `server.auth_mode` 与 `server.root_api_key`，其余键保留，权限 600，不回显 | 同上 |
| existing | `minna-core/minna/api/app.py:128-135` | 修改 | 本任务 | 挂载网关路由；不进 `DOMAINS`（`:29-37`） | `create_app` 在 `:121` |
| existing | `minna-core/minna/brain/app.py:133-142`、`:236-248`、`:251-260`、`:270-434`、`:436-438`、`:813-826` | 修改 | 本任务 | 删自建直连变量、旧版本地检索与旧 `retrieve_context`；保留白名单抓取并接到深检索；`/health` 的 `knowledge_loaded` 改看网关配置；检索调用改走网关并必传白名单 | Spec D-12 下线清单前两行与 FC-16 |
| existing | `minna-core/minna/brain/knowledge.py:475-496`、`:568-750` | 修改 | 本任务 | 两个直连函数改走网关客户端；下钻编排留在大脑；白名单必传 | Spec D-12 第三行 |
| existing | `minna-core/minna/worker/ov_ingest.py:48-56`、`:67-85`、`:114-119`、`:122-276`、`:415` | 修改 | 本任务 | 自建这条腿改走网关的服务身份路由；云端腿不动 | worker 是独立进程，必须走 HTTP |
| existing | `minna-core/minna/domains/knowledge/router.py:62-68`、`:769-839`、`:842-886` | 修改 | 本任务 | 删 `_selfhost_ov_base`；后台测试检索与书架列举改调网关函数 | 与网关同进程，直接调函数 |
| existing | `minna-core/tests/conftest.py:78-86`、`:114-215` | 修改 | 本任务 | 假上游处理器（`:114-176`）与两个夹具（`:178-215`）改成「假网关」：走网关路径、校验内部令牌、响应保持 OpenViking 形状 | 用夹具的是入库与后台两个测试文件 |
| existing | `minna-core/tests/domains/test_selfhost_ov.py:46-52`、`:117-120`、`:163-188`、`:218-300` | 修改 | 本任务 | 两个测试侧直调假上游的辅助函数改走假网关；三处把大脑指向假 1933 的接线、四处 worker 环境变量同步 | 文件存在 |
| existing | `minna-core/tests/domains/test_brain_knowledge_deep.py:34`、`:91`、`:476-481`、`minna-core/tests/domains/test_brain_state_machine.py:198`、`:221`、`:258-263`、`minna-core/tests/domains/test_brain_leak_redline.py:48`、`:128-135`、`:174-364`、`minna-core/tests/domains/test_brain_guardrails.py:40`、`minna-core/tests/domains/test_brain_summary_channel.py:179-227`、`minna-core/tests/domains/test_brain_memory.py:406-411`、`minna-core/tests/domains/test_media_ov_pipeline.py`、`minna-core/tests/domains/test_knowledge.py:751-849` | 修改 | 本任务 | 各文件自带的上游假处理器不动，接线从「改 `OV_SELFHOST_BASE` 指向假 1933」换成「把网关客户端指向假网关」；旧 `retrieve_context` 的 10 处测试调用改调 `retrieve_context_deep` | 接线共 10 处，分布在六个文件 |
| existing | `deploy/health_watchdog.sh:227-240` | 修改 | 本任务，运维岗 | 探活改走网关；切换前后都要能过 | 汇总行在 `:346` |
| existing | `deploy/minna-api.service:11-14` | 修改 | 本任务，运维岗 | 注释补新环境变量名，不含值 | — |
| existing | `.claude/skills/minna-cloud-ops/SKILL.md:24-32` | 修改 | 本任务，运维岗 | 自检命令不再匿名直连 1933 | 文件已被 git 跟踪 |
| existing | `cv-engine/scripts/minna_run.py:36-80` | 修改 | 待确认（建议后端岗） | 新增可选服务名 `core`，本地才有网关 | 现有 `commands` 只有四个服务 |
| existing | `cv-engine/scripts/e2e_wave16_dialogue_quality_verify.py:385-406`、`:589-600` | 修改 | 待确认（建议后端岗） | 同时拉起业务 API，引用门禁才有数据 | — |
| existing | `cv-engine/scripts/e2e_wave15_state_machine_verify.py:301-342` | 修改 | 待确认（建议后端岗） | 两个子进程给同一个内部令牌与网关地址 | — |
| existing | `minna-core/scripts/eval_22_questions.py:343` | 修改 | 本任务 | 报告文案里的检索链路描述随实现更新 | — |
| existing | `cv-engine/frontend/vite.config.ts:10-11`、`:24-29` | 修改（可选收尾） | 前端岗 | 删无消费者的 `/openviking-api` 开发代理 | 前端源码里无引用 |
| existing | `docs/02_开发与接口规范.md:126-154`、`:428-441`、`:465-473` | 修改 | 本任务 | 环境变量清单、9.5a 与 9.5c 两张内部接口表；顺手更正 `:145` 的令牌变量名 | — |
| existing | `docs/08_部署与测试入口.md:121-126`、`docs/13_项目目录与文件功能地图.md:97`、`:175`、`docs/21_真机与腾讯云上线验收指南.md:186-196`、`docs/07_验收对照表.md:167-183` | 修改 | 本任务，运维岗会签 | 部署、文件地图、切换说明、验收登记 | — |

网关路由定稿（内部面，全部校验 `X-Internal-Token`；公网侧已被 `deploy/call-minna.caddy:51-53` 挡住）：

| 方法 | 路径 | 用途 | 身份 |
|---|---|---|---|
| POST | `/api/v1/internal/ov/knowledge/search` | 书库检索（深检索第一层） | 服务身份 |
| GET | `/api/v1/internal/ov/knowledge/content/read`、`…/overview` | 下钻取正文；`uri` 必须在放行范围内 | 服务身份 |
| POST | `/api/v1/internal/ov/knowledge/find` | 按阈值取前几条 | 服务身份 |
| GET | `/api/v1/internal/ov/knowledge/shelf` | 书架列举 | 服务身份 |
| POST | `/api/v1/internal/ov/resources/upload`、`POST /api/v1/internal/ov/resources`、`GET /api/v1/internal/ov/tasks/{任务号}` | 入库两步与查进度 | 服务身份 |
| DELETE | `/api/v1/internal/ov/resources` | 删书（WebDAV 加旧接口兜底） | 服务身份 |

URI 放行范围：只放行 `viking://resources/` 与按对话编号解析出的家长自己的 `viking://user/{家长编号}/`，其余一律 400 `OV_URI_FORBIDDEN`。

### Phase 2：SessionManager、异步提交闭环、记忆读取

| 状态 | 文件 | 动作 | 所有者/来源 | 为什么 | 执行前核对 |
|---|---|---|---|---|---|
| new-by-this-task | `minna-core/minna/ov_gateway/session_manager.py` | 新增 | 本任务 | SessionManager：显式建会话并带记忆白名单、关自动提交；分批同步；提交；查进度；归档重试；读 `memory_diff.json`；删会话 | 建会话必须在写消息之前（上游会隐式建不带白名单的会话） |
| new-by-this-task | `minna-core/minna/ov_gateway/memory.py` | 新增 | 本任务 | 情景记忆取前 3 条、六项事实、六项核对、删除某位家长的两类记忆 | — |
| new-by-this-task | `minna-core/minna/domains/memory_commit/__init__.py`、`…/service.py` | 新增 | 本任务 | 任务入队与幂等、水位、取消、四道触发的查询、家长记忆设置 | 与 `domains/session_center/` 同级 |
| new-by-this-task | `minna-core/minna/worker/memory_commit.py` | 新增 | 本任务 | 每拍：认领、同步转写、提交、轮询、对账、告警；单拍限时，不在拍内等提取完成 | 与 `worker/data_purge.py:64-107` 同一种 tick 写法 |
| new-by-this-task | `minna-core/minna/brain/longterm_memory.py` | 新增 | 本任务 | 会话开始取六项事实；每轮取情景记忆 | 大脑只经 `brain/ov_client.py` |
| new-by-this-task | `minna-core/alembic/versions/20261210_0004_memory_commit.py` | 新增 | 本任务 | 迁移 `0004_memory_commit`，前序 `0003_session_center` | 文件名日期以实际创建日为准 |
| new-by-this-task | `minna-core/tests/domains/test_memory_commit.py`、`test_memory_isolation.py` | 新增 | 本任务 | 提交闭环单测；四条隔离测试（ACC-P7-09） | 放 `tests/domains/` 才进默认门禁 |
| new-by-this-task | `minna-core/scripts/e2e_memory_commit_roundtrip.py` | 新增 | 本任务 | 真实栈回放「第一场、提交、第二场」 | 自己拉起的进程自己收 |
| new-by-this-task（Phase 1 建，Phase 2 扩） | `minna-core/minna/ov_gateway/router.py`、`identity.py`、`config.py`、`client.py`、`minna-core/minna/brain/ov_client.py` | 扩展 | 本任务 | 加会话、记忆、删除三类路由与归属校验 | — |
| existing | `minna-core/minna/db/models.py:188-230` 之后 | 修改 | 本任务 | 新增 `memory_commit_jobs` 与 `parent_memory_settings` 两张表，都带 `school_id` | 现有 19 张表 |
| existing | `minna-core/minna/api/app.py:190-192` | 修改 | 本任务 | 会话键归属校验：归属人存在且不是当前家长则 403；归属人不存在则放行但读不到记忆 | Spec SCN-01、FC-14 |
| existing | `minna-core/minna/domains/sessions_ledger/router.py:431-474`、`:769-812` | 修改 | 本任务 | 两个结束入口在置为结束前尽力入队一次，失败不影响结束 | 只做 best-effort |
| existing | `minna-core/minna/brain/app.py:752-762`、`:813-826` | 修改 | 本任务 | 会话恢复处读六项事实；情景记忆与书库检索并行 | — |
| existing | `minna-core/minna/brain/prompts.py:253-291` | 修改 | 本任务 | 扩展记忆引导段：旧记忆只做背景、带「上次说的日期」、不主动提上次话题 | Spec D-7 |
| existing | `minna-core/minna/domains/auth_consent/service.py:521` 起 | 修改 | 本任务 | 撤回同意时一并删除 OpenViking 里的记忆与会话副本（N-6） | 路由入口在 `auth_consent/router.py:380-385` |
| existing | `minna-core/minna/domains/safety_admin/persistence.py:526-563`、`minna-core/minna/worker/data_purge.py:40-47`、`minna-core/tests/domains/test_phase5_session_baseline.py:190` | 修改 | 本任务 | 按家长清除行时带上两张新表；基线断言同步 | 现断言是精确相等 |
| existing | `deploy/minna-worker.service:19` | 修改 | 本任务，运维岗 | tick 循环加第三拍 | — |
| existing | `minna-core/tests/conftest.py:23-42` | 修改 | 本任务 | `BUSINESS_TABLES` 加两张新表 | 截断顺序按外键 |
| existing | `docs/02_开发与接口规范.md:428-441`、`:465-473`、`docs/08_部署与测试入口.md`、`docs/13_项目目录与文件功能地图.md:175` | 修改 | 本任务 | 接口表、部署开关、文件地图 | — |

### Phase 3：YAML 软准则、合并判定、ContextAssembler、噪音前置拦截

| 状态 | 文件 | 动作 | 所有者/来源 | 为什么 | 执行前核对 |
|---|---|---|---|---|---|
| new-by-this-task | `minna-core/minna/brain/dialogue_guidelines.yaml` | 新增 | 本任务 | 五个阶段各自的进入条件、退出准则、提问预算、重问上限、可跳过情形 | 阶段编号沿用 `state_machine.py:67-71` |
| new-by-this-task | `minna-core/minna/brain/guideline_router.py` | 新增 | 本任务 | 加载校验、合并判定、结构校验、合法值校验、超时回退、原因码；带 `--check` 自检入口 | 判定结果的应用写在这里 |
| new-by-this-task | `minna-core/minna/brain/context_assembler.py` | 新增 | 本任务 | 按会话编号维护全量上下文，5000 字封顶，重启后回灌 | — |
| new-by-this-task | `minna-core/tests/domains/test_brain_guideline_router.py`、`test_brain_context_assembler.py` | 新增 | 本任务 | 判定与上下文的单测 | — |
| existing | `minna-core/minna/brain/app.py:717-722`、`:744-826`、`:953-961`、`:985-991` | 修改 | 本任务 | 上下文换源；主流程插入合并判定；删两处答后后台抽取调用 | — |
| existing | `minna-core/minna/brain/memory.py:327-433` | 修改 | 本任务 | 删后台抽取；保留 `WorkingMemory`（`:170`）与 `merge_llm`（`:224`） | Spec D-12 |
| existing | `minna-core/minna/brain/guards.py:85-110`、`:202-237` | 修改 | 本任务 | 依回放集扩噪音特征 | `classify_input` 在 `:554`，位置不动 |
| existing | `minna-core/minna/domains/session_center/router.py:83-91`、`minna-core/minna/domains/session_center/service.py:300-361` | 修改 | 本任务 | 新增内部只读转写接口供回灌 | 与现有写转写接口并列 |
| existing | `minna-core/requirements.txt` | 修改 | 本任务 | 声明 PyYAML（环境里已有 6.0.3，只是没声明） | 13 行，无此声明 |
| existing | `minna-core/scripts/run_domain_tests.sh:21-26` | 修改 | 本任务 | brain 目标加两个新测试文件 | 现为六个文件 |
| existing | `minna-core/tests/domains/test_brain_memory.py:306-325`、`:333-395`、`:396-483`、`:484-517`、`:558-599`、`minna-core/tests/conftest.py:78-86` | 修改 | 本任务 | 后台抽取用例改写；`MINNA_MEMORY_UPDATE` 夹具语义变化 | — |
| existing | `minna-core/minna/brain/state_machine.py` | **不改** | — | 规则版保留为回退（Spec D-3、D-12 末行） | 熔断关闭时行为与改造前一致，用现有 `test_brain_state_machine.py` 证明 |
| existing | `docs/13_项目目录与文件功能地图.md:175`、`docs/08_部署与测试入口.md` | 修改 | 本任务 | 文件地图与开关说明 | — |

### Phase 4：离线三层评测

| 状态 | 文件 | 动作 | 所有者/来源 | 为什么 | 执行前核对 |
|---|---|---|---|---|---|
| new-by-this-task | `minna-core/evals/__init__.py`、`README.md` | 新增 | 本任务 | 包声明与使用说明 | 目录 `minna-core/evals/` 不存在 |
| new-by-this-task | `minna-core/evals/datasets/replay_cases.yaml` | 新增 | 本任务 | 回放用例：多轮台词、两场之间的提交、注入错字与同音字的变体 | 目录不能叫 `data/`（`.gitignore:19`） |
| new-by-this-task | `minna-core/evals/datasets/retrieval_golden.yaml` | 新增 | 本任务 | 黄金集：问题到应命中的书与章节 | 初版从 `docs/eval/ov_knowledge_question_list.md` 整理，原文件不动 |
| new-by-this-task | `minna-core/evals/datasets/thresholds.yaml` | 新增 | 本任务 | 各层阈值；未填即「未判定」 | 等提出人拍定（FC-10） |
| new-by-this-task | `minna-core/evals/replay.py` | 新增 | 本任务 | 按用例实跑大脑：多轮回放、会话键、两场之间触发提交 | — |
| new-by-this-task | `minna-core/evals/retrieval_probe.py` | 新增 | 本任务 | 同一个探针分别打基线树与被测树的 `retrieve_context_deep` | 用 `PYTHONPATH` 切换被测树 |
| new-by-this-task | `minna-core/evals/judge.py` | 新增 | 本任务 | 境内模型裁判 | 沿用大脑的大模型配置口径 |
| new-by-this-task | `minna-core/evals/metrics.py` | 新增 | 本任务 | 召回率、幻觉率、六项覆盖、四类对话失败计数 | — |
| new-by-this-task | `minna-core/evals/gate.py`、`run_eval.py` | 新增 | 本任务 | 三态门禁、前后对比、产物落盘、单命令入口 | — |
| new-by-this-task | `minna-core/tests/domains/test_evals_datasets.py` | 新增 | 本任务 | 配置文件结构校验 | 放 `tests/domains/` 才进默认门禁 |
| existing | `minna-core/scripts/eval_score.py`、`eval_22_questions.py` | **不改** | — | 旧脚本保留（Spec SCN-22） | — |
| existing | `docs/07_验收对照表.md:167-183`、`docs/08_部署与测试入口.md`、`docs/13_项目目录与文件功能地图.md:175` | 修改 | 本任务 | 登记验收项与评测入口 | — |

评测产物落 `docs/reports/eval/eval_p7_<时间戳>/`（沿用该目录现有的扁平命名），每次一份 `summary.md` 加三层各一份 JSON 与 `compare.md`；只含合成用例，不含任何真实家长转写或记忆正文。

## Order of work

顺序固定为 Phase 1、2、3、4。Phase 2 与 Phase 3 都改 `brain/app.py` 主流程（`:744-826`），必须串行；Phase 4 的改造前基线用 worktree 检出 `75756b9` 另起端口取数，不依赖前三个 Phase 的进度，可以并行开工。

### Phase 1：可信网关、多租户、书库归位

目标：书库链路行为不变（命中、排序、引用卡），但每一次访问都经网关并带业务线身份。

- [ ] 1.1 探针，分本机与生产两段。先核 `systemctl cat openviking` 的运行用户与配置路径。要回答五件事：实例版本；当前鉴权模式；开发模式下带身份头是否落到对应账户；`profile` 等四个记忆类型名是否被接受；`find` 的分数刻度。
  - 本机一段已有结果，不用重跑。2026-12-10 12:29，并行执行在本机 0.5.6（开发模式）上跑出：身份头生效，探针账户下看得到自己建的会话，默认账户下看不到；四个类型名全部被接受；`find` 对三个真实问题各取前 5 条，分数都落在 0.73 到 0.79 之间。结果文件是 `/tmp/ov_phase1_probe_result.json`，在仓库外、会被系统清理，要留证得另存。这只是 0.5.6 的结论，代替不了生产 0.5.5。
  - 生产一段只能只读。`AGENTS.md:56` 规定线上自检只能做只读操作，Spec FC-5 要的也是只读探针。读接口能答三件事：版本、鉴权模式、`find` 的分数刻度（真实问题与不相关问题各打几条，只有真实问题的样本定不出阈值）。身份头与类型名这两问靠读接口验不出来，生产上退一步：只读查看已安装包里鉴权插件的源码，看开发模式那一段读不读身份头。要行为级的证据，就在本机装一个与生产同版本的实例来跑。
  - 现有探针脚本不能原样拿到生产上跑。并行执行写的 `minna-core/scripts/ov_tenant_probe.py` 为了验后两问，会建几个一次性会话再删掉，这是写操作：在本机的一次性实例上没问题，在生产上违反只读规定。接手时给它加一个只读开关并默认只读，或者让后两问只在明确的非生产地址上才跑。
- [ ] 1.2 网关骨架：`config.py`、`client.py`、`identity.py`、`knowledge.py`、`router.py`，在 `api/app.py:128-135` 挂载。这一步要落实：根密钥与三个身份头；URI 白名单；原样转发 UTF-8 请求体（现有代码特意不用 `json=`，因为 httpx 会把中文转义成 ASCII，自建实例会漏命中甚至 504，见 `knowledge.py:476-482`）；延迟日志保留 `selfhost_error:` 与 `error:` 两种状态前缀（语音门禁靠它判 SKIP，`e2e_livekit_voice_verify.py:490-499`）。
- [ ] 1.3 `find` 阈值与前 3 条：`knowledge.py` 的 `find_top_k`，读 `MINNA_OV_FIND_THRESHOLD` 与 `MINNA_OV_FIND_TOP_K`；`test_ov_gateway.py` 断言低于阈值的被丢弃、条数不超过上限。
- [ ] 1.4 测试夹具改造：`minna-core/tests/conftest.py:114-215` 的假上游改成假网关，并提供一个可挂载上游假处理器的入口；六个大脑测试文件自带的上游假处理器不动，只把接线换掉。网关地址在每次调用时读取环境变量（不在导入时固化），测试用 `monkeypatch.setenv` 指向假网关。`test_ov_gateway.py` 补齐根密钥注入、身份头、未带令牌 401、路径越界 400、URI 越界 400、预设前缀放行；再加「运行代码零直连」静态扫描用例（扫 `git ls-files` 里 `minna-core/minna/`、`minna-core/scripts/`、`cv-engine/scripts/`，白名单只有 `ov_gateway/config.py`）。
- [ ] 1.5 大脑与 worker、后台改走网关，同批删旧入口：`brain/app.py` 删 `:251-260` 与 `:270-434`，`knowledge.py:475-496` 改网关客户端，`worker/ov_ingest.py` 自建腿改 HTTP，`knowledge/router.py` 删 `:62-68` 并改 `:769-886`。FC-16 的放行口径按「预设书前缀 `viking://resources/parenting-books/` 加已发布白名单」实现，取不到白名单时沿用上一次成功的缓存；配一条「撤回发布后不再命中」的用例。
- [ ] 1.6 本地与自检栈适配：`minna_run.py` 加可选服务 `core`；wave15、wave16 两个脚本同时拉起业务 API。`e2e_livekit_voice_verify.py:476-502` 不改，网关不可达时它应判 SKIP，改完复跑确认。
- [ ] 1.7 重灌与切换工具：`ov_reimport_books.py`、`deploy/openviking/ov.conf.example`、`render_ov_conf.py`。
- [ ] 1.8 本地全流程演练：本机起 OpenViking 与全栈，跑下面三条验收命令，然后停掉本任务拉起的进程。1933 上已经有别的会话起的实例时，先确认归属：不是自己拉的就不擅自动它，也不靠它做需要重启或换配置的演练。
- [ ] 1.9 运维口径：`health_watchdog.sh:227-240` 改走网关并兼容两种鉴权模式；`minna-cloud-ops/SKILL.md:24-32`、`minna-api.service:11-14` 同步。
- [ ] 1.10 生产切换（运维岗，按切换清单逐步打勾）：先确认 1.1 探针结论；带服务身份把 18 本重灌进 `dr-minna` 并 `--verify-only` 看到 18 本；发布代码（此时仍是无鉴权模式，网关不带根密钥也能工作）；探活全绿；再用 `render_ov_conf.py` 切到可信模式并写入根密钥；复跑探活与负向检查。旧 `default` 账户在验收窗口内不删。
- [ ] 1.11 文档回填：`docs/02`、`docs/08`、`docs/13`、`docs/21`、`docs/07`。

**验收命令**

代码级（单命令，本机）：

```bash
cd minna-core && ./scripts/run_domain_tests.sh all
```

通过输出：Step 1 与 Step 2 的 pytest 汇总行都是 `passed`，没有 `failed` 或 `error`；逐行可见 `test_ov_gateway.py` 全部通过，其中包括零直连扫描用例（等同于下线证明）。

真实栈（单命令，服务器或本地全栈）：

```bash
./deploy/health_watchdog.sh
```

通过输出：列表里 `openviking-selfhost` 与新增的 `ov-gateway` 两行状态都是 `[PASS]`，末行 `summary: total=N pass=N warn=0 fail=0 -> HEALTHY`。

切换后的负向检查与重灌校验：

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:1933/api/v1/search/search \
  -H 'Content-Type: application/json' -d '{"query":"探活","limit":1}'
cd minna-core && ../cv-engine/.venv/bin/python scripts/ov_reimport_books.py --verify-only
```

通过输出：第一条返回 `401`（匿名直连不再可用）；第二条末行 `PASS books 18/18 visible under account dr-minna`。

等价性：用 `scripts/eval_22_questions.py` 以 `EVAL_BRAIN_BASE` 指向切换前后各跑一次，逐问比对命中的 URI 与引用条数，差异必须为零。

**回退**：代码整包回到 `previous-release.ref`（`deploy/deploy_tencent_full.sh:454` 已有），同时 `ov.conf` 改回原鉴权模式并重启 `openviking`。两步必须一起做，见风险表第 2 行。

### Phase 2：SessionManager 与异步提交闭环

目标：一场会话结束后，转写以 PostgreSQL 为准同步进 OpenViking、提交提取、对账；下一场开场带入六项核心信息。长期记忆总开关默认关。

- [ ] 2.1 本地探针（隔离账户 `dr-minna-eval`）：跑一遍建会话、写消息、提交、轮询到终态、读 `memory_diff.json`、归档重试、删会话。要定三件事：`memory_diff.json` 从哪里读（上游在提交结果里给出 `memory_diff_uri`，但服务端路由没有同名的读取口，要实测经 HTTP 的文件接口能否读到，读不到再定走本机路径还是 `ov read`）；六项核对后的补写与单条删除走哪个接口；四个记忆类型名在上游的实际取值。探针不过就回 Spec，本期只做核对与告警，不自行改需求。
- [ ] 2.2 迁移与模型：`0004_memory_commit.py`、`minna-core/minna/db/models.py` 两张新表、`minna-core/tests/conftest.py:23-42`、`minna-core/minna/domains/safety_admin/persistence.py:526-563`、`minna-core/minna/worker/data_purge.py:40-47` 与 `minna-core/tests/domains/test_phase5_session_baseline.py:190`。
- [ ] 2.3 `session_manager.py` 与 `ov_gateway/memory.py`：显式建会话时带 `memory_types` 四类白名单并关自动提交；同步按每批 100 条；提交后保存上游任务号；读 `memory_diff.json` 只返回计数、被跳过的操作条数与槽位键，记忆全文不落日志。
- [ ] 2.4 `domains/memory_commit/service.py` 与四道触发：显式结束的两个入口尽力入队；空闲判定、置结束补一次、卡住任务巡检都放在 worker 拍里，不改 `expire_idle_conversations`（它是纯 SQL，`minna-core/minna/domains/session_center/service.py:84-90`）。任务带 `not_before` 延迟与已同步水位，只同步新增轮次。
- [ ] 2.5 `worker/memory_commit.py` 与 `minna-worker.service:19`：认领、同步、提交、轮询、对账、失败告警；单拍限时。提取失败先走上游归档重试一次。
- [ ] 2.6 读记忆：`minna-core/minna/brain/longterm_memory.py`、`minna-core/minna/brain/prompts.py:253-291`、`minna-core/minna/brain/app.py:752-762` 与 `:813-826`。六项事实在会话恢复时取一次；情景记忆每轮与书库检索并行，受同一时间预算约束。四种不读取的情形都照常对话。
- [ ] 2.7 隔离：`api/app.py:190-192` 归属校验；`test_memory_isolation.py` 四条（跨家长、跨业务线、自报身份、冒用会话键）。
- [ ] 2.8 撤回同意与到期清除：`auth_consent/service.py:521` 起联动删除；OpenViking 不可达时登记一条待重试的清除任务，不静默。到期清除机制做好但默认不启用，等 FC-15。
- [ ] 2.9 `e2e_memory_commit_roundtrip.py` 与验收。
- [ ] 2.10 文档回填。生产不开总开关，前置条件见 Proof 一节。

**验收命令**

```bash
cd minna-core && ../cv-engine/.venv/bin/python -m alembic upgrade head
cd minna-core && ../cv-engine/.venv/bin/python scripts/e2e_memory_commit_roundtrip.py
cd minna-core && ./scripts/run_domain_tests.sh all
```

通过输出：第一条出现 `Running upgrade 0003_session_center -> 0004_memory_commit`；第二条末行 `PASS memory-commit roundtrip: turns=N synced=N slots_checked=6 recall=3 isolation=4/4`，退出码 0，脚本结束时打印已回收自己拉起的进程；第三条全部 `passed`。

**回退**：`MINNA_LONGTERM_MEMORY_ENABLED=false` 即停读停写，对话不受影响；迁移可 `alembic downgrade 0003_session_center`（任务表里只有状态与编号，没有家长正文）。

### Phase 3：YAML 软准则、合并判定、上下文、噪音拦截

目标：每轮一次合并判定推进阶段并取代答后的后台抽取，模型调用次数不变；大脑自留 5000 字全量；噪音轮在判定之前短路。

- [ ] 3.0 量改造前语音基线：现有 `e2e_livekit_voice_verify.py` 连跑三次，记下首响与打断的中位数，作为 `MINNA_ROUTER_TIMEOUT_S` 的依据（FC-12）。
- [ ] 3.1 依赖与准则文件：`requirements.txt` 加 PyYAML；`dialogue_guidelines.yaml`；`python -m minna.brain.guideline_router --check` 能加载并校验阶段编号、提问预算、重问上限。
- [ ] 3.2 `guideline_router.py`：判定结构按 Spec D-3；合法取值由配置校验；`next_stage` 每轮最多前进一步、只能退回共情；超时、报错、结构非法都回退规则状态机并记原因码 `router_fallback`；判定模型与现在后台抽取同档（`minna-core/minna/brain/memory.py:78`）。
- [ ] 3.3 主流程接入 `brain/app.py:744-826`：硬守卫与输入分类仍在判定之前，零模型分支不调判定；规则判定与合并判定并行启动；规则版已到建议阶段时检索照常先发，判定说不检索就丢弃；只有判定比规则更早进入建议阶段的那一轮才多等一次检索；仍只允许建议阶段检索。
- [ ] 3.4 删后台抽取：`memory.py:327-433`、`brain/app.py:957` 与 `:988`；判定给出的槽位写进工作记忆；改写 `test_brain_memory.py` 相关用例与 `minna-core/tests/conftest.py:78-86` 夹具。
- [ ] 3.5 `context_assembler.py` 与内部转写接口：`brain/app.py:721` 换源；重启后经新接口回灌，取不到则降级用客户端窗口并记原因码。
- [ ] 3.6 噪音前置拦截：结构上保证噪音轮不触发合并判定、检索、阶段推进与提问预算；依回放集补「同音错字」类噪音特征到 `guards.py:202-237`，只取规则不落原文；ASR、TTS、voice-agent 零改动。
- [ ] 3.7 时延与调用次数：`e2e_livekit_voice_verify.py` 门禁照常通过；测试断言每轮模型调用不超过 2 次。
- [ ] 3.8 文档回填。

「ASR 噪音前置拦截」的口径需要提出人确认：Spec 里没有对应设计，只写了「噪音用例进回放集、不动 ASR」。本 Plan 的定义是大脑对话推进层里、合并判定之前的一道确定性噪音闸，详见待确认第 11 项。

**验收命令**

```bash
cd minna-core && ./scripts/run_domain_tests.sh all
cd minna-core && ../cv-engine/.venv/bin/python -m minna.brain.guideline_router --check
cd cv-engine/scripts && ../.venv/bin/python e2e_livekit_voice_verify.py --target loopback
```

通过输出：第一条全部 `passed`，含熔断关闭时 `test_brain_state_machine.py` 原样通过、超时与非法回退、噪音轮零判定零检索、每轮调用不超过 2 次；第二条打印 `guidelines ok`；第三条现有门禁全 PASS（首响不超过 2000 毫秒，打断不超过 500 毫秒）。

四类对话失败是否减少由 Phase 4 的回放给出，不在这一步判定。

**回退**：`MINNA_ROUTER_ENABLED=false` 回到规则状态机；上下文取不到转写时自动降级，无需回滚代码。

### Phase 4：离线三层评测

目标：用例与阈值都在配置文件里，一条命令跑出三层的前后对比与门禁结论。

- [ ] 4.1 目录与三份配置，配 `test_evals_datasets.py` 校验结构。
- [ ] 4.2 `replay.py`：按用例实跑大脑，支持「第一场、提交、第二场」与错字、同音字变体。
- [ ] 4.3 `retrieval_probe.py` 与检索层指标：同一个探针，用 `PYTHONPATH` 分别指向基线树与被测树。
- [ ] 4.4 `judge.py` 与 `metrics.py`：记忆层对照转写与 `memory_diff.json`；回复层判忠实度；红线复用 `minna.brain.prompts` 的规则闸，一项不过整次判失败。
- [ ] 4.5 `gate.py` 与 `run_eval.py`：三态门禁、前后对比、产物落 `docs/reports/eval/eval_p7_<时间戳>/`。
- [ ] 4.6 取改造前基线：`git worktree` 检出 `75756b9`，在独立端口起大脑做同集回放；改造后同集再跑一次；两份产物交提出人定阈值（ACC-P7-06）。记忆层改造前记「不适用」，另附现有 2 小时小结的六项覆盖作参照。并行执行已在 `~/project/minna/worktrees/ov-baseline-75756b9` 建了一个检出 `75756b9` 的 worktree，再建之前先确认它的归属与用途，不重复建、不擅自删。
- [ ] 4.7 文档：`evals/README.md`、`docs/08` 的评测入口、`docs/07` 登记。

隔离：只在本机或预发栈跑，用账户 `dr-minna-eval` 与专用测试家长，不跑真实家长转写。回放脚本负责回收自己拉起的进程与测试数据。

**验收命令**

```bash
cd minna-core && ../cv-engine/.venv/bin/python -m evals.run_eval --config evals/datasets/thresholds.yaml
```

通过输出：三层各打印一行指标（检索层 `Recall@3=…`，记忆层 `hallucination=… six_slot_coverage=…`，回复层 `faithfulness=… redline_hits=0`），末行是 `gate: PASS`、`gate: FAIL` 或 `gate: UNDETERMINED` 三者之一；阈值文件留空时必须是 `UNDETERMINED`。本 Phase 的验收标准是「三态机制成立、三层各两份同集数据已产出」；`gate: PASS` 要等阈值落定，属于 ACC-P7-06。

可配置性检查：往 `replay_cases.yaml` 加一条用例后重跑，输出里的用例数加一，且 `git status --short` 只显示 yaml 文件。

**回退**：纯新增目录，不改运行路径；回退就是删目录。

## Risks and mitigations

| 风险 | 影响 | 缓解 | 验证 |
|---|---|---|---|
| 切到可信模式后，任何漏改的匿名调用都会 401 | 大脑检索、后台入库与删书、探活同时失效 | 同一个发布单元替换全部调用点；代码先兼容两种模式；发布后做零直连扫描 | Phase 1 验收命令一、二；`test_ov_gateway.py` 的扫描用例 |
| 发布脚本探活失败会自动回滚代码，但不回 `ov.conf`（`deploy_tencent_full.sh:432-441`） | 代码回到旧版而 OpenViking 停在可信模式，旧代码匿名直连全部 401，书库检索直接断 | 探活脚本先于切换改好并保证两种模式下都能过；`ov.conf` 单独一步切；切换清单写明回退两步；旧 `default` 账户验收窗口内保留 | 1.10 的每一步之后都复跑探活；本地先完整演练一次回退 |
| 生产 0.5.5 在开发模式下不认身份头（FC-5） | 重灌会落回 `default` 账户，切换后业务线账户是空的 | 步骤 1.1 先探针。本机 0.5.6 已确认认，但版本不同，代替不了生产 0.5.5；而生产只读口径下拿不到行为级证据，拿不到就按「不满足」处理，先在本机装同版本实例验过再走。结论不满足就不进入重灌与切换，回 Spec 评估升级或停机窗口 | 探针输出的 `identity_header_honored` 一项；生产上没有这一项时看源码核对的记录 |
| 探针脚本在生产上做了写操作 | 违反 `AGENTS.md:56` 的线上只读规定；在业务线账户里留下探针会话 | 探针默认只读，建会话的检查只在明确的非生产地址上才跑；生产只跑读接口 | 把生产地址传给探针跑一次，确认后两问被跳过、输出里没有建会话的记录 |
| `find` 阈值的默认值 0.45 没有校准 | 阈值形同虚设，不相关的内容也照样放进来；反过来定得太高会把真命中砍掉 | 用真实问题与不相关问题各取一批分数样本后再定初值，并在生产 0.5.5 上复测；定下来之前，依赖它的情景记忆只在本机与评测栈里开（生产的长期记忆总开关默认关） | 步骤 1.1 的探针输出；`test_ov_gateway.py` 的阈值用例 |
| 白名单口径字面执行会把 18 本预设书全部过滤 | 切换后书库一条都命中不了 | 放行范围取预设书前缀加已发布白名单（与 `knowledge/router.py:814-815` 现口径一致）；待提出人确认 | `test_brain_knowledge_deep.py` 新增用例：预设书命中、未发布上传被过滤 |
| 重灌后检索质量变化 | 同一问题命中不同的书或章节 | 切换前后用同一问题集比对命中 URI；旧账户保留作回退 | Phase 1 等价性检查 |
| 单进程本地栈不再有书库检索 | `minna_run.py start`、wave16、livekit 自检的引用断言失败或被判跳过 | 新增可选服务 `core`；两个自检脚本同时拉业务 API；延迟日志保留状态前缀让门禁判 SKIP | 1.6 改完复跑三个脚本 |
| 现有测试夹具大面积失效 | 十个测试文件（含 `conftest.py`）的接线要改，旧检索入口有 10 处测试调用 | 假网关保持 OpenViking 响应形状，各文件自带的上游假处理器与断言尽量不动 | `run_domain_tests.sh all` |
| 根密钥泄露面扩大 | 拿到根密钥即可读写全部家长记忆 | 只有业务 API 进程持有；日志只记指纹；渲染脚本不回显；仓库只放占位样例 | `verify_stage.sh:139-149` 的凭据扫描照常通过 |
| 新增内部路由被暴露到公网 | 匿名访问 OpenViking | 公网侧已被 `deploy/call-minna.caddy:51-53` 挡住，本 Plan 不改 Caddy | 切换后从公网打一条内部路由确认 404 |
| 转写异步落库导致漏提交或重复提交 | 第二场开场时记忆不全，或同一轮被提取两次 | 任务带短延迟与已同步水位；巡检发现转写多于水位就补一次增量；同一会话重复提交是幂等的 | `test_memory_commit.py` 的竞态用例 |
| 助手建议被记成「家长试过的方法」 | 下一场把周博士的建议当成家长做过的事 | 六项核对只认家长原话；评测记忆层统计幻觉率 | `e2e_memory_commit_roundtrip.py` 的核对结果；Phase 4 记忆层指标 |
| 上游不接受 `profile` 这个类型名 | 提交被 400 | 步骤 2.1 探针先确认；不符回 Spec | 探针输出 |
| 早先的归档失败会堵住该会话的后续提交 | 这位家长之后再也不更新记忆 | 失败先走上游归档重试，仍失败告警 | `test_memory_commit.py` 的归档失败用例 |
| 跨家长记忆串号 | 家长看到别人的家庭信息 | 网关只按对话编号解析归属人；文字入口补归属校验；四条隔离测试 | `test_memory_isolation.py` |
| 合并判定进关键路径拖慢语音首响 | 首响超过 2.0 秒 | 并行启动、超时回退、熔断开关；超时值等基线量出再定 | 3.0 的基线与 Phase 3 验收命令三 |
| 5000 字上下文推高提示长度与时延 | 回答变慢或超限 | 上限做成配置；先量后调；超出从最早一轮丢 | Phase 3 回放对比；语音门禁 |
| 记忆里出现孩子真名 | 违反同意书里「不说孩子真名」 | 六项核对时剔除 | `test_memory_commit.py` 对应用例 |
| 评测把真实家长内容带进产物 | 报告泄露隐私 | 只用合成用例；`memory_diff.json` 只取计数 | 产物入库前 grep 检查 |
| 两个安全类测试目录不在默认门禁里 | 隔离测试写了却没人跑 | 隔离测试放 `tests/domains/`；`all` 不含 `tests/security/` 与 `tests/scripts/` 是现状，不在本 Plan 改 | `run_domain_tests.sh all` 的收集列表 |
| 改造前基线与四个 Phase 的顺序耦合 | 取到的「改造前」已经混入改造 | 基线固定用 worktree 检出 `75756b9` | 基线产物里记录被测树的提交号 |

## 自我拷问

### 这次改造可能破坏哪些现有功能

1. **书库检索与引用卡，文字和语音两条通道都受影响。** 现在三处直连 1933（`knowledge.py:475-496`、`ov_ingest.py:114-119`、`knowledge/router.py:786-800`），全部要换路径，任何一处没跟上就是 401。
2. **后台入库与删书。** worker 改走网关后多了一个依赖：业务 API 必须在线，API 不在线时入库任务会失败重试。
3. **线上探活与部署脚本的自动回滚。** `health_watchdog.sh:233` 现在发的是匿名检索请求，切到可信模式必失败，而失败会触发 `deploy_tencent_full.sh:441` 的自动回滚。
4. **本地开发与自检栈。** `minna_run.py` 的 `start` 不拉业务 API（`minna_run.py:76-80`），wave16 只拉大脑却要求有引用，这两个不改就会在改造后变红。
5. **单元测试夹具。** 假上游有两种接法：两个测试文件用 `conftest.py` 的夹具；六个大脑测试文件各自带一个假 1933，并直接改大脑模块的 `OV_SELFHOST_BASE`（共 10 处接线）。旧 `retrieve_context` 另有 10 处测试调用。
6. **`/health` 的 `knowledge_loaded` 字段**（`brain/app.py:438`）语义变了，改看网关配置。仓库内除文档外没有代码消费者。
7. **答后的后台抽取被删。** 工作记忆的要点来源从「另起一次小模型调用」变成「每轮那一次合并判定」；`MINNA_MEMORY_UPDATE` 这个开关的语义随之变化。
8. **文字问答对陌生会话键的行为。** 家长传了别人的会话键，从「能用」变成 403，这是预期内的收紧。
9. **撤回同意多了一步外部删除。** OpenViking 不可达时不能静默成功。
10. **worker 每拍变长。** 新增的提交任务只做受理与轮询，不在拍内等待提取，否则会拖慢清除与入库。
11. **语音首响与打断时延。** 合并判定与更长的上下文都进关键路径。
12. **未发布上传在自建实例上现在能被检索到，改完不能了。** 这是修缺陷，但对依赖它的后台同学是行为变化。

### 最险的一步

Phase 1 的 1.10「生产切换」。理由有三条：影响面是整条书库链路；回退必须两处一致，而现有部署脚本只会自动回滚代码、不回 `ov.conf`；生产 0.5.5 在开发模式下认不认身份头还没实测，这一点决定重灌能不能在切换之前完成；而且生产只允许只读探针（步骤 1.1），这一问在生产上拿不到行为级证据时，只能靠本机同版本实例代验，证据强度弱一档。

做法上不追求快：先在本地 0.5.6 上把「重灌、发代码、切配置、回退」完整演练一遍；生产上代码先上并兼容两种模式，探活全绿之后才单独切 `ov.conf`；旧账户在验收窗口内不删。如果探针显示开发模式不认身份头，就停下来回 Spec，不在这一步临场发挥。

第二险是 Phase 3 把合并判定放进每一轮的关键路径。对策是熔断开关、超时回退、先量基线，并且让零模型分支（硬守卫与输入分类）完全不经过判定。

### 放弃了哪些备选方案

下钻编排整体迁进网关进程、深检索改用上游 `find`、在会话过期函数里挂钩子触发提交、零迁移沿用上游默认账户、两段式发布、改 voice-agent 的自报优先、大脑复用 `CORE_BASE` 当网关地址、网关做成独立进程、用上游自动提交策略代替自建触发、由大脑答后直接把转写推给 OpenViking、在同一份代码上关开关来取改造前基线。逐条理由见「Alternatives rejected」。

## Proof

- 验收准备：三层都是 `scenario_defined`；没有任何一项达到 `function_accepted`。
- **Phase 1**：单测与夹具在本机即可执行（需要 `minna_test` 测试库）；真实栈验证 `execution_ready` 部分就绪。本机 1933 上现在有一个 0.5.6 实例（2026-12-10 12:30 复查，开发模式），但它是并行执行拉起的、会随其收尾回收，不能当作长期依赖；生产只读探针还没做。负责人：后端岗保证本机实例（执行前复查，没有就自己起、用完收掉），运维岗在生产跑只读探针。再检查时机：步骤 1.1 与 1.8。测试文件：`tests/domains/test_ov_gateway.py`（根密钥注入、身份头、401、路径与 URI 越界、阈值与条数、预设前缀放行、零直连扫描），以及适配后的 `test_selfhost_ov.py`、`test_brain_knowledge_deep.py`、`test_media_ov_pipeline.py`、`test_knowledge.py`。
- **Phase 2**：`execution_ready` 同样只差一个稳定的本机 OpenViking 实例（情况同 Phase 1：1933 上现有的属于并行执行，执行前复查）；迁移可在测试库先行。再检查时机：步骤 2.1。测试文件：`test_memory_commit.py`（四道触发、水位、幂等、取消、归档失败重试、六项核对、真名剔除）、`test_memory_isolation.py`（四条隔离）、`test_session_center.py`（归属校验）、`test_phase5_session_baseline.py`（清除表清单）、`tests/integration`（新表带 `school_id`，另由 `verify_stage.sh:152-161` 的红线 9 自动逐表核对）。
- **Phase 3**：单测就绪；语音时延门禁 `execution_ready` 未就绪，需要本机语音栈（引擎、推理、大脑、MiniMax 实连）。负责人：后端岗。再检查时机：步骤 3.0。测试文件：`test_brain_guideline_router.py`（结构校验、合法值、只进一步、只退共情、超时回退、调用次数）、`test_brain_context_assembler.py`（5000 字封顶、回灌、降级）、`test_brain_state_machine.py`（熔断关闭时原样通过）、`test_brain_guardrails.py`（噪音轮）。
- **Phase 4**：脚本与配置就绪程度取决于 Phase 2、3 的进度；基线 worktree 现在就能取（并行执行已建了一个检出 `75756b9` 的，在 `~/project/minna/worktrees/ov-baseline-75756b9`，用之前先确认归属）。测试文件：`test_evals_datasets.py`。
- **生产打开长期记忆开关的前置条件**（缺一不开）：FC-1、FC-2、FC-7 三项裁决落定并回写同意书与合规答复；家长记忆页（查看、关闭、删除）上线；FC-15 的保留天数落定。
- **会签**：Phase 1（鉴权与租户边界）与 Phase 2（迁移、跨家长隔离）需要技术负责人会签。并行执行用「提出人预授权」代替了会签，并在它自己的报告里把这列为残留风险；这不等于会签完成。
- 本任务没有界面，也没有原型，所以不适用前端设计绑定、线框与高保真验收，也不生成 Notma 任务卡验收条款。

## Scenario and visual implementation map

场景 ID 沿用 Spec 的 SCN-01 到 SCN-24 与 J0-1 到 J0-6。设计依据都是 Spec 草案（提出人确认的是 `0b384d69` 版），没有原型，没有视觉确认范围。

| 场景／状态 ID | 实现工作 | 设计依据与确认范围 | 验证方式 |
|---|---|---|---|
| SCN-01 文字入口会话键归属 | `api/app.py:190-192` | Spec SCN-01，无产品决定 | `test_memory_isolation.py` 冒用会话键一条 |
| SCN-04 ASR 文本入口 | 不改 | 仅验证 | Phase 4 回放集里的错字变体 |
| SCN-05 在线上下文 | `context_assembler.py`、`brain/app.py:721`、内部转写接口 | Spec D-4；5000 字是否够用待提出人确认 | `test_brain_context_assembler.py` |
| SCN-06 会话内工作记忆 | 删后台抽取，槽位来自合并判定 | Spec D-3、N-4 | 调用次数断言；`test_brain_memory.py` 改写后的用例 |
| SCN-07 转写留存 | 沿用；新增的任务表走同一清除节奏 | Spec SCN-07 | `test_phase5_session_baseline.py` |
| SCN-08 会话结束与提交时机 | `memory_commit/service.py` 四道触发 | Spec D-6、N-2；「空闲 5 分钟」待确认 | `test_memory_commit.py` |
| SCN-09 阶段推进 | `guideline_router.py`；`state_machine.py` 不删 | Spec D-2、D-3；追问上限 2 次待确认 | `test_brain_guideline_router.py` |
| SCN-10 四类信息识别 | 合并判定给出「值加原话证据」 | Spec D-3 | 回放集；Phase 4 记忆层与回复层 |
| SCN-11 提问方式 | 判定里的 `ask` 是单对象或空 | Spec D-2、D-3 | 结构校验用例 |
| SCN-12 打断、跑偏、一句话多件事 | 判定输出打断类型；硬守卫仍在前 | Spec D-3 | `test_brain_guardrails.py` |
| SCN-13 人设硬守卫 | 不改，任何新模块不得绕过 | 沿用 | `test_brain_leak_redline.py` |
| SCN-14 OpenViking 接入 | `ov_gateway/*`、`brain/ov_client.py`、`ov_ingest.py`、`knowledge/router.py` | Spec D-5、D-8、SCN-24 | `test_ov_gateway.py`；Phase 1 验收命令二 |
| SCN-15 会话开始读记忆 | `brain/longterm_memory.py`、`ov_gateway/memory.py` | Spec D-7；相似度阈值初值待实测 | `e2e_memory_commit_roundtrip.py` |
| SCN-16 会话结束写记忆 | `session_manager.py`、`worker/memory_commit.py` | Spec D-6、N-3 | `test_memory_commit.py`；回放脚本 |
| SCN-17 书库检索 | 流程不变；补白名单；判定可给检索意图 | Spec D-8、FC-16 | `test_brain_knowledge_deep.py` |
| SCN-18 书库归位 | `ov_reimport_books.py` | Spec D-8、FC-6 | `--verify-only` 输出 18 本 |
| SCN-20 撤回同意与到期清除 | `auth_consent/service.py:521` 起、清除任务 | Spec N-6；期限口径待 FC-15 | `test_memory_commit.py` 撤回用例（ACC-P7-10） |
| SCN-21 配置化测试集 | `evals/datasets/*.yaml`、`replay.py` | Spec SCN-21 | 可配置性检查 |
| SCN-22 三层指标与裁判 | `judge.py`、`metrics.py` | Spec SCN-22 | Phase 4 验收命令 |
| SCN-23 门禁与前后对比 | `gate.py`、`run_eval.py` | Spec D-10、N-5 | 末行三态之一 |
| SCN-24 切多租户后的运维口径 | `health_watchdog.sh:227-240`、`minna-cloud-ops/SKILL.md:24-32` | Spec SCN-24 | Phase 1 验收命令二 |
| J0-1 第一场说出四项信息 | Phase 3 的识别与 Phase 1 的检索 | Spec J0 | 回放用例第一条 |
| J0-2 会话结束后被受理 | Phase 2 的四道触发与状态表 | Spec D-6 | 回放脚本输出 `slots_checked=6` |
| J0-3 两阶段完成与核对 | Phase 2 的轮询、对账 | Spec D-6 | 同上 |
| J0-4 第二场不重问 | Phase 2 的读记忆加 Phase 3 的软准则 | Spec D-7 | 回放脚本的规则断言；ACC-P7-01 |
| J0-5 打开记忆页 | 不在本 Plan | 见 out of scope | — |
| J0-6 关闭后第三场不带记忆 | 设置表与读取判定在本 Plan；关闭入口不在 | 见 out of scope | `test_memory_commit.py` 关闭后不读 |

## Explicitly out of scope

以下是 Spec 要求、但不在提出人点名的四个 Phase 里的事项，需要另排：

- **家长记忆页**（Spec D-9、SCN-19、J0-5、ACC-P7-08）：新路由 `/parent/memory` 与四条家长面接口（查看、开关、全部删除、单条删除）、三语文案、入口位置与 opt-in 询问位置（FC-1）。本 Plan 只落设置表与读取时的生效判定。
- **数字人通话身份贯通**（SCN-03、FC-4）：通话准备页直通入口补身份来源，选 A 还是 B 未裁决；属前端与引擎范围。
- **语音代理自报身份优先的修复**（SCN-02、FC-3、D-12 一行）：`cv-engine/voice-agent/agent.py:529-533`。该程序承载识别与合成编排，提出人要求不碰；本 Plan 由网关「只按对话编号解析归属人」兜底，记忆不会因此串号。是否单独排一个修复，见待确认第 8 项。
- **真机演示与两个通话入口的实拍**（R-11、ACC-P7-07）。
- **口径回写**：`specs/18_Wave14_OpenViking深度下钻检索_多轮改写_引用依据卡与端到端自测.md:40`、`docs/refactor-spec.md:290`、`docs/diagrams/arch-20261209/图文架构-正文.md:178`、`:195`、`:275`（FC-8）；同意书升版（FC-2）；合规书面答复（FC-7）。这些等裁决，不由本 Plan 改。
- **新增书目与授权记录、对外服务的版权**（FC-6 后半）。
- **按「家长加孩子」分别记**（FC-18）：本期按家长存，不预留数据结构以外的内容。
- **外呼业务线**（R-5）：只留 `MINNA_OV_ACCOUNT` 这一个配置位，不建账户、不写代码。
- **两条政策入库**（「周博士人设红线」「OpenViking 租户隔离规范」）与 `.agents/` 被忽略的问题（FC-13）。
- **Spec 之外发现的一处文档漂移**：`docs/02_开发与接口规范.md:145` 写的内部令牌变量名是 `API_INTERNAL_TOKEN`，代码实际读的是 `MINNA_CORE_INTERNAL_TOKEN`。Phase 1 回填 `docs/02` 环境变量表时顺手更正，不另开任务。

## Alternatives rejected

- **下钻编排整体迁进网关进程**：检索的时间预算（语音 0.8 秒、文字 1.2 秒）靠大脑事件循环内的截止时间控制，搬到另一个进程会多一跳网络，也会让七个测试文件的夹具重写。Spec D-12 第三行写的是「迁入网关客户端，大脑保留调用封装」。这是对那一行的解读，列入待确认第 7 项。
- **深检索改用上游 `find`**：`find` 与 `search` 是不同的服务方法，现有命中排序、周博士书钉前 2、引用卡都建立在 `search` 的返回上。`find` 只用在阈值与条数受控的取数上。
- **在会话过期函数里挂钩子触发提交**：`expire_idle_conversations` 是一条纯 SQL（`session_center/service.py:84-90`），没有逐行回调；而且它只在家长下次打开会话时才顺带触发，Spec D-6 已经否了这条路。
- **用上游的自动提交策略代替自建触发**：自动提交由写消息触发，而转写以 PostgreSQL 为准、分批同步、可能补增量；还需要自己的状态表做对账和「家长关闭即取消」。所以建会话时显式关掉自动提交。
- **零迁移，沿用上游 `default` 账户**：做不到业务线隔离，违反 D-5。
- **搬目录代替重灌**：依赖上游是否提供账户级导入，未核实；源 PDF 已在本机找到，重灌可重复、能走通新链路。
- **两段式发布（先发网关，过几天再切调用方）**：并存期间「只有网关持根密钥」不成立，下线清单闭不了环。
- **改 voice-agent 的自报优先**：触碰识别与合成编排所在的程序；网关兜底已能保证记忆不串号。留待单独裁决。
- **大脑复用 `CORE_BASE` 当网关地址**：现有测试把 `CORE_BASE` 指到死端口来关闭本地兜底，复用会让检索在测试里全部失败。
- **网关做成独立进程**：Spec N-1 定在业务 API 进程内，不新增进程与对外端口。
- **网关放进 `minna/domains/` 当第九个域**：它是外部服务的防腐蚀层，没有业务表，与 `brain/`、`worker/` 同级更清楚。这一条是风格判断，提出人可以改。
- **准则写成 JSON 或 Python 模块**：Spec D-2 明确要 YAML；代价是多声明一个直接依赖（环境里已有）。
- **合并判定串行排在规则判定之后**：每轮多等一次，Spec D-3 要求并行。
- **在线上下文继续用客户端带来的 `messages`**：Spec D-4 要求大脑自留全量，客户端窗口只作降级来源。
- **改造旧脚本 `eval_score.py` 或 `e2e_wave16` 里的写死用例**：Spec SCN-22、SCN-23 要求旧脚本保留不动，用例迁到配置文件。
- **评测目录叫 `data/`**：`.gitignore:19` 忽略所有名为 `data/` 的目录，文件永远提交不上去。
- **在同一份代码上关开关来取改造前基线**：Phase 1 换了检索通道、Phase 3 删了后台抽取，关开关回不到改造前；基线必须用 worktree 检出 `75756b9`。
- **由大脑答后直接把转写推给 OpenViking**：大脑侧的落库是答后即忘，网络抖动就丢轮次；以 PostgreSQL 转写为唯一来源，靠水位补偿。
- **用 OpenViking 自带的网关**：上游文档写明它不支持可信身份模式（`docs/zh/guides/22-gateway-operations.md:24`）。

## 待确认清单

需要提出人或技术负责人裁决。括号里是本 Plan 目前采用的默认做法，裁决不同就要改这份 Plan。

1. **N-1 到 N-6 六条新增决策是否接受**（按接受来写）。
2. **Spec 何时被明确接受**（未接受前本 Plan 保持 draft）。
3. **`cv-engine/scripts/` 里三个自检与启动脚本改由谁实施**（建议后端岗；四岗分工表没有点名这个目录）。
4. **Phase 2 是否纳入「撤回同意联动删除」**（纳入；不纳入则生产不得打开长期记忆开关）。
5. **FC-16 白名单的放行口径**（预设书前缀加已发布白名单；字面执行会把 18 本预设书全部过滤）。
6. **云端通道是否一并收口**（本期不动；那样 ACC-P7-13 只能按「不再有直连自建 OpenViking 的业务运行代码」验收）。
7. **D-12 第三行「迁入网关客户端，大脑保留调用封装」的解读**（下钻编排留在大脑）。
8. **语音代理自报优先是否单独排一个修复**（本 Plan 不动）。
9. **FC-5 生产 0.5.5 的探针由谁、何时在生产上跑**（运维岗，Phase 1 步骤 1.1，只读）。生产只读答不了「身份头是否生效」与「类型名是否被接受」两问：要么接受「本机装同版本实例代验，加读生产已安装源码旁证」，要么单独授权在生产上建几个一次性会话。本 Plan 默认前者。
10. **FC-6 书库归位用重灌**（重灌；PDF 与清单不入库；新增书目另议）。
11. **「ASR 噪音前置拦截」的定义**（大脑对话推进层里、合并判定之前的确定性噪音闸；ASR、TTS 不动）。
12. **FC-12 判定超时值**（先量基线再定；量出来若语音首响贴线，语音通道的判定超时单独设短）。
13. **FC-15 记忆保留天数与到期提示**（机制先做，默认不启用）。
14. **FC-10 记忆层改造前基线取「不适用加参照值」**（按此实现）。
15. **「对齐 evals/」的落点**（`minna-core/evals/`；仓库与上游都没有现成的 `evals/` 目录）。
16. **`AGENTS.md` 的未提交改动与 `CLAUDE.md` 软链怎么处置**（本任务不碰；建议先提交或还原，再锁定执行基线）。
17. **记忆归到哪一级会话键**（按会话中心里会话键对应行的家长；引擎房间号也能解析到家长，所以通话准备页直通入口在记忆这一侧不缺身份，仍需真机确认）。
18. **并行执行怎么处置**（另一个会话已把修订 1 当作已批准在实施，见 `docs/reports/OVERNIGHT_REPORT.md`）。追认，还是先停下来等本 Plan 审完再继续？追认的话，它依据的是修订 1，之后要按修订 4 对一遍，尤其是步骤 1.1 的只读口径：现有探针脚本会写生产，不能拿到生产上跑。

## 修订记录

- **修订 1**（2026-12-10 12:19，sha256 前 8 位 `077a6594`）：初稿。并行执行锁定的就是这一版。
- **修订 2**（2026-12-10 12:30）：把全文的行号锚点逐个对回基线后的更正，共 25 行。文件清单没有增删路径，四个 Phase 的划分、工作顺序、验收命令都没有变。
  - 上游接口行号：会话路由的单批上限、改配置关自动提交、`find` 服务方法三处行段改准；记忆策略一行补上字段定义、连带激活与类型校验的位置，以及内置类型文档。
  - 测试接线：夹具所在行段、入库测试与后台测试各自的接线行号、六个大脑测试文件的接线行号补齐；泄漏红线测试与后台知识测试两处行段改准。
  - 「七个测试文件共用夹具、约一百处引用」更正为「两种接法，接线共 10 处；旧检索入口另有 10 处测试调用」。
  - 探活脚本的通过输出，由两个 `PASS` 字样加 `OK` 结尾，更正为实际打印的 `[PASS]` 与 `HEALTHY` 结尾。
  - `MINNA_OV_GATEWAY_BASE` 补一句：显式设为空串表示关闭自建检索这条腿。
  - 步骤 1.4 写明夹具机制：假网关加「网关地址在调用时读环境变量」，测试用 `monkeypatch.setenv` 接线。
  - 若干简写路径（服务文件、夹具文件、清除文件、记忆文件、大脑客户端）改成全路径；口径回写的三处行号归到架构文档名下。
  - 待确认清单更正为 17 项，正文里的项号引用同步；自带网关不支持可信模式一处补上证据编号与上游文档位置。
- **修订 3**（2026-12-10 12:38）：撰写期间工作区变了，把变化写进 Plan；另有两处口径更正。文件清单、Phase 划分、工作顺序、验收命令仍然没有变。
  - 基线表、配置表、上游参考表、步骤 1.1、Proof：本机 1933 上现在有一个并行执行拉起的 0.5.6 实例；它在本机跑出的探针结果记作已有证据；生产 0.5.5 仍未实测。
  - 文件表的状态判定口径写明「按基线提交判，不看工作区」；探针脚本一行注明工作区已有同名未跟踪文件，接手时不要重复新建。
  - **口径更正一（收紧）**：步骤 1.1 原写「生产在服务器上跑同一脚本」。探针为了验身份头与类型名会建一次性会话，属于写操作，与 `AGENTS.md:56` 的线上只读规定冲突。改为：生产只跑读接口能答的部分，其余在本机同版本实例上验。
  - **口径更正二**：`find` 阈值的 0.45 标成未校准的占位值，并新增一行风险。
  - 步骤 1.8、4.6 与 Proof 补一句：1933 上现有的实例与已建的基线 worktree 都属于并行执行，用之前先确认归属。
  - 「为什么是 draft」加第 5 条；待确认清单加第 18 项（并行执行的处置），第 9 项补上只读口径带来的限制。
  - 按 plan-first 的修订比较：这些差异不涉及范围、文件所有权、产品行为、权限或安全边界的扩大；口径更正一是把写操作从生产上收回，属于收紧。两处口径更正请提出人审核时一并确认。
- **修订 4**（2026-12-10 13:21，本次）：Phase 2 的「差异文件」统一写成上游的名字 `memory_diff.json`，也就是提出人要求里的原词，并补上它在上游的位置。文件清单、Phase 划分、工作顺序、验收命令都没有变（Phase 2 文件表里只有 SessionManager 那一行的说明跟着改名，路径与动作没变）。
  - 上游接口参考加一行：提交时在哪里写这个文件、提交结果里的 `memory_diff_uri` 与 `skipped_operations`，以及归档里留有它而长期记忆一步没完成时的拒绝条件。
  - 步骤 2.1 把「从哪里读」说清楚：服务端路由没有同名的读取口，经 HTTP 能否读到要实测。
  - 这只是把同一个东西叫对名字、补上位置，不涉及范围、文件所有权、产品行为、权限或安全边界的变化。
