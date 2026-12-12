# eval_p7 离线三层评测（baseline）

- 运行时间：2026-12-10 19:44:38
- 被测树：`/Users/haizhao/project/minna/worktrees/ov-baseline-75756b9/minna-core`
- 用例：`/Users/haizhao/project/minna/repo/minna-core/evals/datasets/replay_cases.yaml`（2 条）；黄金检索集：`/Users/haizhao/project/minna/repo/minna-core/evals/datasets/retrieval_golden.yaml`
- 阈值文件：`evals/datasets/thresholds.yaml` — all_empty (UNDETERMINED by design, FC-10)
- 栈：business API `http://127.0.0.1:64704` / brain `http://127.0.0.1:64705`（本进程拉起，运行结束已回收）
- 隐私：全部为合成用例；产物只含 sha256、数值与原因码，不含家长原文与记忆正文

## 门禁

```
cases=2 layers=retrieval,memory,replies label=baseline
Recall@3=0.5909 (hits=13/22)
hallucination=NA six_slot_coverage=NA (记忆层不适用：目标树无提交闭环；2小时小结六项覆盖参照=0.5)
faithfulness=0.9625 redline_hits=0 four_failures=0/0/6/1
gate: UNDETERMINED (retrieval: 阈值未填（FC-10）→ 未判定；memory: 本轮未取到数据；replies: 阈值未填（FC-10）→ 未判定)
```

## 三层状态

| 层 | 状态 | 说明 |
|---|---|---|
| retrieval | undetermined | retrieval: 阈值未填（FC-10）→ 未判定 |
| memory | not_measured | memory: 本轮未取到数据 |
| replies | undetermined | replies: 阈值未填（FC-10）→ 未判定 |

## 指标明细

- 检索层 Recall@3：`0.5909`（hits=13/22，未命中：q01, q02, q04, q05, q07, q09, q16, q17, q22）
- 记忆层：**不适用**（no_commit_pipeline_in_target_tree）。2 小时小结六项覆盖参照：`0.5`（仅参照，不进门禁）
- 回复层：faithfulness `0.9625`（judged=8），红线命中 `0`/8，四类失败 重复追问=0 换说法=0 像问卷=6 带错阶段=1

## 数据回收

- 合成家长：2 个，撤回同意 2 个；本地业务行回收 `{"user_identities": 2, "consent_records": 4, "deletion_requests": 2, "parent_memory_settings": 0, "action_plans": 0}`

门禁结论：**UNDETERMINED** — retrieval: 阈值未填（FC-10）→ 未判定；memory: 本轮未取到数据；replies: 阈值未填（FC-10）→ 未判定
