# 测试矩阵（safety-alerts）

| AC | 验证点 | 测试 | 层 | 状态 |
|---|---|---|---|---|
| AC-SA-01 | 送达前不称已通知 | `test_emergency_alert_never_claims_notified_before_delivery` | unit(minna-core) | PASS |
| AC-SA-02 | 分级矩阵 | `test_tier_for_rule_matrix` | unit(minna-core) | PASS |
| AC-SA-02 | 手工 bodily 码=urgent | `test_manual_bodily_safety_codes_are_urgent` | unit(minna-core) | PASS |
| AC-SA-02 | urgent 置顶 | `test_list_sorts_urgent_above_followup` | unit(minna-core) | PASS |
| AC-SA-03 | 家长被拒/内部令牌 | `test_alert_list_is_newest_first_and_parent_role_is_forbidden`、`test_internal_report_alert_requires_internal_token` | unit(minna-core) | PASS |
| AC-SA-05 | 转录脱敏 | `tests/security/test_transcript_masking.py` | security | PASS |
| AC-SA-05 | 分隔符手机号脱敏 | （边界清单 F22 缺陷，待复现） | RED 队列 | **RED（缺陷待修）** |
| AC-SA-04 | 语义判定优先 | （口径 C-2 待实现） | RED 队列 | **RED（待实现）** |
| AC-SA-01/03 | 后台端到端 | `e2e/09-emergency.spec.ts`、`10-admin.spec.ts` | e2e | PASS |
