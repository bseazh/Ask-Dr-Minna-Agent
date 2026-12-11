# OVERNIGHT REPORT — OpenViking 集成四阶段夜间执行

- 开始时间：2026-12-10 夜（无人值守，提出人预授权）
- 基线：`main@75756b9` · 依据：`docs/plans/openviking-integration/plan.md`（sha256 `077a6594…`，提出人本夜视为已批准）＋ `intent/openviking-integration/spec.md@d2a8a0db`
- 执行配置：coder=claude · reviewer=codex（不可用降级 claude）· acceptor=claude · completion-mode=code-pass（本地提交 main，不 push）
- 编排工件（scope 评估/编排计划/执行配置）：`.git/goal-autopilot/runs/ov-int-20261210/`

## 最终状态

**四阶段全部完成，四个提交已在 main（未 push）：** T1 `be9fc5a` → T2 `89a6336` → T3 `b150f6d` → T4 `7011fc5`，合计 119 文件 +18856/-1298。全量测试从基线（75756b9）domains 355 passed 增至 **507 passed, 3 skipped + integration 1 passed**，EXIT=0，验收人每 Phase 干净环境串行复跑、数字与实现者一致。每个 Phase 走完「编码代理 → 验收人独立复跑 → 独立评审 → 修复代理（红→绿）→ 串行复跑 → 提交」闭环；codex 四次确认认证过期，评审全部按预设降级 claude 独立会话并逐次记录。无致命阻塞，无未解决崩溃。

**留给白天的三个裁决项**：
1. **评测阈值（FC-10 / ACC-P7-06）**：`evals/datasets/thresholds.yaml` 结构在、数值留空，两轮门禁 `UNDETERMINED`；提出人/Leader 填数后 rerun `python -m evals.run_eval --config evals/datasets/thresholds.yaml` 出 PASS/FAIL。
2. **判定预算（T3）**：qwen-flash 判定 ~0.9s > 默认 0.8s 预算 → 默认下判定每轮超时回退（行为正确但白等 ~0.9s）。生产保持 `MINNA_ROUTER_ENABLED` 关；开启前二选一——`MINNA_ROUTER_TIMEOUT_S≈1.5`，或换更快判定模型并用入库探针 `scripts/router_judge_latency_probe.py` 重测（n≥20）后定预算。
3. **ACC-P7-02「四类失败下降」**：夜间样本（2 用例 8 轮）下基线/被测总数 7≈7 且同树复跑即有 ±1 抖动，不能裁决；扩回放集后随阈值一起裁。

### T1 Phase 1 可信网关 ✅ 已提交 `be9fc5a`（39 文件，+3338/-830）

- 新增 `minna-core/minna/ov_gateway/`（唯一持 `OPENVIKING_ROOT_API_KEY`，挂 `/api/v1/internal/ov/*`，全部校验内部令牌）、`brain/ov_client.py`、`tests/domains/test_ov_gateway.py`（含零直连静态扫描，覆盖 untracked）、`scripts/ov_tenant_probe.py`、`scripts/ov_reimport_books.py`、`deploy/openviking/{ov.conf.example,render_ov_conf.py}`。
- 大脑/worker/后台知识路由三处直连退役改走网关；旧 `retrieve_context` 删除统一 `retrieve_context_deep`；FC-16 放行=预设书前缀+已发布白名单（失败沿用上次成功缓存，不缓存空集）；conftest 假上游改假网关；7 个测试文件适配；`minna_run.py` 加可选 `core` 服务；wave15/16 自检同拉业务 API；探活兼容 dev/trusted 双模式并新增 `ov-gateway` 行；docs 02/07/08/13/21 回填（顺正 `API_INTERNAL_TOKEN`→`MINNA_CORE_INTERNAL_TOKEN` 漂移）。
- 本机演练（OV 0.5.6）：trusted 实例匿名直连 **401** ✅；18 本书经网关重灌 **18/18** ✅（`--verify-only` 复验 PASS）；网关检索真实命中 3 条（score 0.763–0.768）；探活两行 PASS。演练抓出并修复两个真实契约 bug：OV 0.5.6 提交体需 `parent`+`create_parent:true`；重灌脚本内部令牌 env 回退。
- 探针结论（本机 0.5.6）：dev 模式认身份头；`profile/preferences/entities/events` 四类型名全接受；`find` 分数 0-1 刻度（实测 0.73–0.79），阈值 0.45 有宽余量。
- 独立评审（claude 代理，codex 降级）：**PASS-with-nits**，12 条发现全部修复——high：上传路由同步调用阻塞事件循环（改线程池）；medium：零直连扫描加根密钥/X-API-Key 标记并扫 untracked、URI `..`/编码变体穿越拒绝、`knowledge_loaded` 改显式配置判定；low×8（argv 密钥改 env 优先、`already_gone` 审计回填、`OV_ACCEPTANCE_STRICT`、探针 trusted 支持、阈值注释占位口径等）。
- 测试：domains **371 passed, 3 skipped**（基线 355 只增不减）+ integration **1 passed**，EXIT=0；实现者跑一遍、验收人独立复跑一遍、修复后再复跑一遍，数字一致。

### T2 Phase 2 SessionManager 与异步提交闭环 ✅ 已提交 `89a6336`（32 文件，+5377/-24）

- **T2-R 独立评审（claude 代理，codex 第二次确认不可用）**：总评 **PASS-with-nits**。主链路（四类触发、幂等入队、水位、两阶段提交、隔离、默认关零行为）与隐私红线 grep 全过；15 条发现（6 medium：归档重试新任务号被丢弃致重试成功也判失败、总开关关停摆 purge 队列违反 N-6、404 幂等未限定语义、幂等入队无部分唯一索引、水位落库时机、tick 预算死常量；9 low）。评审人独立复跑 `406 passed` 确认。
- **15 条发现全部经修复代理落实**：归档重试改为跟踪新任务号且恰好重试一次、总开关关不影响撤回 purge 队列、仅 `error.code=NOT_FOUND` 幂等删除、新增部分唯一索引 `uq_memory_commit_jobs_active_session` 兜并发、水位随任务成功落库、tick 预算可配。修复代理红绿灯自测通过。
- **验收复跑污染事件（已定位，非缺陷）**：验收人复跑时与评审代理的定向 pytest 并发打同一 minna_test 库 → 2 个 FK/缺行假失败；两用例单跑 `2 passed`。纪律修正：**pytest 一律串行，任何代理跑测试前先查无并发 pytest**。提交前串行复跑全绿。

- 新增 `ov_gateway/session_manager.py`（显式建会话带四类白名单+关自动提交、≤100/批同步、两阶段提交、轮询、归档重试恰好一次、404 幂等删除）、`ov_gateway/memory.py`（读侧 fail-closed `read_allowed` 门）、`ov_gateway/internal_client.py`、`domains/memory_commit/`（幂等入队、水位、闲置/已结束/巡检三触发、撤回 purge 队列、保留期、家长开关）、`worker/memory_commit.py`（第三节拍）、`brain/longterm_memory.py`、迁移 `20261210_0004_memory_commit.py`、`scripts/e2e_memory_commit_roundtrip.py`、`test_memory_commit.py`（24 例）、`test_memory_isolation.py`（12 例）。
- 2.1 探针结论（0.5.6 dev）：差异文件 `GET /api/v1/content/read?uri={archive_uri}/memory_diff.json&raw=true`；回填=`POST /api/v1/content/write`；单删=`DELETE /api/v1/fs`（目录 recursive）；四类型名 `profile/preferences/entities/events`；自动提交关=创建时 `auto_commit_policy: null`（409 用 PATCH 修）；空会话提交→task `skipped`；召回需 `mode=list`+`context_type:"memory"`。
- e2e：`PASS memory-commit roundtrip: turns=6 synced=6 slots_checked=6 recall=3 isolation=4/4`，EXIT=0，自拉进程已回收、测试数据已清空。
- 测试：实现时 domains **406 passed, 3 skipped**（基线 371 → 只增）+ integration **1 passed**；修复后提交前串行复跑 domains **422 passed, 3 skipped** + integration **1 passed**，EXIT=0；alembic `0003→0004` 往返 OK，两新表均带 school_id。
- e2e roundtrip 修复后复验：`PASS memory-commit roundtrip: turns=6 synced=6 slots_checked=6 recall=3 isolation=4/4`，EXIT=0。
- 偏离 6 条（已记录）：读侧家长开关落网关 fail-closed；删除路由撤回兜底 user_id 参数（403 归属不符）；上游会话 404=已删幂等；purge 凭证行保留；e2e 清收判据修正；**本机 1933 实例的 18 本预设书在 `default` 账户下而非 `dr-minna`（Phase 1 演练的重灌发生在独立演练实例上，其数据已随演练清理）——T4 取数前需在 1933 实例向 `dr-minna` 重灌**。

### T3 Phase 3 软准则/合并判定/上下文/噪音拦截 ✅ 已提交 `b150f6d`（20 文件，+3905/-444）

- **T3-R 独立评审（claude 代理，codex 第三次确认不可用）**：总评 **PASS-with-nits**。核心契约全部成立（判定/检索真并行、调用红线、噪音前置拦截、状态机回退、内部端点门禁、后台抽取退役全仓零残留）；评审人独立复跑全量 `476 passed, 3 skipped` + integration `1 passed` 与基线一致。12 条发现：**HIGH 1**——冷会话首轮家长当前句在上下文存两遍（seed 兜底含本轮 + append_turn 重复，实测探针复现 count=2，重复行活整个 TTL 2h）；**MEDIUM 4**——缺 `interrupt` 字段整包作废（应缺省视为 none）、回读端点 `ASC LIMIT 200` 取最旧 200 轮（应取最新）、冷会话回填串行 await 3s 超时可击穿 2s 首响预算、docs/08 缺「开判定须预算 ~1.5s 或换快模型」前置说明；**LOW 7**——build_judge_prompt 在 try 外、非法 key 日志回显模型输出键名（注入可落家长原话）、向后跳不清计数器、ACC-OV-22 措辞未区分回退轮 3 次上限、「逐字节一致」过度承诺（3 处文档+docstring）、孤儿 judge_task、retrieve clamped 日志 session_hash 空串。
- **待裁决项独立核实**：判定预算冲突成立但证据降档——实现者的 qwen-flash ~0.9s 数据无入库探针不可复验（孤证），且默认判定模型是 qwen-turbo 而非 qwen-flash。安全余量仅靠 `MINNA_ROUTER_ENABLED` 默认关；按 docs/08 现有指引直接开判定=每轮超时回退白等 0.8s。修复代理将补可复现延迟探针脚本。


- 新增 `brain/dialogue_guidelines.yaml`（五阶段软准则唯一来源）+ `guideline_router.py`（合并判定：合法取值校验越界整包作废、超时/报错永不 raise 回退规则机并记原因码 `router_fallback`、next_stage 每轮最多进一步只能退共情、`--check` 自检）+ `context_assembler.py`（大脑自有全量上下文，`MINNA_CONTEXT_MAX_CHARS` 默认 5000 超出丢最旧，TTL 2h）+ 50 个新测试用例（guideline_router 33 + context_assembler 17）。
- brain/app.py：硬守卫/输入分类先于判定，噪音轮短路（0 模型调用、不推进阶段不耗提问预算）；规则判定与合并判定 asyncio 并行；判定对检索有否决/提前晋升权；`MINNA_ROUTER_ENABLED=false` 整条判定路径不激活。guards.py 加同音错字归一（原因码 `filler_homophone`，不落原文）。memory.py 后台抽取入口删除，槽位改由判定 `merge_slots` 写 Layer-2。session_center 新增内部只读转写接口（内部令牌门禁，200 条封顶）供大脑重启回灌。
- **3.0 基线（本机栈实测）**：大脑首响中位数 769ms（n=15）；改后判定关 median=810ms、判定开（默认 0.8s 预算）非建议轮 median≈1668–1807ms。**待裁决**：qwen-flash 判定实测 ~0.9s（n=6 中位 ~890ms）全部超过 0.8s 默认预算 → 默认值下判定每轮超时回退（行为正确但白等 ~0.9s，根因是判定串行挡在非建议轮回答之前）；实现者未改默认值，生产保持 `MINNA_ROUTER_ENABLED` 关，开判定需把预算提到 ~1.5s 或换更快判定模型。
- 语音门禁：gate2 PASS（TTS 首包 310/319ms，打断 283ms）；gate1 FAIL×3 与 gate3 的 8 项 FAIL 全部为基线已有（本机无 LiveKit、yue/en 标记抖动、一次性会话走不到建议阶段），推理服务因 protobuf 生成物 7.35.1 vs 运行时 6.33.6 本机起不来（固有限制，非本次引入）。
- 测试：实现者全量跑曾 1 failed 系其旧 brain 进程占 18100（环境残留），停栈后该文件 15 passed。修复代理红绿自测 11 条新测试先红后绿；验收人（编排者）干净环境串行复跑：domains **487 passed, 3 skipped** + integration **1 passed**，EXIT=0（T2 基线 422+3+1 只增，新增恰为 11 条）；`guideline_router --check` → `guidelines ok version=1 stages=5 ask_targets=9 slots=6 criteria=7`；凭据扫描干净。codex 第三次确认不可用（token 过期）→ T3-R 评审降级 claude 独立会话。
- **F4 选型**：冷会话回填采用「两笔读共用 1.0s 截止预算」而非并行化——并行会让回填绕到守卫之前，破坏「噪音轮禁止播种上下文」的钉死行为；业务 API 挂起时首轮首响最多 +1s，落在 2s 语音预算内。
- **判定延迟探针已入库**（`scripts/router_judge_latency_probe.py`）；真实 DashScope 计时因夜间环境无凭据未执行，预算裁决留待开启判定前跑一次（n≥20）。

### T4 Phase 4 离线三层评测 ✅ 已提交 `7011fc5`（28 文件，+6236）

- 新增 `minna-core/evals/`（run_eval/replay/retrieval_probe/metrics/judge/gate + `datasets/{replay_cases,retrieval_golden,thresholds}.yaml` + README，约 2500 行）+ `tests/domains/test_evals_datasets.py`（20 条）；docs/07 登记 ACC-OV-23~26（映射 Spec ACC-P7-04/05/06/12）、docs/08 评测入口、docs/13 登记 evals 包。旧脚本 `eval_score.py`/`eval_22_questions.py` 未改。
- **验收命令实跑通过**：三层指标行（`Recall@3=…` / `hallucination=… six_slot_coverage=…` / `faithfulness=… redline_hits=0`）+ 末行 `gate: UNDETERMINED`（thresholds 按 FC-10 留空，`_filled` 语义空≠0）；可配置性检查通过（加用例 → cases +1 → yaml 还原字节一致）；run_eval 按目标树自动探测提交管线（基线树 75756b9 无 memory_commit 自动跳过并记 `no_commit_pipeline_in_target_tree`）。
- **三层前后同集数据（修复后终版产物，与入库代码 schema 一致）**：检索 Recall@3 基线 0.6364（14/22）→ 被测 **0.6818**（15/22）；回复层 faithfulness 0.925→0.9125、红线 0/8、new_issue 0.85→0.9；四类失败总数 7→6（单轮样本有 ±1 抖动，ACC-P7-02 留待扩集裁决）；记忆层基线不适用（无提交管线）、被测 six_slot=0.5、hallucination=0.2。产物：`docs/reports/eval/eval_p7_20261210-203743_{tested,baseline}/`（summary.md + 三层 JSON + compare.md + run_meta.json 含 tree_git_head）。早期中间产物（193953/194204）为修复前代码生成、schema 与入库代码不一致，未入库、留磁盘待删。
- 评测隔离（plan 330）：18 本预设书灌入 `dr-minna-eval`（灌后与跑后各复验 `PASS books 18/18`，书只灌未删）；专用服务用户 `svc-minna-eval`；合成家长手机号 8 位定长前缀防跨运行碰撞；撤回同意→purge 排空→本地行按外键序回收。
- **T4-R 独立评审（claude 代理）**：总评 **PASS-with-nits**。三层机制经实跑复验成立：门禁三态边界动态验证（半填/裁判不可用/红线优先级）、可配置性独立复现、两树切换真实生效（基线探针 `mode=direct` 走旧签名、红线模块确为 worktree 的 prompts.py、无模块缓存污染）、提交触发真走 Phase 2 闭环（job status=completed）、隐私零真实数据零凭据。**17 条发现（5M/12L）全部经修复代理落实**：按树探测提交管线（消 300s 空转）、purge 节拍独立 import、ACC-OV-23 证据改引真实 stdout、docs/13 补登记、`expect_new_issue` 死字段实现为真裁判指标（不进门禁，`gated: False`）、stdout 末行恒为 gate、`_reclaim_rows` 外键序与毒化事务修复等。
- 测试：修复后 domains **507 passed, 3 skipped** + integration **1 passed**，EXIT=0（T3 基线 487+3 只增，新增 9 条结构测试）；验收人独立复跑数字一致；产物与暂存区凭据扫描干净。
- 偏离：编号续用 ACC-OV 序列（行内映射 Spec 编号）。

## 执行偏差与理由

1. **Notma/Goalctl 派发基础设施不可用**：本机 notma-cli 默认 workspace 指向 `/Users/wow/Documents/CBD/ZH/team-workspace`（无权限，本机不存在），仓库内亦无 `.notma/`，goalctl 派发链路无法建立。改走 goal-autopilot 的 **direct execution**：编排 Agent 直接派发实现子代理，独立 Review 由独立会话代理执行（codex 不可用时 claude），验收命令照 plan.md 逐条跑。
2. **不做 1.10 生产切换**：plan 划给运维岗且需生产服务器操作，夜间不得执行生产变更；本 Goal 只做本地实现、演练与验证。生产探针结论：未测（运维岗 1.1）。
3. **T1 切换模式定为 `auth_mode: trusted`**（plan 引用的 trusted.py 即此插件）：api_key 模式下根密钥被数据接口 403 拒绝，1.10 切换清单须按 `--auth-mode trusted` 执行。
4. **AGENTS.md 未提交改动与 CLAUDE.md/intent/docs/plans 不属于本任务**，不提交不还原（plan 待确认第 16 项）。
5. `cv-engine/frontend/vite.config.ts` 删 `/openviking-api` 代理（plan 标注可选收尾·前端岗）未做。
6. **T3 判定预算与现实的冲突未改代码**（plan「冲突停在原点写明」条款）：qwen-flash 判定 ~0.9s > 默认 0.8s 预算，默认值下判定每轮超时回退（行为正确但白等）；默认值与测试保持 0.8s，生产保持 `MINNA_ROUTER_ENABLED` 关，见 T3 小节待裁决。
7. **T3 回填文档多补一份**：docs/02 env 总表加三行（三个新开关），不在 plan 三份回填清单内，但不加会与 docs/08 矛盾。

## 测试与评测数据

- 环境：`MINNA_DATABASE_URL=postgresql+psycopg://postgres@localhost:5432/minna_test`（本机无 `haizhao` 角色，须显式 `postgres@`）。
- 基线（`main@75756b9`）：domains **355 passed** + integration **1 passed**，EXIT=0。
- 本机 OpenViking 0.5.6 dev 实例：`http://127.0.0.1:1933`（编排者为 T1/T2 探针与 T4 取数拉起，PID 6782，日志 /tmp/ov-local-server.log；终验收已停止回收，见「资源收尾」）。
- Phase 4 改造前基线 worktree：`/Users/haizhao/project/minna/worktrees/ov-baseline-75756b9`（detached @75756b9）。
- reviewer=codex 可用性：codex-cli 0.144.5 在 PATH，但 **T1/T2/T3/T4 四次评审派发前均确认认证令牌过期**（`access token could not be refreshed`，需交互式 `codex login`）→ 按用户预设降级 claude 独立会话评审（每 Phase 独立新会话，与实现者隔离）。

## 改动文件清单

- **T1（`be9fc5a`）**：39 文件 +3338/-830。新增：`minna-core/minna/ov_gateway/`（6 文件）、`minna-core/minna/brain/ov_client.py`、`minna-core/tests/domains/test_ov_gateway.py`、`minna-core/scripts/ov_tenant_probe.py`、`minna-core/scripts/ov_reimport_books.py`、`deploy/openviking/ov.conf.example`、`deploy/openviking/render_ov_conf.py`。修改：`minna-core/minna/{api/app,brain/app,brain/knowledge,domains/knowledge/router,worker/ov_ingest}.py`、`minna-core/tests/{conftest.py,domains/ 下 8 个测试文件}`、`cv-engine/scripts/{minna_run,e2e_wave15_state_machine_verify,e2e_wave16_dialogue_quality_verify}.py`、`deploy/{health_watchdog.sh,minna-api.service}`、`.claude/skills/minna-cloud-ops/SKILL.md`、`minna-core/scripts/eval_22_questions.py`、`docs/{02,07,08,13,21}_*.md`。
- **T2（`89a6336`）**：32 文件 +5377/-24。新增：`minna-core/minna/ov_gateway/{session_manager,memory,internal_client}.py`、`minna-core/minna/domains/memory_commit/service.py`、`minna-core/minna/worker/memory_commit.py`、`minna-core/minna/brain/longterm_memory.py`、`minna-core/alembic/versions/20261210_0004_memory_commit.py`、`minna-core/scripts/e2e_memory_commit_roundtrip.py`、`minna-core/tests/domains/{test_memory_commit,test_memory_isolation}.py`（35+15 例）。修改：`minna-core/minna/{brain/app,api/app}.py`、`minna-core/tests/conftest.py`、`docs/07_验收对照表.md` 等。
- **T3（`b150f6d`）**：20 文件 +3905/-444。新增：`minna-core/minna/brain/{dialogue_guidelines.yaml,guideline_router,context_assembler}.py`、`minna-core/scripts/router_judge_latency_probe.py`、`minna-core/tests/domains/{test_brain_guideline_router,test_brain_context_assembler}.py`。修改：`minna-core/minna/brain/{app,guards,memory}.py`、`minna-core/minna/domains/session_center/{router,service}.py`、`minna-core/{requirements.txt,scripts/run_domain_tests.sh,tests/conftest.py}`、`minna-core/tests/domains/{test_brain_guardrails,test_brain_memory}.py`、`docs/{02,07,08,13}_*.md`。
- **T4（`7011fc5`）**：28 文件 +6236。新增：`minna-core/evals/`（11 文件：run_eval/replay/retrieval_probe/metrics/judge/gate/README/__init__ + datasets 三份 yaml）、`minna-core/tests/domains/test_evals_datasets.py`、`docs/reports/eval/eval_p7_20261210-203743_{tested,baseline}/`（各 6 文件）。修改：`docs/{07,08,13}_*.md`。

## 资源收尾（终验收时点）

- **本机 OpenViking 0.5.6 dev 实例（PID 6782，127.0.0.1:1933）**：编排者为 Phase 1/2 探针与 Phase 4 取数拉起，任务结束已停止并复查 1933 端口释放。其 cwd 相对数据目录 `minna-core/.openviking/`（约 78M，含灌书 media，untracked）**保留在磁盘**——收尾删除请求被权限系统拒绝，未强删；内容全部可由 `scripts/ov_reimport_books.py` 重灌重建，不需要时可手动 `rm -rf minna-core/.openviking/`。重启方法：`uv tool run openviking-server …`（见 /tmp/ov-local-server.log 历史命令）＋ `cd minna-core && ../cv-engine/.venv/bin/python scripts/ov_reimport_books.py` 灌书。
- **基线 worktree `/Users/haizhao/project/minna/worktrees/ov-baseline-75756b9`（detached @75756b9）**：保留——ACC-P7-06 阈值拍定后 rerun 基线对照仍需要它；纯只读参照（无独立提交、无 WIP），裁决完成后可 `git worktree remove` 回收。
- **进程/端口终态复查**：无 pytest/uvicorn/run_eval 残留进程；18100/15051/18080/15173/18110/8082/1933 全部无监听。run_eval 各轮自拉的 api/brain 由脚本 finally 回收（stdout `reclaim … port re-checked free`）。
- **临时产物**：`/tmp` 下探针输出、config_check 目录、测试日志（accept-t3/t4r 等）留给系统清理；早期中间评测产物 `docs/reports/eval/eval_p7_20261210-193953_{tested,}/194204_baseline`（修复前代码生成，schema 与入库代码不一致，**未入库**）保留在磁盘——删除请求被权限系统拒绝，确认无用后可手动删除；仓库工作树仅剩本报告与提交排除项（AGENTS.md 未提交改动、CLAUDE.md、intent/、docs/plans/）。

## 残留风险

- plan.md 在仓库内状态仍为 draft（提出人夜间预授权视为已批准）；Phase 1/2 高风险的「技术负责人会签」（plan.md:26）以提出人预授权替代。
- 生产 0.5.5 探针与 1.10 生产切换未执行（运维岗按切换清单；切换须用 `--auth-mode trusted`）；生产打开长期记忆开关的前提条件（FC-1/2/7、家长记忆页、FC-15）未满足，**生产保持总开关关闭**。
- **所有新能力默认关**：长期记忆总开关、`MINNA_ROUTER_ENABLED` 均默认关，main 上的默认行为与 75756b9 一致（判定路径不激活/零额外模型调用；上下文 assembler、噪音归一、抽取退役为无条件生效的独立改动）。开判定前必须先裁决预算（见「最终状态」裁决项 2）。
- **评测阈值未定**（FC-10）：两轮 gate 均 UNDETERMINED，「过不过」要等提出人/Leader 填 `thresholds.yaml`；ACC-P7-02（四类失败下降）需扩回放集后裁决（夜间 n=2 用例 8 轮，同树复跑即有 ±1 抖动）。
- 评测样本量小：replay_cases 仅 2 条合成用例、黄金集 22 问；faithfulness 等裁判指标有模型侧抖动（同数据两次实跑 0.95 vs 0.9429）。
- 本机 PostgreSQL 无 `haizhao` 角色，测试库连接串须显式 `postgres@`；推理服务因 protobuf 生成物 7.35.1 vs 运行时 6.33.6 本机起不来（固有限制，gate1/gate3 部分项无法本机复验，口型/真机项随部署）。
- codex CLI 认证过期，四个 Phase 的独立评审全部由 claude 独立会话代理承担（已逐次声明降级）；用户白天 `codex login` 后可切回。
- `deploy/health_watchdog.sh` 本地演练仅 6/12 项全绿（engine/inference/frontend/brain 等 6 项属其他服务栈，演练未拉起判 FAIL），生产全绿需在服务器复核。
- `cv-engine/frontend/vite.config.ts` 删 `/openviking-api` 代理（plan 标注可选收尾·前端岗）未做。
