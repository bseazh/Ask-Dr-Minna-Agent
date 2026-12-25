# 规格：登录、邀请码与知情同意（现状）

## 端点（minna-core）
- `POST /auth/register` `{phone, country_code, password, invite_code}`（裸 fetch，失败内联）
- `POST /auth/password/login` `{account, password}`（家长以 E.164 作 account，与后台共用端点）
- `POST /auth/guest`（无请求体，公开；开关 `MINNA_GUEST_ENTRY_ENABLED` 默认关闭 → 404；每次调用新建一个独立的访客家长账号并签发令牌，`guest: true`，每日上限见 AC-AU-09）
- `GET /auth/me`（404 静默降级、401 走漏斗；带 `guest` 标记）；`POST /auth/password/set`
- `GET /consent/latest`（含三卡分组，OpenViking 断连有 fallback）；`POST /consent/accept`；`POST /consent/withdraw`

## 漏斗（前端 parentAuth.ts）
401 → 清 token → /login；403 CONSENT_REQUIRED → /consent；其余不跳转。登录/注册**故意**走裸 fetch 不走漏斗（留在本页内联报错）。

## 安全基线（里程碑一 G 组已落地）
邀请码定学校；固定 OTP 与默认密码已移除（`test_phase2_release_checks.py` 钉住）；角色由服务端判定（G-1 旁路下线）。
