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
