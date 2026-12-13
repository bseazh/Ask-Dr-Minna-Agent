# WP2.1 测试夹具改造 · 记录

## 一句话效果

测试造号不再走「验证码登录接口」——那是「任何人传个角色就能变成管理员」（A9）漏洞本身所在的入口。现在夹具直接把账号写进测试库、用与登录接口相同的函数自签令牌，约 190 处现有测试调用一行没改；同时所有测试被钉在非生产环境运行，每个用例前后清空登录失败计数（为第 4 步的失败锁定做的准备）。

## 改前

> 以下为 2026-12-12 在 main `f7d5d1a` 上实测。

1. 夹具 `login_and_consent` 走 `POST /api/v1/auth/sms/verify` 建号，`role`、`school_id` 由测试请求自己填——测试依赖的正是 A9 漏洞路径。第 3 步关掉旁路后，约 49 处带非家长角色的测试会全部登不进。
2. 3 个文件把「顺手播种的默认账号」当测试道具：`test_admin_users_and_video_upload.py` 3 处用 `admin / MinnaAdmin2026!` 密码登录拿运营令牌；`test_idor_and_isolation.py` 2 处绕开夹具直调验证码接口传角色（`_login_raw_role`）、1 处并发压测里直调接口造运营号。
3. 测试环境取值随外部 shell 环境漂移（`MINNA_ENV` 没有钉扎）；失败计数器尚不存在，夹具无从清理。

实证漏洞还在（本轮不动它，第 2 步的回归测试就是对着它写、第 3 步才关）：

```
输入：POST /api/v1/auth/sms/verify
      {"phone_e164": "+8619999100001", "otp_code": "123456",
       "school_id": "sz_pilot", "role": "ops"}
结果：200，响应 role = "ops"   ← 任意人拿运营令牌，仍是现状
```

## 改后

- `tests/conftest.py`：`login_and_consent` 签名不变，内部改为 `seed_account` 直写库造号（users + phone 身份 + password_hash 身份，家长带同款幂等 1200s 欢迎额度、不预写同意），再用登录接口同款的 `issue_access_token` 自签令牌——不调任何登录接口，因为两个登录处理器在登录时会顺手播种四个默认账号（第 7 步才删），会往账本表里塞多余行，打破「全表无多余行」类断言（改造中实测发现并绕开，`authenticate_password` 的 `ensure_default_admin` 调用点）。
- 新增公开辅助 `seed_account(phone, school_id, role, password)`：给需要自己控制登录方式的测试用；`fixture_password(role)` 提供满足未来密码规则（8 位含字母数字）的夹具口令。
- `reset_state` 前后调用 `login_throttle.reset_attempts()`（`minna/shared/login_throttle.py` 本提交只落模块缝和重置钩子，计数/锁定逻辑第 4 步填充）。
- 新增 autouse 夹具 `force_non_production_env`：每个用例 `MINNA_ENV=development`，不随外部 shell 漂移。
- 换掉默认账号道具：`test_admin_users_and_video_upload.py` 3 处改夹具造运营号（密码登录接口本身的覆盖保留——显式测接口的调用不属「顺手播种依赖」）；`test_idor_and_isolation.py` 的 `_login_raw_role` 改走夹具、并发压测的运营号改为直写库造号后密码登录。
- 播种机制自身的三个测试（显式调 `ensure_default_accounts` 的参数化用例）不动——第 7 步「只在启动时播种一次」后它们依然成立。

## 怎么验证的

| 验证 | 结果 |
|---|---|
| 全量测试（`./scripts/run_domain_tests.sh all`，默认命令一条跑完） | 736 个用例：732 过、4 跳过、0 失败，退出码 0（与 WP0.1 后基线持平，无新增用例——本步只改夹具不加断言） |
| 漏洞仍在的实证（本轮不修） | 上表输入 → `200` + `role: ops` |
| 夹具结构检查 | `tests/conftest.py` 中 `sms/verify` 调用 0 处（仅 docstring 历史说明）；`test_admin_users_and_video_upload.py` 默认密码引用 0 处 |
| 中途发现并修正的等价性问题 | 夹具首版走密码登录接口 → `authenticate_password` 顺手播种把默认账号的赠额度行写进 `minute_ledger`，`test_idor_minute_ledger_only_own_entries_visible` 的「全表无多余行」断言变红（旧夹具下该测试绿，已用 `git stash` 前后对照确认）→ 改为自签令牌后恢复绿，两处失败用例复跑通过 |

## 提交号

`80d36d8`（2026-12-12 推送 main）。

## 没做的、已知问题

- A9 漏洞本身没修（`sms/verify` 仍按请求 `role` 建号）——按计划第 2 步先写会失败的回归测试、第 3 步才关旁路。
- `test_knowledge.py:61` 等处用播种 reviewer 的手机号（`+8613800000001`）请求 `role="uploader"`，旧、新夹具对「已存在手机号」都返回已有账号（忽略请求角色），该写法实际拿到的是 reviewer 令牌——既有测试语义瑕疵，本轮保持等价行为没有扩大改动；第 3 步关旁路后这类调用点会随统一改造一并理顺。
- 家长令牌自签路径不返回 `needs_consent` 字段（无登录响应体），190 处调用方只取 `(user_id, headers)`，无影响。
