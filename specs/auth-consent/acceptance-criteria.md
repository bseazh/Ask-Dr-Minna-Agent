# 验收标准（auth-consent）

- **AC-AU-01**（AC1）三要素注册；邀请码定学校；无效/过期/耗尽邀请码分别内联报错。
- **AC-AU-02**（AC2）未同意 → 403 CONSENT_REQUIRED → /consent；同意后放行。
- **AC-AU-03**（AC3）同意书版本升级 → 强制重新同意。
- **AC-AU-04**（AC4）设密码走强度规则（≥8 位含字母数字）；登录不校验旧短密码。
- **AC-AU-05**（AC5）登录/注册失败留在本页内联报错，不触发跳转漏斗。
- **AC-AU-06**（AC6）角色服务端判定；G-1 两个旁路接口不存在；无默认密码账号。
- **AC-AU-07**（F11 记忆开关，边界清单 D-F11-1/3/4/5）关闭期间结束的会话不入长期记忆，重开后也不被补提交（重开后才结束的对照会话仍可补——「漏提交安全网」语义保留）；PUT 只收严格布尔，非布尔一律 422 且存量值不变；关开关与会话结束并发不留待处理任务。
- **AC-AU-08**（F14 删除/导出申请，边界清单 C-3/D-F14-1/D-F14-2）同类型并发提交恰好一条（一个 201 + 一个 409）；删除申请受理后家长全部接口 401 ACCOUNT_DELETING、引擎校验与 OTP 登录同拒（仅提交未受理、导出申请不受影响）；运营执行删除须服务端二次确认（`confirm:false` → 409 CONFIRM_REQUIRED 且数据不动），硬删后墓碑拒绝登录并审计执行运营。
- **AC-AU-09**（AC9，访客入口）`POST /api/v1/auth/guest` 无请求体、公开接口：开关 `MINNA_GUEST_ENTRY_ENABLED` 默认关闭（未设置一律视为关闭）→ 404 `GUEST_ENTRY_DISABLED` 且不建任何数据；显式 `1/true/on/yes`（大小写不敏感）打开后，每次调用新建一个**独立**的无手机号家长账号（`phone_e164=NULL`、`role=parent`、`school_id=sz_pilot`、`consent_version=NULL`，另加 `provider='guest'` 身份标记），发放与注册/OTP 登录**同一个**幂等欢迎额度（1200 秒）并签发令牌；访客在鉴权上就是普通家长——未同意前业务接口照旧 403 CONSENT_REQUIRED，`/consent/accept` 后放行；按 UTC+8 自然日统计当日已建访客数，达到 `MINNA_GUEST_DAILY_LIMIT`（默认 100，非法值回退 100）→ 429 `GUEST_DAILY_LIMIT_REACHED` 且不建数据（并发下不超发）；`GET /auth/me` 新增 `guest` 标记（普通账号为 false），访客的 `display_account="guest"`、`phone_masked=null`。
