# evals/ — 离线三层评测（Phase 4）

对「问周博士」数字人做**改造前后同集对照**的离线评测包：同一份数据集分别打基线树与被测树，产出三层指标、`compare.md` 与一个三态门禁结论。

- 规格：`intent/openviking-integration/spec.md` D-10 / SCN-21~23 / N-5 / FC-10
- 计划：`docs/plans/openviking-integration/plan.md` Phase 4
- 阈值拍定状态：**未拍定**（FC-10）——见 `datasets/thresholds.yaml`，拍定前门禁恒为 `UNDETERMINED`

## 三层

| 层 | 数据 | 指标 | 代码 |
|---|---|---|---|
| 检索 retrieval | `datasets/retrieval_golden.yaml`（22 问，源自 `docs/eval/ov_knowledge_question_list.md`，原文件不动） | Recall@3 + 每问命中 URI/书目 | `retrieval_probe.py` + `metrics.recall_at3` |
| 记忆 memory | `datasets/replay_cases.yaml`（两场多轮 + 两场之间触发提交） | 六项槽位覆盖率 + 幻觉率（【补充】行须有家长原话依据；`forbidden_memory` 不得出现） | `replay.py` + `metrics.six_slot_coverage` / `metrics.hallucination_rate` |
| 回复 replies | 同上回放的逐轮回复 | faithfulness（裁判模型，沿用大脑的 LLM 配置口径）+ 红线命中（复用 `minna.brain.prompts` 规则闸）+ 四类对话失败计数 + `new_issue_primary`（裁判对 `expect_new_issue` 轮的「新问题为主」率，**仅出数不进门禁**） | `judge.py` + `metrics.four_failure_counts` / `metrics.redline_check` / `metrics.new_issue_primary_score` |

四类对话失败（Spec 成功标准 2）：卡阶段重复追问 / 换说法识别不到 / 像问卷 / 被噪音或跑偏带错阶段。变体轮（错字、同音字、跑偏）把阶段带跑一律计入「带错阶段」（错字轮也不例外）。

## 门禁（三态）

```
gate: PASS | FAIL | UNDETERMINED
```

- 任一阈值留空 ⇒ 该层「未判定」，整轮 `UNDETERMINED`——**空阈值永远不会判过**（FC-10 / N-5）。
- 阈值填了非数值（多打单位、写成 `>=0.7` 等）同样按「未填」处理，但会 warn 一条 `threshold_value_ignored_non_numeric`（只记层名和键名，不落值内容）——拍定动作不会静默消失。
- 红线命中是硬门禁：出现 1 次整轮 `FAIL`，与阈值无关（D-10「一项不过整次判失败」），此时 reason 里同时保留各层阈值失败明细。
- 某层本轮没取到数据（裁判不可用、提交没完成、探针失败）记 `not_measured`，同样不判过。
- 阈值拍定后直接填 `datasets/thresholds.yaml` 的数值即可，不需要改任何代码。

## 用法

```bash
source cv-engine/.venv/bin/activate   # 先激活（评测用 cv-engine 的 venv）

# 1) 被测树（当前 main）：拉起自己的本地栈（业务 API + brain，空闲端口），跑三层
cd minna-core && ../cv-engine/.venv/bin/python -m evals.run_eval \
    --config evals/datasets/thresholds.yaml --label tested

# 2) 基线树（改造前 worktree）：同一份数据集。提交步骤按能力探测自动跳过
#    （该树没有 minna/worker/memory_commit.py，原因码 no_commit_pipeline_in_target_tree；
#    --skip-commit 只是把同一跳过强制用在有管线的树上，产物记 commit_skipped_by_flag）
../cv-engine/.venv/bin/python -m evals.run_eval \
    --config evals/datasets/thresholds.yaml --label baseline \
    --tree-minna-core ../../worktrees/ov-baseline-75756b9/minna-core --skip-commit

# 3) 前后对照
../cv-engine/.venv/bin/python -m evals.run_eval --compare-only \
    --art-dir docs/reports/eval/eval_p7_<时间戳>_tested \
    --compare-with docs/reports/eval/eval_p7_<时间戳>_baseline

# 其他入口
python -m evals.run_eval --plan-only          # 只打印计划与阈值状态，不执行
python -m evals.retrieval_probe --help        # 单独跑检索探针（支持 --tree-minna-core 切树）
python -m evals.run_eval --no-stack --api-base http://127.0.0.1:18110 --brain-base http://127.0.0.1:18100

# 可配置性检查（ACC-P7-05：临时加/改用例只改 yaml）时把产物指到 /tmp，
# 否则 git status 会多出 docs/reports/eval/ 下的临时产物目录：
python -m evals.run_eval --cases /tmp/replay_cases_plus_one.yaml \
    --art-dir /tmp/eval_p7_config_check
```

产物（`docs/reports/eval/eval_p7_<时间戳>_<label>/`）：`summary.md`、`retrieval.json`、`memory.json`、`replies.json`、`run_meta.json`（两轮都有时再加 `compare.md`；`run_meta.json` 记被测树 `tree_git_head`）。stdout 顺序：回收证据行（`reclaim api/brain: …`）→ `artifacts: …` → 三行指标 → 最后一行恒为 `gate: PASS|FAIL|UNDETERMINED` 门禁结论。

## 切树原理

`--tree-minna-core <path>` 决定被测树：业务 API 与 brain 从该目录起 uvicorn；检索探针在子进程里把该目录插到 `sys.path[0]` 再 `import minna.brain.knowledge`（基线树入口是 `ov_selfhost_base` 直连自托管 OpenViking，被测树入口是 `ov_gateway_base` 走业务 API 网关，探针按函数签名自动适配）；红线规则闸同样从该树加载 `minna.brain.prompts`。记忆层提交步骤按该树是否有 `minna/worker/memory_commit.py` 决定跑不跑（`replay.commit_pipeline_available`），purge 节拍对 `data_purge`/`memory_commit` 各自独立 import，树里缺哪个就跳哪个并记原因码。两棵树绝不进同一进程。

## 隔离与隐私

- 只回放 `datasets/` 里的**合成台词**；产物落的是合成用例数据（期望槽位蒸馏、逐槽覆盖行）加 sha256 前缀、数值、阶段标签与原因码——**不落真实家长转写，也不落真实记忆正文**；合成台词本身只存在于 `datasets/`。
- 评测专用 OpenViking 账户 `dr-minna-eval`（`MINNA_OV_ACCOUNT`），专用服务用户 `svc-minna-eval`，18 本预设书**只灌不删**（`scripts/ov_reimport_books.py --verify-only` 复验 18/18；需业务 API 在跑，走网关内部路由）。
- 每条用例一个合成家长（dev OTP 123456，手机号 = 固定前缀 + 纳秒时钟/run_id 哈希 5 位 + 用例序号 1 位，恒 ≤15 位、跨运行不碰撞）；运行结束自动撤回同意 → 真实 purge beat 排空 → 本地业务行回收（见 `replay.cleanup_parents`；`purge_drained=None` 表示本轮没跑 purge 节拍）。
- LLM 凭据只从 `private-workspace/bailian.env` 读入进程环境（`--env-file`），不进仓库、不进日志、不进产物。

## 资源生命周期

`run_eval` 拉起的 uvicorn 进程在 `finally` 里 terminate → wait → kill → **复查端口已释放**，并在 stdout 打 `reclaim api/brain: …` 回收证据；评测自身不碰本机已在运行的其它服务（OpenViking 1933 只读）。

## 结构校验

`tests/domains/test_evals_datasets.py`（20 条）：三份数据集的结构、golden 书 slug 必须存在于 `minna.brain.knowledge.BOOK_TITLE_MAP`、空阈值永判不过、红线硬门禁（含层明细保留）、非数值阈值留原因码、四类失败检测器（含错字轮带跑阶段）、基线树提交管线探测、purge 节拍独立 import、回收表子表先删与按列过滤、合成家长手机号 E.164 上限与跨运行不碰撞、「新问题为主」聚合不进门禁。加用例/加问题只改 yaml，不改代码（ACC-P7-05）。
