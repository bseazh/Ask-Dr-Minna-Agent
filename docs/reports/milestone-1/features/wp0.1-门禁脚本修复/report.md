# WP0.1 门禁脚本修复 · 记录

## 一句话效果

原来「跑全量测试」只跑 636 个用例：78 个安全测试和 19 个脚本测试不在默认命令里；阶段体检脚本里有一个永远通过的假检查（找一个早已删除的函数）、一个必然失败的死检查（扫描一个已删除的插件文件）、跑测试时不带测试库地址（会连到开发库，而测试夹具会清空业务表）；一键体检在没有测试库时跳过业务测试照样报成功。现在默认命令跑全部 736 个用例，假检查换成真的检查，死检查指向现役代码，测试库不可达时诚实报错。

## 改前

> 说明：以下均为 2026-12-12 在 main `c04f070` 上实测或打开文件核对的结果。

1. 默认命令只跑 636 个用例。`minna-core/scripts/run_domain_tests.sh` 的 `all` 目标只有两步（domains + integration）；安全测试（78 个）和脚本测试（19 个）要单独跑，实际没人把它们放进任何门禁。
2. 体检脚本带假检查：`minna-core/scripts/verify_stage.sh` 旧 79 行找 `_log_latency({`——`minna/brain/app.py` 里早没有这个函数，检查永远通过。
3. 体检脚本带死检查：旧 116–124 行的红线 7 扫描 `cv-engine/inference/plugins/tts/minimax_tts_plugin.py`——这个文件已删除，检查必然失败。
4. 体检脚本跑测试不带数据库地址：旧 71 行的 pytest 没设 `MINNA_DATABASE_URL`，落进 `minna/db/session.py:20` 的默认值 `minna_dev`（开发库），而测试夹具每个用例清空全部业务表。
5. 一键体检假绿：`scripts/check_all.sh` 旧 73–78 行，没设 `MINNA_DATABASE_URL` 时把业务测试记为 SKIP 然后 exit 0。

```
# 改前的默认命令（输入）
./scripts/run_domain_tests.sh all
# 结果：只有 Step 1 (domains) 和 Step 2 (integration)，共 636 个用例
# security 78 个、scripts 19 个不在其中
```

## 改后

```
# 同一条命令（输入）
./scripts/run_domain_tests.sh all
# 结果：4 步全绿
#   Step 1 domains:            631 passed, 4 skipped
#   Step 2 integration:          1 passed
#   Step 3 security (新增):     78 passed
#   Step 4 scripts (新增):      22 passed（19 旧 + 3 新守卫）
# 合计 732 passed, 4 skipped, 0 failed（736 个用例）
```

配套变化（diff 见提交）：

- `run_domain_tests.sh`：默认测试库连接串带上用户名（原来不带用户名在本机必然连不上）；加防呆——指向 `minna_dev` 直接拒绝执行；`brain` 目标补上漏掉的 2 个文件（10/10）；新增 `accounts` 目标（账号包回归，WP2 落地后自动生效）。
- `verify_stage.sh`：自带测试库地址（默认 `minna_test`，指向 `minna_dev` 拒绝执行）；L2 加安全测试；「Brain 日志零原文」换成真检查（延迟日志写入点必须存在，且 payload 不得出现原文键）；红线 7 改扫现役定版值（`handlers.go` 音色常量 + `voice-agent/minimax_tts.py` 音色与语速基线）；红线 8 排除报告 HTML 里 base64 图片数据的已核实误报。
- `check_all.sh`：没有测试库时该步记 FAIL、退出非 0，不再 SKIP 后报成功；脚本测试改用虚拟环境解释器（系统 python3 没装依赖，原来必挂）。

## 怎么验证的

| 验证 | 结果 |
|---|---|
| 基线（改前，按目录跑） | 733 个用例：728 过、5 跳过、0 失败 |
| 全量（改后，默认命令一条跑完） | 736 个用例：732 过、4 跳过、0 失败（新增 3 个门禁守卫测试） |
| 变异检查 1：从 verify_stage.sh 删掉安全测试 | `test_verify_stage_defaults_to_test_database_and_refuses_dev` 变红 ✔ |
| 变异检查 2：从 brain 目标删 1 个文件 | `test_run_domain_tests_brain_covers_all_brain_test_files` 变红 ✔ |
| 三个脚本 `bash -n` 语法检查 | 全部通过 |
| 阶段体检完整验收（整套服务在跑） | `verify_stage.sh wave0` 退出码 0：PASS 15 ｜ WARN 1（业务 API wave0 不要求）｜ FAIL 0 |

## 提交号

见 git log（本文档提交时回填）。

## 没做的、已知问题

- 验收过程中发现一个测试与「整套服务在跑」的环境冲突：`tests/domains/test_memory_isolation.py` 的 `test_session_key_misuse_blocked_before_brain` 依赖「本机 18100 没有 brain」（期望降级应答 `BRAIN_UNAVAILABLE`），真实 brain 一起来就变成拿到真 brain 的 401。这不是本轮改动引入的（基线时服务没起所以没暴露），本轮按 `tests/security/test_injection_hardening.py:127` 的现成做法把前提显式化（`BRAIN_BASE` 钉到不可达地址），服务运行中复跑该文件 15 个用例全过。
- `minna-core/.venv`（Python 3.14，缺 PyYAML）是历史残留的半成品虚拟环境，本轮统一用 `cv-engine/.venv`（仓库约定的解释器）。
