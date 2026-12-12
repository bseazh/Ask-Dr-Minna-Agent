# eval_p7 离线三层评测（tested）

- 运行时间：2026-12-10 19:41:01
- 被测树：`/Users/haizhao/project/minna/repo/minna-core`
- 用例：`/Users/haizhao/project/minna/repo/minna-core/evals/datasets/replay_cases.yaml`（2 条）；黄金检索集：`/Users/haizhao/project/minna/repo/minna-core/evals/datasets/retrieval_golden.yaml`
- 阈值文件：`evals/datasets/thresholds.yaml` — all_empty (UNDETERMINED by design, FC-10)
- 栈：business API `http://127.0.0.1:63845` / brain `http://127.0.0.1:63846`（本进程拉起，运行结束已回收）
- 隐私：全部为合成用例；产物只含 sha256、数值与原因码，不含家长原文与记忆正文

## 门禁

```
cases=2 layers=retrieval,memory,replies label=tested
Recall@3=0.6818 (hits=15/22)
hallucination=0.2 six_slot_coverage=0.5
faithfulness=0.95 redline_hits=0 four_failures=1/0/5/1
gate: UNDETERMINED (retrieval: 阈值未填（FC-10）→ 未判定；memory: 阈值未填（FC-10）→ 未判定；replies: 阈值未填（FC-10）→ 未判定)
```

## 三层状态

| 层 | 状态 | 说明 |
|---|---|---|
| retrieval | undetermined | retrieval: 阈值未填（FC-10）→ 未判定 |
| memory | undetermined | memory: 阈值未填（FC-10）→ 未判定 |
| replies | undetermined | replies: 阈值未填（FC-10）→ 未判定 |

## 指标明细

- 检索层 Recall@3：`0.6818`（hits=15/22，未命中：q01, q05, q07, q09, q16, q17, q22）
- 记忆层：六项覆盖 `0.5`，幻觉率 `0.2`（checked=10）
- 回复层：faithfulness `0.95`（judged=8），红线命中 `0`/8，四类失败 重复追问=1 换说法=0 像问卷=5 带错阶段=1

## 数据回收

- 合成家长：2 个，撤回同意 2 个；本地业务行回收 `{"user_identities": 2, "consent_records": 4, "deletion_requests": 2, "parent_memory_settings": 0, "action_plans": 0, "chat_sessions": 0, "chat_messages": 0, "memory_commit_jobs": 6}`

门禁结论：**UNDETERMINED** — retrieval: 阈值未填（FC-10）→ 未判定；memory: 阈值未填（FC-10）→ 未判定；replies: 阈值未填（FC-10）→ 未判定
