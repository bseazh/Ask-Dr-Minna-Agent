# 开发入口

先读 `docs/diagrams/arch-20261209/图文架构-正文.md`（框架和图）和 `docs/diagrams/arch-20261209/数字人-架构-正文.md`（逐模块问题和已确认的决定）。两份的模块编号一致。

数字人和语音的文件索引在 [cv-engine/AGENTS.md](cv-engine/AGENTS.md) 的「数字人接入文件索引」。

## Commands

以下命令都在仓库根目录执行。

- 初始化环境: `cd cv-engine && make setup`（装 Python 依赖，重新生成协议代码，装前端依赖）
- 重新生成协议代码: `cd cv-engine && make proto`（改过 `cv-engine/proto/*.proto` 后必须跑；`protoc` 固定 29.3 版本；不跑的话引擎和推理服务会在运行时报错）
- Build: `cd cv-engine && make build`（编译 Go 引擎，再构建前端）
- Test（引擎和推理服务）: `cd cv-engine && make test`（`pytest tests/unit` 加 `go test ./...`）
- Test（业务和大脑）: `cd minna-core && ./scripts/run_domain_tests.sh all`（默认连 `minna_test` 测试库；第 4 阶段后只剩数据库一条路）
- Test（连指定数据库）: 同上一条命令，用 `MINNA_DATABASE_URL` 指向目标库（例如 `postgresql+psycopg://Apple@127.0.0.1:5432/minna_test`）
- 阶段体检: `cd minna-core && ./scripts/verify_stage.sh`（只跑业务测试、静态搜索和前端构建；不包含引擎、推理服务和前端端到端）
- 前端类型检查: `cd cv-engine/frontend && npm run type-check`
- 前端端到端: `cv-engine/frontend/e2e/`，要先起服务和测试数据库
- Lint: 仓库没有配置代码风格检查工具。现有的静态检查只有前端类型检查和阶段体检里的静态搜索
- 部署预演: `./deploy/deploy_tencent_full.sh --dry-run`
- 线上探活: 在服务器上运行 `deploy/health_watchdog.sh`

## Conventions

违反下面任何一条都会返工。

- 问答必经大脑（`minna-core/minna/brain/`）。任何通道都不得绕过大脑直接调用大模型。
- 日志不落对话正文。日志里只能有问题指纹、原因码和耗时。
- 引擎（`cv-engine/server/`）里不写业务逻辑。业务规则放在 `minna-core/minna/domains/`。
- 生产环境必须设置 `MINNA_PERSISTENCE_DISABLED=true`，引擎不得读写角色对话历史。
- 网关（`deploy/call-minna.caddy`）不得把内部服务直接开放到公网。
- 凭据不入库。配置里用环境变量占位。
- 所有业务表都带 `school_id`。
- MiniMax 合成的语速固定 1.0，音色固定 `minna_cn_clone03`，不得改动。
- 推理服务在 `cv-engine/inference/`，不在 `cv-engine/server/` 下面。改到语音相关的约定时要同时检查这里。
- 替换一条路径时，合并说明里必须写明这次下线什么，并在合并前删掉旧入口。
- 跨服务的约定，每条通道都要配一条测试。
- 每个波次合并时，要回填规格里的实际做法和测试入口。
- 文档里写文件路径和行号之前，先打开文件核对。

## Architecture

- `cv-engine/frontend/src/`：家长端页面在 `pages/parent/`，后台页面在 `pages/admin/`，上游遗留页面直接放在 `pages/` 下。
- `cv-engine/server/internal/`：Go 实时媒体引擎，端口 18080。建连接、管会话、转发音视频。
- `cv-engine/inference/`：推理服务，端口 15051。识别、合成、大模型的对接插件。
- `cv-engine/voice-agent/`：语音接待程序，端口 8082。在 LiveKit 房间里收音、问大脑、放音。
- `minna-core/minna/brain/`：大脑，端口 18100。决定每一轮怎么回。
- `minna-core/minna/domains/`：业务规则，按 8 个域分目录。
- `minna-core/minna/api/`：业务 API，端口 18110。
- `minna-core/minna/worker/`：后台任务。
- `minna-core/alembic/`：数据库迁移。
- `deploy/`：网关配置、部署脚本、后台进程配置。
- `cv-engine/server/internal/pb/` 和 `cv-engine/inference/generated/` 是协议生成物，不要手改，改 `cv-engine/proto/` 后运行 `make proto`。
- 外部服务：百度曦灵数字人、阿里百炼识别、MiniMax 合成、LiveKit、OpenViking 知识库（端口 1933）、PostgreSQL。
- 不在产品主路径上、等待清理的代码：`cv-engine/models/`、`cv-engine/inference/plugins/voice_llm/`、`cv-engine/inference/plugins/avatar/`、`cv-engine/server/internal/agenttask/`、`rag/`、`recording/`。新代码不要引用它们。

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
- `cv-engine/AGENTS.md` 和 `cv-engine/claude.md` 是两份手工同步的文件，已经出现一处不一致。修改时两份都要改；其中一份漏改就会不一致。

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

实测口径：无真实音频的 K 路并发基线。每路 = 独立进程合成家长进 LiveKit 房间、发 16k 静音麦克风电平（真实 SFU 转发 + voice-agent RoomIO/VAD 路径），不触发 ASR/大脑/TTS 云调用，不含百度数字人 iframe 渲染（真机项）。栈：engine(18081) + LiveKit 1.13.11(7880) + voice-agent worker（单进程、预热池 3、prod 阈值=整机 CPU 0.7）+ minna-api(18110)，与日常桌面应用共存。

结果（agent 接管延迟 = 家长进房到 RoomIO linked）：

| 并发 K | agent 接管 | 接管延迟 |
| --- | --- | --- |
| 2–4 | 全部接上 | 1.0–6.0s |
| 6 | 5–6/6 | 1.4–4.5s |
| 8 | 6/8（30s 窗口内，其余为排队非报错） | 1.6–6.8s |
| 12 | 5/12（同上） | 2.3–4.9s |

结论与建议：

- 稳态扛得住更多路（静音房稳态 CPU 约 23–42%）；限制来自 job 进程初始化瞬时 CPU 尖峰触发 worker 的 0.7 阈值，worker 短暂「full capacity」暂停接新调度，CPU 回落即恢复，已接房间不受影响。
- 专用服务器部署时按核数扩容：多 worker 副本（livekit 官方扩容路径）+ 预热池，产品层硬顶用引擎 `max_concurrent` 控制（e2e 本机用 16）。
- 该基线需在目标服务器上用同一脚本重测后更新本节；脚本要点：每路家长必须独立进程（单进程多房间会把 FFI 连接串行化，得出假瓶颈）。

## 相关记录

- 重构复盘和改进台账：`.task/agent-workflow-retrospective/`
- 需求、代码、测试的差异清单：`.codebase-interview/output/`
- 客户确认的决定：`frontend-prototype/requirements/Confirmed-decisions-exact.md`
- 历史踩坑问题登记在 GitHub Issues（已关闭的条目里带修复提交）
- 2026-11-20 清理掉的旧供应商代码（讯飞、Vidu、DUIX、阿里、火山）可以从 git 标签 `pre-cleanup-20261120` 找回
