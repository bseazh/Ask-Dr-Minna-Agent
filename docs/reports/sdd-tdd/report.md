# SDD+TDD 精简版 · 执行报告（2026-12-22）

- 分支：`chore/sdd-tdd-baseline`（起点 main `e704722`，含清理分支合并）
- 范围裁决：grill-me 8 条（见 [docs/plans/sdd-tdd-baseline/plan.md](../../plans/sdd-tdd-baseline/plan.md) 锁定稿）——精简版·带牙齿，**不做** 18 模块全套文档
- 约束遵守：未改任何业务逻辑；发现的问题一律登记 [known-issues.md](./known-issues.md)；测试预期只对齐「已验证的现状」，两处 stale 测试明确标「未覆盖/待修」而没有改绿

## 交付一览（9 个 commit）

| commit | 内容 |
|---|---|
| （起点）`e704722` | 清理分支 ff-merge 进 main + 恢复误删的 package-lock.json（B0 止损） |
| 锁定稿 | plan.md 精简版（grill-me 裁决落盘） |
| `263a228` | **B1 基线**：全部套件实跑留档（baseline-20261222.md + tests/baseline.json + known-issues.md） |
| `a151c6b` | **B2 测试保护**：前端 vitest 78 条 + 跨服务契约 9 条；修掉一个清理期真回归 |
| `71dcbdb` | openapi 快照刷新（里程碑一端点从未回填）+ 契约闸改只读 `--check` |
| `c4c7362` | **B3 SDD 层**：requirements/specifications/architecture 三层 + 5 个核心模块四件套 + 测试地图 + 矩阵闸（54 行 0 问题） |
| `c4ee0a2` | **B4 最小整理**：域测试补 5 入口、voice-agent pytest 目录陷阱修复（KI-3）、pip resolver 注记（KI-4）、文档漂移修正 |
| `7a5800a` | **B5 CI**：scripts/ci.sh（本地快闸 ~40s，pre-push 已激活）+ GitHub Actions 7 jobs |
| （本提交） | **B6/B7**：AGENTS.md TDD 强制节 + 本报告 |

## 基线数字（全部实跑）

| 套件 | 基线前 | 基线后（本次） |
|---|---|---|
| Go 引擎（-race） | 103 Test 全绿（无 -race、无覆盖率记录） | **全绿**，总覆盖率 37.7% 首次可见 |
| 推理壳 | 95/2 | 95/2，覆盖率 70% |
| voice-agent | **从未在本机跑过** | venv 首装+首跑 **72 过**，覆盖率 54% |
| minna-core | 830/5 | 830/5（与清理验收一致，无回归） |
| 前端单测 | **0** | **78 过**（vitest，纯逻辑层） |
| 跨服务契约 | 无 | **9 过**（WS 链+红线、账本、REST+openapi） |
| e2e Playwright | 未跑过 | **83 过 / 2 环境受限**（需要引擎；5 个数据依赖已用种子修复） |
| CI | 无 | 本地快闸 <1 分钟 + Actions 7 jobs（**工作流尚未真跑过**——等首次 push） |

## 测试当场抓住并修复的问题（这就是「牙齿」）

1. **清理 B3 引入的真回归**：`loadSessionLaunchState` 丢失 `avatar_enabled` 回读 → 新单测红 → 已修复（保留原行为）。
2. **OpenAPI 快照漂移**：里程碑一端点（reveal 参数、脱敏描述等 +4438 行）从未回填快照 → 契约闸现在钉住（`--check` 只读）。
3. **voice-agent pytest 目录陷阱（KI-3）**：裸 `pytest` 会跑错项目 → pytest.ini 隔离后 72 过。
4. e2e 5 个失败归因为缺种子数据（环境），复跑全绿——**不是**代码回归。

## 最终验证（收尾时实跑）

`./scripts/ci.sh`（快闸）ALL GREEN；`./scripts/ci.sh --full`（带显式 MINNA_DATABASE_URL）**exit 0**：域 705/5 + 集成 1 + 安全 94 + 闸脚本 30，与基线一致。过程中发现并修复：`--full` 未显式给数据库 URL 时会连默认 `postgres@` 角色（本机无此角色，710 条全数连库失败）——已在 ci.sh 加守卫，缺 URL 直接明确报错退出，不假装跑过。

## 登记未修（known-issues.md）

KI-1 toMediaUrl docstring 与行为不符（e2e 零 404 证明现网无实伤）；KI-2 两条 e2e 需引擎+stale「欢迎词」断言（待你确认 Q-1 后修）；KI-5/6 文档注记已顺手修掉；里程碑一边界清单 31 条缺陷种子已导入（谁动那个模块谁先复现再修）。

## 明确没做（按裁决）

- 18 模块全套规格文档（只做了核心 5 个 + 飞书清单导入）
- 物理目录迁移（组件测试原地不动）
- 修任何业务 bug（F-2 计费疑缺陷等，另案 intent）
- push（默认不推；`git push origin main chore/sdd-tdd-baseline` 由你决定，push 后 Actions 7 个 job 会首次真跑——**工作流的正确性目前只经过本地等价步骤与 YAML 语法校验**）

## 新会话上手（一句话版）

改任何代码前先跑 `./scripts/ci.sh`（约 40 秒全绿是你的起点）；按 AGENTS.md「TDD 强制流程」干活；规格查 `specs/<feature>/`，需求查 `docs/requirements/`，契约查 `docs/specifications/cross-service-contracts.md`。


## 追加（2026-12-23）：F09 引用胶囊三条边界缺陷已按 TDD 修复

边界清单（飞书）F09 三条「待改」按 RED→GREEN 完成，测试名沿用清单指定：

| 缺陷 | RED 证据 | GREEN 修改 | 测试 |
|---|---|---|---|
| D-F09-1 裸《书名》两道门放行 | 单元直测两道门：scrub 原样放行《正面管教》、style 无 book_title reason | 清洗门补 `_BOOK_TITLE_RE`（CJK 回复剥《…》）；`style_check` 新增 `book_title_surface` reason（残留即 fallback 接管） | `test_brain_leak_redline.py::test_bare_book_title_without_trigger_word_is_scrubbed` |
| D-F09-3 短 slug `iy-ignore` 漏拦 | vitest：2 段 slug 出现在 excerpt 未被拦 | `TECH_LEAK_RE` 对齐 brain 端 `_SLUG_TOKEN_RE`（`iy-*` 任意段拦；通用词 3 段起，time-out 保留） | `knowledge.test.ts > drops short 2-3 segment kebab slugs` |
| D-F09-5 citations 晚于 is_final 挂错条 | vitest：晚到事件未回填当前气泡 | `useChat` citations 分支：10 秒窗内回填当前 assistant 气泡，否则照旧 park | `useChat.test.ts > attaches late citations to the current assistant bubble` |

回归面：leak 文件 17 过、brain style 相关 5 域 144 过、前端 vitest 80 过。矩阵已回填（specs/brain、specs/voice-trunk），known-issues 已标注。

## 追加：GitHub Actions 首跑问题与修复（2026-12-23）

首跑（run 51102739018）4 绿 2 红，两红均为环境/工作流问题而非代码回归，已修复并二/三跑验证：

1. **inference**：工作流内拼的 pb2 生成缺 `__init__.py` 且归一化不完整 → 抽共用脚本 `cv-engine/scripts/generate_pb2_python.sh`（从零重建本地验证 95/2；末尾 import 冒烟校验）；随后又暴露 `openai`/`websockets` 缺失 → extras 补 `llm,tts,qwen,voice_llm`。
2. **minna-core**：7 条 seed 测试缺 ffmpeg + CJK 字体 → core job 装 `ffmpeg fonts-noto-cjk fontconfig`，字体路径用 `fc-list :lang=zh` 动态探测（runner 是 ubuntu 开发版，硬编码路径不可靠）。
3. 工作流文件在一次编辑中被块标量转义写坏 → 整体重写并过 yaml 校验。
