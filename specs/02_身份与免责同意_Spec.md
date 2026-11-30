# Spec 02：身份登录与免责同意门禁（M1 + M2）

> 归属赛道：**Track C（家长入口）** ｜ 对应波次：**Wave 1** ｜ 前置依赖：**Spec 01**

---

## 一、定位与修改边界

- **做什么**：实现家长登录（手机验证码、邮箱链接、微信匿名登录）、以手机号为唯一主键的多渠道账号合并、最新版免责声明展示与同意留痕、全局 403 门禁、以及撤回同意触发的级联删除与 Token 吊销。
- **不做什么**：不索取微信昵称/头像；不存孩子真实姓名。
- **独占修改目录**：`minna-core/minna/domains/auth_consent/`、`minna-core/tests/domains/test_auth_consent.py`、`cv-engine/frontend/src/pages/parent/LoginPage.vue`、`ConsentPage.vue`。

---

## 二、业务规则与不可违背红线

1. **手机号唯一主键（M1）**：所有付费账本、行动计划与找回均绑定至 `users.phone_e164`。微信登录仅获取匿名 `openid`，首次进入提示绑定手机号；若手机号已存在，必须合并为同一 `canonical_user_id`，**余额与行动计划不得丢失**。
2. **全局 403 同意门禁（M2）**：除 `/auth/*`、`/consent/latest`、`/health` 外，任何家长业务接口只要当前用户未同意最新 `CURRENT_CONSENT_VERSION`，后端**强制返回 `403 {"code": "CONSENT_REQUIRED"}`**（不可仅靠前端隐藏页面）。
3. **撤回同意即删数据**：调用 `/api/v1/consent/withdraw` 后，立即吊销所有活跃 Token，创建 `deletion_requests` 并清空该用户的 `chat_messages` 与 `action_plans`。
4. **初始权益发放**：新家长首次完成手机号注册，幂等发放每月默认 20 分钟（1200 秒）面对面额度。

---

## 三、核心接口契约

| 方法与路径 | 说明 | 关键返回 |
| --- | --- | --- |
| `POST /api/v1/auth/sms/verify` | 手机验证码登录/注册（支持 `SMS_BACKEND=dev\|tencent`） | `access_token`, `user_id`, `needs_consent`, `balance_seconds` |
| `POST /api/v1/auth/wechat/callback` | 微信匿名登录 | `access_token`, `needs_phone_bind`, `needs_consent` |
| `POST /api/v1/auth/merge-phone` | 微信/邮箱账号绑定合并至手机号主键 | `canonical_user_id`, `balance_seconds` |
| `GET /api/v1/consent/latest` | 获取最新版免责声明（中/英） | `policy_version`, `title_zh`, `summary_zh` |
| `POST /api/v1/consent/accept` | 留痕同意当前版本（旧版本拒绝返回 400） | `accepted: true`, `record_id` |
| `POST /api/v1/consent/withdraw` | 撤回同意并触发级联清理 + 吊销 Token | `withdrawn: true`, `deletion_request_id` |

---

## 四、按部就班执行步骤

- [x] **Step 1（Wave 0）**：完成 `domains/auth_consent/router.py` 契约骨架与内存单测。
- [ ] **Step 2（Wave 1）**：将 `auth_consent` 切换至 PostgreSQL（`users` / `user_identities` / `consent_records` / `deletion_requests`）与 JWT 签名（替换内存 Token）。
- [ ] **Step 3（Wave 1）**：接入双模 `SMS_BACKEND=dev|tencent` 与 `WECHAT_BACKEND=mock|oauth`。
- [ ] **Step 4（Wave 1）**：在 `cv-engine/frontend` 新建 `LoginPage.vue` 与 `ConsentPage.vue`，路由守卫识别 `403 CONSENT_REQUIRED` 自动跳转同意页。

---

## 五、强制自检测试（Test Plan）

| 用例编号 | 测试场景 | 输入与操作 | 预期结果 |
| --- | --- | --- | --- |
| `T-02-01` | 未同意强制 403 门禁 | 新手机登录，不调用 `/consent/accept`，直接请求 `GET /api/v1/catalog/home` | 返回 HTTP `403` 且 `detail.code == "CONSENT_REQUIRED"` |
| `T-02-02` | 微信合并至手机号主键 | 先手机号注册获得 1200s；再用微信登录并调用 `/auth/merge-phone` 绑定该手机号 | 返回同一 `canonical_user_id` 且 `balance_seconds == 1200` |
| `T-02-03` | 撤回同意级联删除与吊销 | 已登录用户保存一条行动计划后调用 `/consent/withdraw`，再用原 Token 请求 `/plans` | 撤回返回 200；原 Token 请求返回 `401`；行动计划与消息清零 |
| `T-02-04` | 前端 E2E 闭环（Wave 1） | Playwright 打开 `/login` → 输入测试手机号 → 跳转 `/consent` → 勾选同意 | 正常进入首页且刷新页面登录态保持 |

**执行命令**：
```bash
cd github-repo/minna-core && ./scripts/run_domain_tests.sh auth_consent
```

---

## 六、阶段验收标准（Stage Gate）

- `./scripts/run_domain_tests.sh auth_consent` **全部通过**；
- `cv-engine/frontend` 执行 `npm run build` **0 报错**；
- 重启 `minna-core:18110` 后，已同意用户的状态在 PostgreSQL 中持久保留。
