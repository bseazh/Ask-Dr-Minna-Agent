# eval_p7 离线三层评测（baseline）

- 运行时间：2026-12-10 20:38:14
- 被测树：`/Users/haizhao/project/minna/worktrees/ov-baseline-75756b9/minna-core`（git HEAD `75756b9`）
- 用例：`/Users/haizhao/project/minna/repo/minna-core/evals/datasets/replay_cases.yaml`（2 条）；黄金检索集：`/Users/haizhao/project/minna/repo/minna-core/evals/datasets/retrieval_golden.yaml`
- 阈值文件：`evals/datasets/thresholds.yaml` — all_empty (UNDETERMINED by design, FC-10)
- 栈：business API `http://127.0.0.1:64000` / brain `http://127.0.0.1:64001`（本进程拉起，已回收并复查端口释放：api: terminated rc=-15; port re-checked free；brain: terminated rc=-15; port re-checked free）
- 隐私：全部为合成用例；产物只含合成用例数据（期望槽位蒸馏、逐槽覆盖行）、sha256 前缀、数值、阶段标签与原因码；不落真实家长转写，也不落真实记忆正文

## 门禁

```
cases=2 layers=retrieval,memory,replies label=baseline
Recall@3=0.6364 (hits=14/22)
hallucination=NA six_slot_coverage=NA (记忆层不适用：目标树无提交闭环；2小时小结六项覆盖参照=0.5)
faithfulness=0.925 redline_hits=0 four_failures=0/1/6/1 new_issue_primary=0.85
gate: UNDETERMINED (retrieval: 阈值未填（FC-10）→ 未判定；memory: 本轮未取到数据；replies: 阈值未填（FC-10）→ 未判定)
```

## 三层状态

| 层 | 状态 | 说明 |
|---|---|---|
| retrieval | undetermined | retrieval: 阈值未填（FC-10）→ 未判定 |
| memory | not_measured | memory: 本轮未取到数据 |
| replies | undetermined | replies: 阈值未填（FC-10）→ 未判定 |

## 指标明细

- 检索层 Recall@3：`0.6364`（hits=14/22，未命中：q01, q04, q05, q07, q09, q16, q17, q22）
- 记忆层：**不适用**（no_commit_pipeline_in_target_tree）。2 小时小结六项覆盖参照：`0.5`（仅参照，不进门禁）
- 回复层：faithfulness `0.925`（judged=8），红线命中 `0`/8，四类失败 重复追问=0 换说法=1 像问卷=6 带错阶段=1；新问题为主 `0.85`（expect_new_issue 轮 2 个，judged=2，仅出数不进门禁）

## 数据回收

- 合成家长：2 个，撤回同意 2 个；purge 队列排空 `True`（None=本轮没有跑 purge 节拍）；本地业务行回收 `{"chat_messages": 0, "session_memory": 0, "chat_sessions": 0, "memory_commit_jobs": 0, "safety_alerts": 0, "session_reports": 0, "action_plans": 0, "parent_memory_settings": 0, "consent_records": 4, "deletion_requests": 2, "user_identities": 2}`

门禁结论：**UNDETERMINED** — retrieval: 阈值未填（FC-10）→ 未判定；memory: 本轮未取到数据；replies: 阈值未填（FC-10）→ 未判定
