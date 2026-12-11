# eval_p7 改造前后对照（同一数据集）

- 被测树（改造后）：`/Users/haizhao/project/minna/repo/minna-core`
- 基线树（改造前）：`/Users/haizhao/project/minna/worktrees/ov-baseline-75756b9/minna-core`
- 数据集：replay_cases 2 条 / golden 22 问（两棵树同一份，未改动）

## 检索层

- Recall@3：基线 `0.6364` → 改造后 `0.6818`（Δ `0.0454`）
- 基线未命中：q01, q04, q05, q07, q09, q16, q17, q22
- 改造后未命中：q01, q05, q07, q09, q16, q17, q22
- 端到端检索耗时中位：基线 `194ms` → 改造后 `209ms`

## 记忆层

- 基线：**不适用**——基线树没有长期记忆提交闭环（探测 `minna/worker/memory_commit.py` 不存在，原因码 `no_commit_pipeline_in_target_tree`），回放的提交步骤对该树跳过，无持久事实可核对。
- 参照（不进门禁）：基线 2 小时小结六项覆盖 `0.5`（仅工作记忆，会话过期即失）。
- 改造后：六项覆盖 `0.5`，幻觉率 `0.2`（跨会话持久事实，由显式结束触发、真实 worker 提交）。

## 回复层

| 四类对话失败 | 基线 | 改造后 |
|---|---|---|
| repeat_ask | 0 | 0 |
| rephrase_missed | 1 | 0 |
| questionnaire | 6 | 5 |
| stage_misled | 1 | 1 |
| 红线命中 | 0 | 0 |
| faithfulness | 0.925 | 0.9125 |

## 口径说明

- 两棵树跑同一份用例与同一份黄金检索集；检索层各自经自己的入口（基线直连自托管 OpenViking，改造后经业务 API 网关）。
- 记忆层基线「不适用」是事实口径（能力探测：基线树没有 `minna/worker/memory_commit.py`），不是 0 分；对照表以参照值呈现。
- 阈值未拍定（FC-10），两轮门禁均为 UNDETERMINED；本对照只给数据。
