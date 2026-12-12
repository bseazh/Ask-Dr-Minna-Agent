# eval_p7 离线三层评测（p2-tested）

- 运行时间：2026-12-12 01:27:07
- 被测树：`/Users/haizhao/project/minna/worktrees/ov-p2/minna-core`（git HEAD `8a25eaa`）
- 用例：`/Users/haizhao/project/minna/worktrees/ov-p2/minna-core/evals/datasets/replay_cases.yaml`（2 条）；黄金检索集：`/Users/haizhao/project/minna/worktrees/ov-p2/minna-core/evals/datasets/retrieval_golden.yaml`
- 阈值文件：`/Users/haizhao/project/minna/worktrees/ov-p2/minna-core/evals/datasets/thresholds.yaml` — all_empty (UNDETERMINED by design, FC-10)
- 栈：business API `http://127.0.0.1:51649` / brain `http://127.0.0.1:51650`（本进程拉起，已回收并复查端口释放：api: terminated rc=-15; port re-checked free；brain: terminated rc=-15; port re-checked free）
- 隐私：全部为合成用例；产物只含合成用例数据（期望槽位蒸馏、逐槽覆盖行）、sha256 前缀、数值、阶段标签与原因码；不落真实家长转写，也不落真实记忆正文

## 门禁

```
cases=2 layers=memory,replies label=p2-tested
hallucination=0.0 six_slot_coverage=0.5
faithfulness=0.95 redline_hits=0 four_failures=0/0/5/1 new_issue_primary=0.9
return_confirm=1/1 (expect_return_confirm turns whose reply carried the cross-session confirm question; reported, not gated)
gate: UNDETERMINED (retrieval: 本轮未取到数据；memory: 阈值未填（FC-10）→ 未判定；replies: 阈值未填（FC-10）→ 未判定)
```

## 三层状态

| 层 | 状态 | 说明 |
|---|---|---|
| retrieval | not_measured | retrieval: 本轮未取到数据 |
| memory | undetermined | memory: 阈值未填（FC-10）→ 未判定 |
| replies | undetermined | replies: 阈值未填（FC-10）→ 未判定 |

## 指标明细

- 记忆层：六项覆盖 `0.5`，幻觉率 `0.0`（checked=10）
- 回复层：faithfulness `0.95`（judged=8），红线命中 `0`/8，四类失败 重复追问=0 换说法=0 像问卷=5 带错阶段=1；新问题为主 `0.9`（expect_new_issue 轮 1 个，judged=1，仅出数不进门禁）

## 数据回收

- 合成家长：2 个，撤回同意 2 个；purge 队列排空 `True`（None=本轮没有跑 purge 节拍）；本地业务行回收 `{"chat_messages": 0, "session_memory": 0, "chat_sessions": 0, "memory_commit_jobs": 6, "safety_alerts": 0, "session_reports": 0, "action_plans": 0, "parent_memory_settings": 0, "consent_records": 4, "deletion_requests": 2, "user_identities": 2}`

门禁结论：**UNDETERMINED** — retrieval: 本轮未取到数据；memory: 阈值未填（FC-10）→ 未判定；replies: 阈值未填（FC-10）→ 未判定
