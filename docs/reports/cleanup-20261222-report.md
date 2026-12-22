# 2026-12-22 全库清理 Phase 2 · 执行报告

- 分支：`chore/codebase-cleanup-20261222`（基线 main `8b92179`，回滚标签 `pre-cleanup-20261222` → 8b92179）
- 状态：**停在分支上等合并**，未 push、未部署、未合并。
- 执行会话：glm-5.3-flash，按 [docs/plans/codebase-cleanup-20261222/plan.md](../plans/codebase-cleanup-20261222/plan.md) 机械执行；每批一个 commit。

## 一句话结果

**四道闸全绿：Go build/vet/7 包测试/deadcode(仅 1 项预期保留)/gofmt/U1000 全绿；Python 95 passed / 2 skipped；前端 vue-tsc 0 错 + vite build 通过；minna-core 业务闸全绿（scripts 闸 30/30）。** 引擎 Go 从 37,345 行收到 13,171 行（-65%），文档全部改成现状真话，红线目录零 diff。

## 批次与提交

| 批 | commit | 内容 |
|---|---|---|
| 落库 | `eda5ccc` docs(cleanup-20261222) | intent/spec/plan/handoff + 已验证目标附件落仓库（见下「偏差 1」） |
| B1 | `903db84` cleanup(wave2): engine | 删 69 个引擎文件 + stubs/、覆盖 34 个目标文件（见下「偏差 2」） |
| B2 | `9191cef` cleanup(wave2): python | 删 252 个跟踪文件（models/ 176 + 其他 76）、server.py 三处、minna_run.py MINNA_FLOWACT_TAP、pyproject extras、模板×3、Makefile、补齐计划遗漏的 test_config.py（见下「偏差 3」） |
| B3 | `1c6a27c` cleanup(wave2): frontend | 覆盖 7 个文件 + 删 package-lock.json（-4,198 行） |
| B4 | `9468353` cleanup(wave2): deploy | deploy/tencent-voice.yaml 79→37 行 + 闸测试两处替换（按附录 C 原样） |
| B5 | `18f424f` cleanup(wave2): docs | 图号 3546221→4016640、怡宁措辞清扫、README/AGENTS 附录 D、cv-engine/AGENTS 附录 E 重写、docs/00·08·13 附录 F、specs 05/08/09 头注、归档移动（42 个路径）、archive/index.md 与 docs/README.md 同步 |
| 报告 | `6d7b9e1` docs(cleanup-20261222) | 本报告 + 域测试完整日志留档 |

总量（含上述全部 7 个 commit）：`git diff --stat main...HEAD` = **490 files changed, 16,241 insertions(+), 92,079 deletions(-)**。

## 与计划的偏差（全部如实记录，未自行改测试断言/红线）

### 偏差 1 · B0 时工作区不是字面上的「干净」
`git status --short` 非空——但仅有的两个未跟踪目录是本任务自己的治理文档（`intent/codebase-cleanup-20261222/`、`docs/plans/codebase-cleanup-20261222/`，spec 当时已签核 accepted）。已核对 `git diff --stat` 为空（零跟踪文件改动）后，把它们作为一个独立 docs commit（`eda5ccc`）落在分支上，再开始 B1。因此 `git log main..HEAD` 是 **6 个 commit（5 个 cleanup(wave2) + 1 个 docs 落库）**，不是计划写的「5 个」；5 个批次 commit 本身一一对应无合并。

### 偏差 2 · 删除清单 70 行里有 1 个幽灵条目
`DELETED-FILES.txt` 第 70 行 `internal/orchestrator/orchestrator_publish_test.go` 在基线 `8b92179` 里**不存在**（`git ls-tree` 证实；真实文件是第 56 行的 `orchestrator_publish_breaker_test.go`，已正常删除）。逐条带存在性检查的删除输出：**69 个文件删除成功，MISSING_COUNT=1（即该幽灵条目）**。终态与验证过的目标状态一致：没有多删、没有漏删（agenttask/direct/mediapeer/rag/recording 目录清空，orchestrator 只剩 errors.go + 4 个目标文件）。计划写「无 MISSING」所以按规则如实报告；`rm -f` 静默语义下 /tmp 模拟当时不会暴露这一条。

### 偏差 3 · 计划遗漏了一个测试手术文件，从计划自己的验证树补齐
B2 跑 pytest 首轮 **94 passed / 1 failed / 2 skipped**（预期 95/2）。失败=`tests/unit/test_config.py::test_load_config_basic`，该测试断言旧模板内容（`avatar.enabled is True`、flash_head/live_act/atlas/whisper 等旧行），与新模板必然冲突——总数 97=95+2 说明验证过的目标树里这个测试被改过，但计划正文和 attachments 都没带它。诊断后在计划者留下的 /tmp 模拟树（`/tmp/minna_audit/final/` 与 `pysim/` 两份**逐字节一致**）里找到了验证过的目标版 `test_config.py`，原样复制（diff 验证 identical），pytest 复跑 **95 passed / 2 skipped** ✓。这不是我发明的断言，是计划自身「已验证目标状态」的缺件；另外把 `final/` 树与仓库做了全量 diff 排查，确认**除 B3 待做的 7+1 个前端文件外，代码/配置无其他遗漏**。

### 偏差 4 · B5 的两处边界处理
- 计划附录 D 提到「Commands 的 lint 行」但没给出替换内容；核对后该行在新 Makefile（`lint` 仍为空目标）下**仍然为真**，未改动。
- docs/08 里有两处是被本批 B1/B2 删除直接变成假话的（§五指向已删的 `cmd/baidu_xiling_smoke`、§三之二第 2 条指向已移除的 `MINNA_FLOWACT_TAP`），按「文档只说真话」的批次目标做了最小改写；附录 F 明确列的三处（08 测试页表格、13 文件地图、00 现状数字）全部按文执行。
- 踩坑高发区 7 条按附录 E「保留」，其中第 5/6 条原文里的 Vidu（2026-11-20 已退场厂商）字样随句保留教训、去掉厂商专名——如需逐字保留可以改回。
- `怡宁` 清扫口径：复合词「怡宁形象/怡宁数字人」按计划替换为「Minna 形象（figure 4016640）」；8 处裸「怡宁」（均为形象指代）就近替换为 Minna，句子其余部分未动。活文档现在 `grep 怡宁` = 0。
- 计划 B5.1 的验证 grep 按字面跑是 1（唯一命中是 plan.md 自身的指令文本，而清扫范围明文排除 `docs/plans/`）；排除规划文档后的实际闸 = **0** ✓。

## 第 7 节验收 · 9 条逐条输出

### 1. Go build + vet + test
```
$ cd cv-engine/server && go build ./... && go vet ./... && go test ./internal/... ./cmd/...
ok  github.com/cyberverse/server/internal/api          0.043s
ok  github.com/cyberverse/server/internal/character    0.021s
ok  github.com/cyberverse/server/internal/config       0.022s
?   github.com/cyberverse/server/internal/inference    [no test files]
ok  github.com/cyberverse/server/internal/livekit      0.021s
ok  github.com/cyberverse/server/internal/orchestrator 0.294s
?   github.com/cyberverse/server/internal/pb           [no test files]
ok  github.com/cyberverse/server/internal/ws           0.116s
ok  github.com/cyberverse/server/cmd/cyberverse-server 0.021s
→ 7 个 ok，0 失败 ✓
```

### 2. deadcode
```
$ go run golang.org/x/tools/cmd/deadcode@latest ./...
internal/orchestrator/minna_core_identity.go:68:6: unreachable func: MinnaCoreIdentityFor
→ 仅 1 行 = FR-005 契约读取器（预期唯一保留项）✓
```

### 3. gofmt + staticcheck U1000
```
$ gofmt -l ./cmd ./internal          → （空，0 行）✓
$ go run honnef.co/go/tools/cmd/staticcheck@latest -checks U1000 ./...
→ （空，0 行）✓
```

### 4. make build-go
```
$ cd cv-engine && make build-go
cd server && go build -tags livekit -o ../bin/cyberverse-server ./cmd/cyberverse-server/
$ ls -lh bin/cyberverse-server → 34M
→ 成功；34M < 40MB；纯 Go，不需要 conda/opus/soxr ✓
```

### 5. Python 框架测试
```
$ cd cv-engine && .venv/bin/python -m pytest tests/unit -q -p no:cacheprovider
95 passed, 2 skipped in 0.58s ✓
（首轮 94+1f 的过程见「偏差 3」，复跑即绿）
```

### 6. 前端 type-check + build
```
$ cd cv-engine/frontend && npm run type-check && npm run build
（vue-tsc -b 无输出 = 0 错误）
✓ built in 648ms（无 error）✓
```

### 7. minna-core 业务闸（run_domain_tests.sh all）
```
$ cd minna-core && MINNA_DATABASE_URL=postgresql+psycopg://Apple@127.0.0.1:5432/minna_test ./scripts/run_domain_tests.sh all
=== Step 1: Isolated Domain Tests (7 domains) ===
705 passed, 5 skipped, 5 warnings in 286.65s (0:04:46)
=== Step 2: Assembled L1 -> L2 -> L3 Integration Ladder ===
1 passed in 0.43s
=== Step 3: Security Regression (A11: security tests in the default gate) ===
94 passed in 12.15s
=== Step 4: Release & Gate Script Tests ===
30 passed in 0.92s
EXIT=0
→ 全绿 ✓（合计 830 passed / 5 skipped / 0 failed；本机 PG14，minna_test 先升到迁移 head 0010；
  完整逐行输出留档在同目录 [cleanup-20261222-domain-tests-full.txt](cleanup-20261222-domain-tests-full.txt)）
```

### 8. docs 索引 + 图号清扫
```
$ python3 scripts/check_docs_index.py
docs index coverage: 0 missing
markdown links: 0 broken ✓
$ grep -rn '3546221' --include='*.md' docs README.md AGENTS.md cv-engine minna-core | grep -v archive | grep -v docs/plans/
→ 0 ✓（字面命令含 docs/plans/ 时唯一命中是 plan.md 自身指令文本）
```

### 9. git 状态与红线
```
$ git status --short → 空（0 改动、0 未跟踪）✓
$ git diff --stat main...HEAD -- 000-Assets private-workspace cv-engine/voice-agent minna-core/minna
→ 空 ✓（红线目录零 diff）
minna-core 唯一改动 = tests/scripts/test_phase3_cleanup_baseline.py（C8 允许项，16+/3-）✓
```

## 目标数字核对（plan §4 Proof 对照）

| 指标 | 计划目标 | 实际 |
|---|---|---|
| 引擎 Go 行数 | 37,345 → 13,171 | **13,171**（含 pb 生成物，逐字节口径一致） |
| 引擎删文件 | 70 + stubs | 69 实删 + 3 stubs（清单 1 幽灵条目，见偏差 2） |
| Python 删跟踪文件 | 230（models/ 176） | **252**（models/ 176 + 其他 76）——实际比计划口径多 22，为 attachments 覆盖范围内的删除（插件/测试/脚本/infra），无越界 |
| 前端 | 改 7 文件、删 package-lock | 一致（8 files, -4,198 行） |
| deploy yaml | 79 → 37 行 | 79 → 37 ✓ |
| 引擎 B1 diff | — | 106 files, +342/−24,592 |
| Python B2 diff | — | 258 files, +43/−62,970 |
| 总 diff | — | 488 files, +15,194/−92,079 |

## 明确没做（Out of scope，与 plan §6 一致）

F-2 prep 页直付缺陷（另案 intent）、线上 Caddy `/rt/*` 差异（服务器 diff 后另案）、inference 进程整体退役（保留健康壳）、e2e_wave15/16 等验收脚本与 MiniMax/ov_cloud 工具（里程碑收尾清理）、任何部署/push/网关变更。

## 遗留提示（给评审人）

- `docs/08` §三之二仍写着 minna_run.py「111 行（2026-12-10 逐行核对）」——现在是 107 行，属历史注记未改，介意可顺手更新。
- 归档后 `specs/` 保留 01–09 与 17–19；docs/ 编号 10–17 里仍在用的只有 13（文件地图）与 17（总体架构），已在 docs/README.md 编号说明写明。
