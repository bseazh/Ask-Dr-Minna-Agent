# Ask Dr Minna Agent（周博士数字人）开发入口

先读 `docs/diagrams/arch-20261209/图文架构-正文.md`（框架和图）和 `docs/diagrams/arch-20261209/数字人-架构-正文.md`（逐模块问题和已确认的决定），两份的模块编号一致；数字人和语音的文件索引在 `cv-engine/AGENTS.md`。相关记录：复盘台账在 `.task/agent-workflow-retrospective/`，客户确认的决定在 `frontend-prototype/requirements/Confirmed-decisions-exact.md`，踩坑登记在 GitHub Issues，2026-11-20 清理掉的旧供应商代码可从 git 标签 `pre-cleanup-20261120` 找回。

## Commands
都在仓库根目录执行。Python 一律用 `cv-engine/.venv`（`make` 里的 `pip`、`python` 也取自它，所以先 `source cv-engine/.venv/bin/activate`；系统自带的 `python3` 没装依赖），Go 要 1.25。

- 启动（本地）: `cv-engine/.venv/bin/python cv-engine/scripts/minna_run.py start`，逐行打印 `<服务名> started <pid>`；停止用 `stop`。只拉起 brain 18100、inference 15051、engine 18080 和前端 15173（页面 `http://127.0.0.1:15173/minna`），不管 PostgreSQL、业务 API、LiveKit 和 voice-agent；需要仓库旁的 `private-workspace/bailian.env`。
- 探活: `curl http://127.0.0.1:18100/health` 看到 `"status":"ok"`；`curl http://127.0.0.1:18080/api/v1/health` 看到 `"inference_connected":true`（推理服务没起来时它也返回 200，必须看字段）。
- 初始化环境: `cd cv-engine && make setup`（装 Python 依赖，重新生成协议代码，装前端依赖）。全新克隆后必须先跑，否则推理服务起不来。
- 重新生成协议代码: `cd cv-engine && make proto`（改过 `cv-engine/proto/*.proto` 后必须跑；`protoc` 固定 29.3 版本；不跑的话引擎和推理服务会在运行时报错）。`cv-engine/inference/generated/` 不入库，和 venv 里 protobuf 版本不一致时同样起不来，`make test` 在收集阶段报错。
- Build: `cd cv-engine && make build`（编译 Go 引擎，再构建前端）
- Test（引擎和推理服务）: `cd cv-engine && make test`（`pytest tests/unit` 加 `go test ./...`）
- Test（业务和大脑）: `cd minna-core && ./scripts/run_domain_tests.sh all`（默认连 `minna_test` 测试库；第 4 阶段后只剩数据库一条路；换库用 `MINNA_DATABASE_URL`）
- Test（语音接待）: `cd cv-engine/voice-agent && .venv/bin/pytest -v`（先按该目录 `README.md` 建 `.venv`）
- Lint: 仓库没有配置代码风格检查工具，`make lint` 是空目标。静态检查只有前端类型检查 `cd cv-engine/frontend && npm run type-check` 和阶段体检 `cd minna-core && ./scripts/verify_stage.sh` 里的静态搜索。前端端到端在 `cv-engine/frontend/e2e/`，要先起服务和测试数据库
- 一键体检: `./scripts/check_all.sh`（协议→构建→测试→类型检查→前端构建，报告写进 `docs/reports/checks/`）。部署预演: `./deploy/deploy_tencent_full.sh --dry-run`；线上探活在服务器上运行 `deploy/health_watchdog.sh`

## Conventions
违反下面任何一条都会返工。
- 问答必经大脑（`minna-core/minna/brain/`）。任何通道都不得绕过大脑直接调用大模型。
- 日志不落对话正文。日志里只能有问题指纹、原因码和耗时。
- 引擎（`cv-engine/server/`）里不写业务逻辑。业务规则放在 `minna-core/minna/domains/`。
- 引擎（`cv-engine/server/`）不得读写角色对话历史（2026-12 清理后连读都没有了）；对话与记忆只在 minna-core。
- 网关（`deploy/call-minna.caddy`）不得把内部服务直接开放到公网。
- 凭据不入库。配置里用环境变量占位。
- 所有业务表都带 `school_id`。
- MiniMax 合成的语速固定 1.0，音色固定 `minna_cn_clone03`，不得改动。
- 语音回合全部在 `cv-engine/voice-agent/`（livekit-agents）。`cv-engine/inference/` 只剩 gRPC 健康检查壳；不要再往里加插件。
- 替换一条路径时，合并说明里必须写明这次下线什么，并在合并前删掉旧入口。
- 跨服务的约定，每条通道都要配一条测试。
- 每个波次合并时，要回填规格里的实际做法和测试入口。
- 文档里写文件路径和行号之前，先打开文件核对。

## Architecture
- `cv-engine/frontend/src/`：家长端页面在 `pages/parent/`，后台页面在 `pages/admin/`。
- `cv-engine/server/internal/`：Go 实时媒体引擎，端口 18080。建连接、管会话、转发音视频。
- `cv-engine/voice-agent/`：语音接待程序，端口 8082。生产用的识别（qwen streaming STT）和合成（MiniMax bidi 克隆音色）在这里；`cv-engine/inference/` 是健康检查壳（15051）。
- `minna-core/minna/brain/`：大脑，端口 18100。决定每一轮怎么回。
- `minna-core/minna/domains/`：业务规则，按 11 个域分目录（admin_users / auth_consent / catalog / knowledge / memory_commit / parent_requests / plans_reports / safety_admin / session_center / sessions_ledger / survey_eval）。
- `minna-core/minna/api/`：业务 API，端口 18110。`minna-core/minna/worker/`：后台任务。`minna-core/alembic/`：数据库迁移。
- `deploy/`：网关配置、部署脚本、后台进程配置。
- `cv-engine/server/internal/pb/` 和 `cv-engine/inference/generated/` 是协议生成物，不要手改，改 `cv-engine/proto/` 后运行 `make proto`。`cv-engine/server/internal/pb/` 为协议生成物，不要手改。
- 外部服务：百度曦灵数字人、阿里百炼识别、MiniMax 合成、LiveKit、OpenViking 知识库（端口 1933）、PostgreSQL。
- 退役代码已随 2026-12 清理删除；历史实现找回用 git tag pre-cleanup-20261222。

## TDD 强制流程（RED → GREEN → REFACTOR）

铁律：**没有先看到失败的测试，不写任何生产代码**（包括 Bug 修复——先写复现测试）。例外只有原型/生成代码，且要在提交说明里写明。

1. **新功能**：先在 `specs/<feature>/` 更新 spec 与 acceptance-criteria（AC 编号），再写测试（RED，跑一遍确认失败原因正确）→ 最小实现（GREEN，跑全量套件不只是新测试）→ 重构（保持全绿）。最后把测试回填 `test-matrix.md`。
2. **Bug 修复**：先写复现失败的测试；修到绿；该测试从此防回归。规格与代码冲突时登记 `docs/reports/sdd-tdd/known-issues.md`，**不许悄悄改测试预期让红的变绿**。
3. **测试放哪**（分层表见 `docs/architecture/testing-architecture.md`）：纯逻辑→组件单测（前端 vitest / pytest / go test）；跨服务→`tests/contract/`；真库→minna-core 域测试；端到端→Playwright。每条测试要能回答「生产代码哪一行改了它就会挂」。
4. **提交前**：跑 `./scripts/ci.sh`（快闸 <1 分钟，pre-push 钩子也会跑）；动 minna-core 或要发版再跑 `--full`。任何红都要在报告里点名，不允许静默跳过。
5. **验证会红**：写完关键测试，故意改坏一行生产代码确认它真的会失败，再复原（过程记入该模块 test-plan）。

## Things agents get wrong
这些错误都在这个仓库里真实发生过。
- 换了新的实现，旧的不删。比如免费语音换成 LiveKit 之后，旧的浏览器语音回合还留着，线上自检还在检查它。替换时同时写下线清单。
- 跨服务的约定只改了自己负责的目录。比如「带会话键」这条约定，文字问答和免费语音都做了，数字人通话漏了。改约定时搜索全部通道。
- 按目录分工时，在各自的目录里再写一遍已有的能力。合成、识别、任务队列都因此出现了重复实现。动手前先搜索仓库里有没有现成的。
- 待验收的事项没有写进验收清单，于是一直没人验收。新出现的待验收事项要登记到 `docs/07_验收对照表.md`。
- 规格只写计划，不写做完后的实际做法。合并时要回填。
- 部署时没有重新生成协议代码，线上运行时报错。部署前运行 `make proto`。
- 网关配置直接用仓库文件覆盖线上文件。仓库里的文件曾经比线上少一条路由。部署前先对比差异。
- 线上自检往生产库写数据。自检脚本只能做只读操作。
- 引用文档里的数字和行号时没有重新核对，结果写错。写之前打开文件核对。

## Verifying your work
提交前逐项确认：
- [ ] `cd cv-engine && make test` 全部通过
- [ ] `cd minna-core && ./scripts/run_domain_tests.sh all` 全部通过
- [ ] `cd cv-engine/frontend && npm run type-check` 没有报错
- [ ] 改动了跨服务的约定时，每条通道都有一条对应的测试，并且故意去掉约定时该测试会失败
- [ ] 替换了旧路径时，全仓搜索旧入口，结果为零
- [ ] 没有提交凭据，日志里没有对话正文
- [ ] 文档里新增的路径和行号都打开核对过

## 数字人通话并发承载（Phase 6.4 实测，2026-12-10 本机基线）
- 口径与结果：无真实音频的 K 路并发，每路是独立进程的家长进 LiveKit 1.13.11 房间、发 16k 静音麦克风电平，不触发 ASR、大脑、TTS 云调用，不含百度数字人 iframe 渲染。agent 接管延迟：2–4 路全部接上，1.0–6.0s；6 路 5–6/6，1.4–4.5s；8 路 6/8，1.6–6.8s；12 路 5/12，2.3–4.9s（没接上的在排队，不是报错）。
- 稳态扛得住更多路（静音房稳态 CPU 约 23–42%），瓶颈是 job 进程初始化的 CPU 尖峰触发 worker 的 0.7 阈值，CPU 回落即恢复。扩容靠多 worker 副本加预热池，硬顶用引擎 `max_concurrent`。换服务器要用同一脚本重测后更新这一节，重测时每路家长必须独立进程。完整原文见提交 `46d08e7`。
