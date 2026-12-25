# REQ：登录、邀请码与知情同意（auth-consent）

来源：specs/02、里程碑一 spec（WP2 账号包，accepted）。

| # | 需求 | 出处 |
|---|---|---|
| AC1 | 家长注册 = 手机号 + 密码 + **学校邀请码**三要素；邀请码决定学校归属 | 里程碑一 spec |
| AC2 | 未同意最新版知情同意的家长一律 403 CONSENT_REQUIRED → 引导到 /consent | specs/02 `[测试:test_unconsented_parent_blocked_with_403]` |
| AC3 | 同意书版本升级强制重新同意 | specs/02 `[测试:test_wp7_version_bump_forces_reconsent]` |
| AC4 | 密码规则：≥8 位含字母和数字（仅设密码时校验，登录不校验旧短密码） | WP2 `[测试:前端 isWeakPassword]` |
| AC5 | 登录失败/注册失败必须留在本页内联报错，不触发 401 跳转漏斗 | parentAuth.ts 设计注释 `[测试:前端 parentPasswordLogin]` |
| AC6 | 客户端自报角色不再被信任（G-1：两个旁路接口已下线）；默认密码账号上线时停用 | 里程碑一 spec 修订 3 |
| AC7 | 长期记忆开关是严格布尔（非布尔 422 且存量值不变），「关闭期」决定记忆边界：关闭期间结束的会话不入长期记忆、重开后不补提交；重开后才结束的会话仍可补提交（漏提交安全网语义保留）；关开关与会话结束并发不留待处理任务 | 边界清单 F11（D-F11-1/3/4/5）`[测试:test_finish_while_switch_off_leaves_no_commit_job]`、`[测试:test_put_rejects_non_boolean]` |
| AC8 | 删除/导出申请生命周期：同类型并发提交只成一条（201+409）；删除申请受理后家长全部接口 401 ACCOUNT_DELETING、引擎校验与 OTP 登录同拒（仅提交未受理、导出申请不受影响）；运营执行删除须服务端二次确认（confirm:false → 409 CONFIRM_REQUIRED 且数据不动），硬删落墓碑拒绝登录并审计执行运营 | 边界清单 F14（C-3/D-F14-1/D-F14-2）`[测试:test_concurrent_same_type_requests_yield_one_row]`、`[测试:test_hard_delete_requires_confirm_then_blocks_login]` |
| AC9 | 访客入口：`POST /auth/guest` 无请求体、公开；开关 `MINNA_GUEST_ENTRY_ENABLED` 默认关闭（未设置即 404 GUEST_ENTRY_DISABLED，不建数据）；打开后每次调用新建一个独立的无手机号家长账号（带 `provider='guest'` 标记、1200 秒欢迎额度、不替访客同意），访客照走 403 CONSENT_REQUIRED 同意门；按 UTC+8 自然日计每日上限 `MINNA_GUEST_DAILY_LIMIT`（默认 100），到顶 429；`/auth/me` 带 `guest` 标记 | 客户演示需求（2026-12-25）`[测试:test_guest_entry_disabled_by_default]`、`[测试:test_guest_entry_enabled_creates_isolated_guest_parent]` |
