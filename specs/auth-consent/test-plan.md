# 测试计划（auth-consent）

| 层 | 位置 | 覆盖 |
|---|---|---|
| unit | `minna-core/tests/domains/test_auth_consent.py`（29 条）、`test_invites.py` | AC-AU-01/02/03 |
| unit | `minna-core/tests/domains/test_memory_setting_api.py` | AC-AU-07（F11 记忆开关） |
| unit | `minna-core/tests/domains/test_parent_requests.py` | AC-AU-08（F14 申请/受理/执行删除） |
| unit | `minna-core/tests/domains/test_auth_guest.py`（33 条） | AC-AU-09（访客入口：开关 / 独立建号 / 同意门 / 每日上限 / 并发不超发 / /auth/me 标记） |
| security | `tests/security/test_auth_entry_hardening.py`、`test_idor_and_isolation.py` | AC-AU-06 |
| unit(前端) | `tests/unit/parentAuth.test.ts`、`services-smoke.test.ts` | AC-AU-04/05 |
| e2e | `02-consent-gate`、`03-consent-accept`、`20-register-login-journey` | 端到端 |
| e2e | `wp6-data-requests.spec.ts` | AC-AU-08 端到端 |
| e2e | 尚无——访客入口的端到端（访客页 → 同意书 → 家长首页）随前端访客波次补登 | AC-AU-09 端到端 |
| 闸 | `test_phase2_release_checks.py`（无固定 OTP/默认密码） | AC-AU-06 |
