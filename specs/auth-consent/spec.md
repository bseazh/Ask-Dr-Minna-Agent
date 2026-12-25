# Feature：登录、邀请码与知情同意（auth-consent）

需求：[REQ-auth-consent.md](../../docs/requirements/REQ-auth-consent.md)｜现状：[auth-consent.md](../../docs/specifications/auth-consent.md)｜边界：飞书清单（sources/milestone-1-boundary-checklist.md）

范围：邀请码注册 / 密码与 OTP 登录 / 访客入口 / 知情同意门 / 撤回同意（F11 记忆开关、F14 删除与导出申请的 AC 也登记在本域）。不含：引擎侧消费令牌的面（FR-005 服务端验令牌，现状见 [voice-trunk.md](../../docs/specifications/voice-trunk.md)）。

## 实际做法：访客入口（AC-AU-09，2026-12-25，feat/guest-entry）

客户演示要「点一个链接就能进来」，不要手机号 / 密码 / 邀请码。访客是一个真实的、独立的家长账号，不是所有人共用一个。

- **接口**：`POST /api/v1/auth/guest`，公开、无请求体，传输层在 `minna-core/minna/domains/auth_consent/router.py`（`enter_as_guest`）；业务全在 `minna-core/minna/domains/auth_consent/service.py`（`create_guest_account`）。返回 `access_token / user_id / role / school_id / needs_consent / balance_seconds / guest`，前六个字段与登录响应同形。令牌用现成的 `issue_access_token` 签发。
- **开关**：`MINNA_GUEST_ENTRY_ENABLED` 默认关闭，且是**显式** opt-in——只有 `1 / true / on / yes`（去空白、大小写不敏感）算打开，未设置或其它值一律 404 `GUEST_ENTRY_DISABLED`，一行数据都不建。读法同 `fixed_otp_enabled`（环境变量名提成常量 + 转小写后查集合），极性相反；**没有**像固定 OTP 那样在生产环境强制关闭——演示本身可能跑在 `MINNA_ENV=production` 的部署上，关不关只由这个开关决定。
- **建号**：每次调用一个全新的 `users` 行——`phone_e164=NULL`、`role='parent'`、`status='active'`、`school_id=sz_pilot`、`consent_version=NULL`；另加一行 `user_identities(provider='guest', provider_uid=<该用户 id>)` 作访客标记。角色和学校写死在 service 里，不从请求取（本接口没有请求体，塞进来的 `role` / `school_id` 被忽略，有用例钉住）。`consent_version` 留空：访客必须自己走 `/consent/accept`，绝不替他同意。
- **欢迎额度**：复用 `_grant_initial_minutes_pg`，与注册 / OTP 登录是同一条幂等账本行（`grant:<uid>:initial`，1200 秒），没有另写一套。
- **每日上限**：`MINNA_GUEST_DAILY_LIMIT`（非负整数照用，`0` = 临时关门；未设置或非法值回退 100）。口径 = **按访客标记行 `user_identities.created_at`**（建号事务的 `now()`，与 `users.created_at` 同刻）落在 **UTC+8 自然日** `[零点, 次日零点)` 内的行数，**全局**计数（不按学校分——访客只进默认试点校）。到顶 → 429 `GUEST_DAILY_LIMIT_REACHED`，不建数据。计数前先取事务级 advisory 锁 `guest_entry:daily_limit`，把「计数 → 建号」串行化，并发下不超发（口径同邀请码核销 / `member_cap` 的 N3 先例）。
- **`GET /auth/me`**：`MeResponse` 新增 `guest: bool`（默认 false）；带 `provider='guest'` 身份行即为 true。访客的 `display_account` 固定 `"guest"`、`phone_masked` 为 `null`。其余字段不变，普通账号的断言未动。
- **访客在鉴权上就是普通家长**：未同意前所有业务接口照旧 403 `CONSENT_REQUIRED`；同意后放行。没有新角色、没有新鉴权分支。
- **数据库**：**无新迁移**。`users.phone_e164` 自初始迁移起就可空且唯一（多个 NULL 不冲突），`user_identities.provider` 没有 CHECK 约束、`provider_uid` 长 160 装得下用户 id。
- **本次没有下线任何东西**。已知问题见 `docs/reports/sdd-tdd/known-issues.md` 的 KI-48（访客账号会累积并计入学校 `member_cap`；访客无凭据无法再次登录，设计如此；访客数据清理策略待产品拍板）。
- **测试入口**：`minna-core/tests/domains/test_auth_guest.py`（33 条，含 20 路并发不超发），矩阵见 [test-matrix.md](test-matrix.md) 的 AC-AU-09 行。
