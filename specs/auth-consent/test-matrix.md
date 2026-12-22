# 测试矩阵（auth-consent）

| AC | 验证点 | 测试 | 层 | 状态 |
|---|---|---|---|---|
| AC-AU-01 | 邀请码注册 | `test_invites.py`（全部） | unit(minna-core) | PASS |
| AC-AU-02 | 未同意 403 | `test_unconsented_parent_blocked_with_403` | unit(minna-core) | PASS |
| AC-AU-03 | 版本升级重同意 | `test_wp7_version_bump_forces_reconsent` | unit(minna-core) | PASS |
| AC-AU-03 | 同意书三卡分组+降级 | `test_consent_latest_groups_into_three_cards` | unit(minna-core) | PASS |
| AC-AU-04 | 密码规则 | `isWeakPassword`（前端）+ 登录不校验：`parentPasswordLogin`（前端） | unit | PASS |
| AC-AU-05 | 登录失败不跳转 | `parentPasswordLogin tests` | unit(前端) | PASS |
| AC-AU-06 | 入口加固/IDOR | `tests/security/`（94 条全绿） | security | PASS |
| AC-AU-06 | 无固定 OTP/默认密码 | `test_dev_scripts_provision_accounts_instead_of_fixed_otp` | scripts 闸 | PASS |
| AC-AU-02/03 | 同意门端到端 | `e2e/02-consent-gate.spec.ts`、`03-consent-accept.spec.ts` | e2e | PASS |
