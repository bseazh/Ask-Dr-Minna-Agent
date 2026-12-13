# WP2.2–WP2.10 账号包 · 记录

> WP2.1（测试夹具改造）单独立记录，见 [wp2.1-夹具改造](../wp2.1-夹具改造/report.md)。

## 一句话效果

「任何人传个角色就能变成管理员」的漏洞通道全部关闭：注册接口不再认角色和学校参数，接管链的两个接口直接删除；密码连续错 5 次锁 10 分钟；新密码强制 8 位以上带字母和数字；家长注册必须持学校运营当场生成的邀请码（每校同时只有一个在用，用完即换）；四个写死的默认账号不再在登录时顺手创建，生产环境改为脚本从环境变量显式建号；登录页重做成「密码登录 + 邀请码注册」两个标签页，体验号快捷填入、运营入口、验证码标签页连代码带开关一起删除；前端到端测试不再依赖任何写死的验证码和密码。仓库里已经搜不到写死的密码（`Minna2026!`、`MinnaAdmin2026!`）和验证码（`123456`）。

## 改前

> 以下为 2026-12-12 在 main `c04f070`（WP0.1 之后）上实测或打开文件核对。

1. **A9 旁路（漏洞本体）**：`POST /api/v1/auth/sms/verify` 接受请求体里的 `role` 和 `school_id`——任何人传 `role=admin` 就能拿到运营令牌；对已存在的非家长账号还能直接发验证码登进别人的号。另有 `/api/v1/auth/wechat/callback`（接管链，`router.py:258`）和 `/api/v1/auth/merge-phone`（`router.py:282`）两个接口把外部身份并进任意账号。
2. **没有失败锁定**：密码可以无限次试错；`login_throttle.py` 尚不存在。
3. **没有密码强度**：新设密码任意长度；`admin / MinnaAdmin2026!` 是文档化的默认账号。
4. **邀请码不存在**：注册只需要手机号 + 验证码，谁都能注册进任意学校。
5. **登录顺手播种**：`authenticate_password` 和用户列表接口里各有一处 `ensure_default_admin` 调用（`admin_users/service.py:402、441`）——只要有人用默认账号登录过一次，四个默认账号就永久落库。
6. **前端**：登录页三个标签（验证码/密码/体验号快捷填入），验证码是写死的 `123456`；后台登录页带演示开关和写死的 admin/reviewer 密码。
7. **端到端测试**：`helpers.ts` 用 `DEV_OTP=123456` 走验证码登录建家长；`adminLoginApi` 靠传角色造管理员——测试自身依赖的正是漏洞路径。

## 改后

按 plan 第 7 节 WP2 的 13 步顺序落地（步骤 1 见 WP2.1 记录）：

**后端（提交 86fe438，步骤 2–8）**

- 关旁路：`role`/`school_id` 请求参数失效，验证码登录只建家长；生产环境固定验证码强制关闭（`auth_consent/service.py:165`，`is_production_env()` 优先于环境开关）；G-1 两个接口连同 service 函数删除（不是 404 桩，全仓零引用）；G-2 生产环境拒绝非 E.164 账号串（`admin_users/service.py:532`），开发测试保留用户名别名。
- 失败锁定（`shared/login_throttle.py`）：600 秒窗口内第 5 次失败后，第 6 次起 429 `TOO_MANY_ATTEMPTS` 提前拒绝；查到用户按 `user_id` 计数（手机号/用户名同桶），查不到按归一化账号串；成功登录、运营重置密码清零；日志只记 `hash_text(账号键)`。
- 密码规则：新建密码 ≥8 位且含字母和数字（`PASSWORD_TOO_WEAK`）；验证侧永不套强度（短错密码 401 而非 400）；管理重置同样过强度门并清锁定。
- 邀请码（`admin_users/invites.py`）：8 位无歧义字符集（去 0O1I）`secrets` 生成、大小写不敏感；每校一个在用码（新建自动停用旧码）；核销 = 原子条件 UPDATE（在用 + 未过期 + 已用<名额），与建用户同事务；0 行核销重读分类为 `INVALID_INVITE_CODE` / `INVITE_EXPIRED` / `INVITE_EXHAUSTED`；手机号已注册 409 `PHONE_ALREADY_REGISTERED`，失败注册不烧名额。
- 不播种：启动播种是唯一播种，登录/用户列表的两处顺手调用与函数本体下线（下线清单在提交说明）；`scripts/bootstrap_staff.py` 从环境变量幂等创建首个运营 + 审核员，缺变量交互输入，只打印编号和角色。
- 管理端点（仅运营）：`POST/GET /api/v1/admin/invites`、`POST /api/v1/admin/invites/{code}/disable`，列表含剩余/已用/谁用了（手机号脱敏）；S1 用户列表默认 `phone_masked`，`?reveal=true` 仅运营（他人 403）。
- 迁移 `0005_school_invites`：新表 + `users.invite_id` 可空列，只加不改。

**前端（提交 87b2781，步骤 5/8/9）**

- `passwordRules.ts` 与后端同款规则，注册与改密弹窗联动文案（三语言）。
- 邀请管理页 `InvitesPage.vue`（导航「邀请码管理」）：生成/列表/停用；`UsersPage` 默认脱敏 + 「显示完整号码」按钮（403 回退并提示仅运营）；重置密码弹窗不预填、提交前过强度门。
- 登录注册页重做（客户网页稿版式）：照片 + 品牌字，两个标签页；注册三项 = 手机号 + 密码 + 邀请码（学校从邀请码带出）；体验号快捷填入、运营入口、验证码标签页、`VITE_SHOW_DEMO_HINTS` 开关删除；`parentAuth.ts` 下线 `sendSmsCode`/`verifySmsCode`/`loginWithWechatCode`/`mergePhone` 及三个响应类型（下线清单在提交说明）；`messages.ts` 删写死的 `123456` 与两组默认密码键。

**门禁与开发脚本（提交 a9f6e94，步骤 10–11）**

- 红线 RL-6「固定验证码开关必须关」+ RL-4 取值对齐进 `preflight_redlines.sh`，`test_phase2_release_checks.py` 守卫；`e2e_prod_verify.py` 改环境变量读账号；`docs/21` 验收步骤同步；5 个调登录接口的开发脚本统一改显式建号 + 密码登录，共用 `_dev_provisioning.py`（随机凭据只在进程内存活，不落盘不打印）；`specs/11`、`specs/14` 加已下线标记。

**端到端（提交 64d61bd，步骤 12）**

- `helpers.ts` 重写：删 `DEV_OTP`/`sendCode`/`apiLogin`/`adminLoginApi`；`staffLogin('ops'|'reviewer')` 读 `.staff-credentials.json`（gitignored）密码登录；`registerParentOnly` = 铸码 + 邀请码注册；`ensureUploader` = 注册 + 管理员指派角色 + 重登；`global-setup.ts` 用随机凭据跑 `bootstrap_staff.py`。
- 新增 `20-register-login-journey.spec.ts`：J-ACC-01（B1 运营台 UI 发码 → B4 坏码拒绝 → B6 已注册手机提示 → B7 注册 → B8 同意进家长首页）与 J-ACC-02（B9–B11 错密码 → B13 第六次锁定文案 + 找回指引 → B16 运营台重置密码 → 新密码立即登录，验证 G-4 重置清计数），全部在真实浏览器 UI 走通。
- 15 个既有 spec 适配，`01-login.spec.ts`（验证码登录页已不存在）下线。

## 怎么验证的

| 验证 | 结果 |
|---|---|
| minna-core 全量（`run_domain_tests.sh all`，minna_test 库） | 768 passed / 4 skipped / 0 failed（domains 651 + integration 1 + security 91 + scripts 25）；基线 733（728 过 5 跳），通过数 +40 |
| cv-engine `make test` | pytest 231 passed / 7 skipped；go test 全 ok |
| E2E playwright 全量（真实栈：brain+inference+engine+前端+18118 后端） | 74 passed / 4 skipped / 0 failed（78 个，含新增旅程 2 个） |
| `npm run type-check` | 通过 |
| 变异检查——登录节流 | A–F 六处（锁定阈值/计数路径/清零/prune）逐一转红后恢复 |
| 变异检查——邀请码 | A/B/C/E + D'（复活旧「补设密码」路径）全红后恢复；并发 20 抢 1 名额恰 1 成功 |
| 变异检查——S1 脱敏 | 3 处全红后恢复 |
| 变异检查——红线门禁 | 注回写死凭据即红（2 个守卫测试） |
| 全仓搜索写死凭据 | `Minna2026!`/`MinnaAdmin2026!`/`MinnaReview2026!`/`123456`（验证码语义）零残留；剩两处良性（`S_123456` speaker 示例、`91234567` 港澳示例） |
| `bootstrap_staff.py` 实跑 | 本机 minna_dev 与 minna_e2e 各跑通：幂等、只打印编号和角色、日志无密码 |
| `e2e_prod_verify.py` 本地真栈 | check1 4/4 PASS |
| 压测脚本冒烟 | load_test（4 家长 5s）QPS 216.8、错误率 0，全程密码登录 |

## 提交号

- `86fe438` — 后端：步骤 2–8（回归测试、关旁路、节流、密码规则、邀请码、不播种、管理端点、S1）
- `87b2781` — 前端：步骤 5/8/9（密码规则联动、邀请管理页、登录注册页重做）
- `a9f6e94` — 门禁与开发脚本：步骤 10–11（RL-6、显式建号、验收文档）
- `64d61bd` — 端到端：步骤 12（helpers 去验证码化、旅程 spec、15 个 spec 适配）

## 没做的、已知问题

- **WP2.10 的预发验证按 plan 留给 WP8**：`e2e_prod_verify.py` 的完整验收「和 WP8 一起在预发环境验」（plan 第 7 节步骤 11），本轮只跑了本地真栈 check1；WP2.5 的「生产模式下脚本跑通」同样在 WP8 做。本里程碑不部署（硬规则 1）。
- **G-10 留给上线切换**：关掉播种不影响库里已有的默认账号——生产库四个默认账号仍存在且旧密码有效，生产环境的强制关闭（固定验证码/用户名登录/自动播种）已生效，但停用旧账号是 WP8 的事（plan G-10 明确）。
- **G-12 留给上线切换**：`MINNA_ENV=production` 要在服务器 `/etc/minna/env` 里真正设置，强制关闭才会触发（plan G-12，WP8 切换清单第一项）。
- **E2E 首轮曾 6 失败，逐一定性后全绿**：2 个环境性（minna_e2e 停在旧迁移 → `alembic upgrade head`；/tmp 媒体文件被 macOS 清理 → 清 89 条 stale 目录行后 `seed_rich_media.py` 重建，catalog 42 条、stale 0）；1 个经 stash 对照证明与本次改动无关（wave6-media 播放元数据等待，重播种后自然通过）；3 个测试自身 bug 已修（J-ACC-01 邀请码每校单码语义——setup 注册改用台里码避免停用台码；J-ACC-02 `browser.request` 不存在改注入 `request` fixture；wave8b 弱密码文案命中静态提示两元素，断言收窄到 `.error-line`）。
- **minna_dev 残留**：压测冒烟和 bootstrap 实跑按生产同一条链写在 minna_dev，留下少量随机手机号测试账号与积分账本行；测试库（minna_test/minna_e2e）由夹具自动清理，无残留。
