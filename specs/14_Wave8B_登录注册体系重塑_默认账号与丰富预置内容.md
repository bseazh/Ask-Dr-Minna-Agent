# Spec 14：Wave 8-B 登录注册体系重塑 + 开箱默认账号密码 + 对话输入引导与丰富预置内容

> **【本 spec 的账号体系部分已下线，2026-12-12 里程碑一对齐 WP2】**默认四账号（`parent`/`vip`/`admin`/`reviewer` + 固定密码）、固定验证码 `123456`、体验账号一键填入、登录接口自填角色与学校——这些是本 spec 建立的机制，也是后来查出的「任何人可把自己变成管理员」漏洞的入口，已全部删除。现行做法：注册 = 手机号 + 密码 + 学校邀请码；登录 = 手机号 + 密码（生产拒绝用户名）；后台首个运营/审核员由 `minna-core/scripts/bootstrap_staff.py` 从环境变量创建，不再自动播种。见 `docs/reports/milestone-1/features/` 的 WP2 记录。下文为 Wave 8-B 当时的历史做法，仅存档。

> **适用对象**：`haizhao` 无头研发蜂群（`minna-swarm`：`0: main` + `1: worker-be` + `2: worker-fe` + `3: ops`），与 `Spec 13` 同波次合并上线至腾讯云 `https://call-minna.hehaizhao.site`。
> **核心目标**：彻底解决当前「外层弹窗拦路、家长无默认账号密码、手机号不输 `+86` 就报错、缺少手机号注册设密流程、进入后内容单薄且不知道怎么输入提问」五大痛点，做到**打开即登、一键体验、可自由注册、内容充实、各种输入异常全兜底**。
> **强制汇报飞书文档（与 Spec 13 一起写入，附默认账号表与新登录/注册页截图）**：`https://zhihui-ai.feishu.cn/wiki/L9vDwRFkOikj31kVe1IcgpK5nwf?from=from_parent_docx`

---

## 一、现场已查明的 5 个登录痛点（必须逐一清零）

1. **外层浏览器原生 Basic Auth 弹窗挡路**：Caddy 对整站开启了 Basic Auth，正常用户打开链接先撞上丑陋的浏览器系统密码框。
2. **家长端无默认账号密码**：线上 `/api/v1/auth/password/login` 仅初始化了管理员 `admin`，未初始化任何默认家长密码账号（输手机号密码直接 `401 INVALID_CREDENTIALS`）。
3. **手机号校验反人类**：前端 `LoginPage.vue` 强校验 `/^\+[1-9]\d{6,14}$/`，国内用户习惯直接输 `13800138000`（不带 `+86`）或香港 `91234567`（不带 `+852`），当场被拦报错，且无法输入用户名登录。
4. **缺少手机号注册流程**：`/login` 只有「验证码登录」和「密码登录」，没有「手机号注册（设置密码）」，且开发态验证码 `123456` 在界面毫无提示。
5. **进入后输入无引导、预置内容偏少**：对话页空白输入框缺少典型育儿情景快捷提问气泡；部分种子目录仅 1 条或无真实媒体落盘。

---

## 二、双轨施工明细

### 轨 1：派给 `1: worker-be`（4 组默认账号幂等预置 + 手机号注册 API + 智能号码解析 + 丰富种子资产）

#### T1.1 幂等预置 4 组开箱即用默认账号（PostgreSQL 与 Memory 双模自动生效）
- **涉及文件**：
  - `minna-core/minna/domains/admin_users/service.py`
  - `minna-core/minna/api/app.py`（在 `lifespan` / 启动时自动调用 `ensure_default_accounts()`）
- **必须幂等预置的 4 组固定默认账号（密码统一 PBKDF2 哈希入库，绝不明文落日志）**：

| 用途 | 支持登录的账号（任填其一均可） | 默认密码 | 角色 | 预置状态与数据 |
| --- | --- | --- | --- | --- |
| **1. 默认新家长体验号** | `parent` 或 `13800138000` 或 `+8613800138000` | `Minna2026!` | `parent` | 已同意最新免责声明（直达 `/parent` 首页），预置 `1200s`（20 分钟）面对面额度 |
| **2. 回访老家长演示号** | `vip` 或 `13900139000` 或 `+8613900139000` | `Minna2026!` | `parent` | 已同意最新免责声明，预置 `960s`（16 分钟）余额 + **1 条已保存行动计划**（《早上起床和孩子玩猜动物叫声小游戏》）+ **2 份历史育儿总结报告**，专门用于演示「次日回访问候」与「我的计划」完整效果 |
| **3. 后台超级运营/上传号** | `admin` 或 `13800000000` 或 `+8613800000000` | `MinnaAdmin2026!` | `ops` | 管理后台全权限（上传知识/视频/音频/工具箱、用户管理、赠送分钟） |
| **4. 后台独立审核发布号** | `reviewer` 或 `13800000001` 或 `+8613800000001` | `MinnaReview2026!` | `reviewer` | 专门用于审核发布 `admin` 上传的知识文档（完美配合 `uploader != reviewer` 审发分离红线） |

#### T1.2 新增「手机号注册」API 与智能号码标准化（内地/香港/澳门自适应）
- **涉及文件**：
  - `minna-core/minna/domains/auth_consent/router.py` & `service.py`
  - `minna-core/minna/domains/admin_users/router.py` & `service.py`
  - `minna-core/tests/domains/test_auth_consent.py`（补齐注册、号码自动补区号、重复注册 409、默认账号直登单测）
- **具体要求**：
  1. **新增统一号码标准化函数 `normalize_phone_or_account(raw: str, country_code: str = "+86")`**：
     - 自动剔除空格、短横线 `-`、括号；
     - 若为纯 11 位且 `1[3-9]\d{9}` → 自动补 `+86`（如 `13800138000` → `+8613800138000`）；
     - 若传入 `country_code` 为 `+852` / `+853` 且号码为 8 位数字 → 自动拼成 `+852...` / `+853...`；
     - 若已以 `+` 开头且符合 `/^\+[1-9]\d{6,14}$/` → 原样保留；
     - 在密码登录中，若既不是手机号也不是 `+` 开头，则按 `username` 身份（`parent` / `vip` / `admin` / `reviewer`）查找！
  2. **新增手机号注册接口 `POST /api/v1/auth/register`**：
     - 请求体：`{phone: str, country_code: str = "+86", password: str, otp_code: str = "123456", school_id: str = "sz_pilot", display_name: str = ""}`；
     - 校验逻辑：
       - 号码标准化后若不合法 → `400 INVALID_PHONE_FORMAT`；
       - 密码长度 `< 6` → `400 PASSWORD_TOO_SHORT`；
       - `SMS_BACKEND == "dev"` 时校验 `otp_code in {"123456", "000000"}`（若未传或传对均放行体验注册，传错其他码报 `400 INVALID_OTP`）；
       - 若该手机号已注册且已有 `password_hash` → 返回 `409 PHONE_ALREADY_REGISTERED`（提示可直接用密码登录）；若该手机号此前仅验证码登录过、尚未设密码 → 允许补设密码并激活返回！
     - 成功动作：在 `users` 创建记录（`role="parent"`, `school_id=req.school_id`），写入 `user_identities(provider="password_hash")`，幂等发放首月 `1200s`（20 分钟）额度，直接签发 `access_token` 返回 `{access_token, user_id, role, school_id, needs_consent: true, balance_seconds: 1200}`！
  3. **让 `sms/send`、`sms/verify`、`password/login` 全部走 `normalize_phone_or_account()`**，彻底消灭因未填 `+86` 导致的报错。

#### T1.3 解除家长端/管理后台外层 Caddy Basic Auth 弹窗（仅对 `/minna*` 测试页保留）
- **涉及文件**：`deploy/call-minna.caddy`（并在部署时同步更新腾讯云 `/etc/caddy/Caddyfile` 中 `call-minna.hehaizhao.site` 站点块，先 `caddy validate` 再 `reload`）
- **具体要求**：
  - 移除站点根级别的全局 `import /etc/caddy/minna-auth.caddy`；
  - 改为仅对 `@vendor_test path /minna /minna/*` 启用 `import /etc/caddy/minna-auth.caddy`（保护无 JWT 的厂商裸测页），而让 `/`、`/login`、`/consent`、`/parent/*`、`/admin/*`、`/business-api/*` 直接无阻碍进入 Vue 应用自身的 JWT 登录页！

#### T1.4 扩充真实可播/可下的预置内容库（开箱不空洞）
- **涉及文件**：
  - `minna-core/minna/domains/catalog/service.py`
  - `minna-core/scripts/seed_rich_media.py`（新增幂等脚本：自动在本地与服务器存储目录生成/拷贝真实可流式播放的轻量 H.264 MP4、温暖合成/示例 MP3 音频、以及带完整中文排版的 4 份真实可打印 PDF 工具卡！）
- **预置内容清单（全部必须绑定真实存在的本地文件，点开 100% HTTP 200/206 可播可下载，绝不 404）**：
  1. **育儿视频库（8 大分类 × 每类 2 条 = 共 16 条精选课程）**：涵盖情绪崩溃陪护、早起拖拉、ADHD 作业专注、谱系日常过渡、电子产品收放规矩、二胎手足连心、校园社交支持、青春期沟通边界。
  2. **「给疲惫的你」放松音频（4 条）**：
     - 《睡前三分钟：放下今天的自责》
     - 《不小心朝孩子发火后，如何温和修复》
     - 《早高峰出门前的一分钟深呼吸》
     - 《给疲惫家长的肯定练习：你已经做得够好了》
  3. **「实用工具箱」（4 套完整工具，每套含演示 MP4 + 真实精美中文 A4 可打印 PDF）**：
     - 《早晚日常视觉时间表（可打印贴墙版）》
     - 《家庭情绪温度计与冷静角指南》
     - 《电子屏幕温和约定卡（亲子共签版）》
     - 《具体夸奖（Praise）每日练习速查卡》

---

### 轨 2：派给 `2: worker-fe`（三合一登录注册页 + 一键填入默认号 + 全场景对话输入引导芯片）

#### T2.1 重塑家长登录注册页 `LoginPage.vue` 与管理后台登录页 `AdminLoginPage.vue`
- **涉及文件**：
  - `cv-engine/frontend/src/pages/parent/LoginPage.vue`
  - `cv-engine/frontend/src/pages/admin/AdminLoginPage.vue`
  - `cv-engine/frontend/src/services/parentAuth.ts`（新增 `registerParentAccount()`）
  - `cv-engine/frontend/src/i18n/messages.ts`（补齐中/繁/英词条）
- **具体交互要求**：
  1. **`LoginPage.vue` 升级为清晰的 3-Tab 结构（默认激活「密码登录」Tab）**：
     - **Tab 1 · 密码登录（默认）**：
       - 账号框支持输入 **11 位内地手机号 / 8 位港澳手机号 / 完整 `+86...` / 体验账号名（`parent`、`vip`）**（去掉死板的纯 `+` 正则拦截！）；
       - 密码框带「显示/隐藏」切换；
       - 底部贴心提示：`还没有账号？点此用手机号 10 秒注册`（一键切到 Tab 2）。
     - **Tab 2 · 手机号注册（新增！）**：
       - **区号下拉选择 + 手机号组合框**：左侧下拉支持 `+86 中国内地`（默认）、`+852 中国香港`、`+853 中国澳门`，右侧输入纯数字手机号（自动去空格与 `-`，实时校验内地 11 位 / 港澳 8 位）；
       - **所属校区选择**：`深圳试点校区（sz_pilot）` / `澳门试点校区（mo_pilot）`；
       - **设置登录密码**（≥6 位）+ **确认密码**（不一致实时提示）；
       - **短信验证码框**：在试点 `dev` 模式下，输入框旁清晰展示温和提示徽章 `试点体验验证码：123456`（并支持点「一键填入验证码」）；
       - 点击 **「立即注册并领取 20 分钟面对面额度」** → 调用 `POST /api/v1/auth/register` → 成功后自动跳转 `/consent` 勾选同意书并进入 `/parent` 首页！
     - **Tab 3 · 验证码免密登录**：
       - 同样配备 `+86 / +852 / +853` 区号下拉框 + 试点验证码 `123456` 提示。
  2. **新增「体验账号一键填入」快捷条（放在登录卡片底部，干净雅致）**：
     - `LoginPage.vue` 底部提供两个胶囊按钮：
       - **「一键填入：新家长体验号（parent）」** → 自动切到密码 Tab，填入 `parent` / `Minna2026!`，用户点登录（或直接一键登录）秒进！
       - **「一键填入：回访老家长号（vip · 含历史计划）」** → 自动填入 `vip` / `Minna2026!`！
       - 右下角附小字入口：`运营与审核人员入口 →`（跳转 `/admin/login`）。
     - `AdminLoginPage.vue` 底部同样提供两个胶囊按钮：
       - **「一键填入：运营上传号（admin）」**（自动填 `admin` / `MinnaAdmin2026!`）
       - **「一键填入：独立审核号（reviewer）」**（自动填 `reviewer` / `MinnaReview2026!`）

#### T2.2 对话「输入情况」全场景预设引导与防呆兜底
- **涉及文件**：
  - `cv-engine/frontend/src/constants/parentPromptPresets.ts`（新增统一三语预设情景库）
  - `cv-engine/frontend/src/pages/parent/TextChatPage.vue`（`/parent/chat`）
  - `cv-engine/frontend/src/pages/parent/VoiceSessionPage.vue`（`/parent/voice`）
  - `cv-engine/frontend/src/pages/parent/CallPrepPage.vue`（`/parent/call-prep`）
- **具体要求**：
  1. **内置 8 大高频育儿困扰「点一下就能问」情景卡片/气泡**（支持中/繁/英）：
     - 「早上叫起床磨蹭发脾气」→ *「孩子每天早上赖床磨蹭，一催就哭闹发脾气，我该怎么陪他顺利出门？」*
     - 「写作业坐不住分心」→ *「孩子一写作业就东张西望、五分钟喝一次水，怎么帮他建立专注习惯？」*
     - 「收手机平板大哭摔东西」→ *「一到约定时间收平板孩子就大喊大叫，怎么温和而坚定地守住规矩？」*
     - 「公共场合躺地哭闹」→ *「孩子需求没被满足就当众哭闹，我当下第一步应该先做什么？」*
     - 「二胎手足争抢嫉妒」→ *「老大总觉得我们偏心弟弟妹妹，经常故意抢玩具，怎么跟老大连心？」*
     - 「在学校害羞被孤立」→ *「孩子回来说在学校没朋友、被抢东西也不敢说，怎么帮他练习社交？」*
     - 「青春期关门顶嘴」→ *「孩子进青春期后一回家就锁门，说两句就嫌烦顶嘴，怎么打开话匣子？」*
     - 「吼完孩子后悔自责」→ *「今天没忍住朝孩子发了大火，现在特别内疚，怎么跟孩子修复关系？」*
  2. **各页面输入联动方式**：
     - **`TextChatPage.vue`（文字聊）**：空会话时居中展示 8 个情景卡，点击卡片可直接填入底部输入框并聚焦（同时旁附「直接发送」小图标）；已有对话后折叠为输入框上方的横向可滚动「换个话题试试」胶囊条；
     - **`VoiceSessionPage.vue`（免费语音聊）**：除语音麦克风按钮和打字框外，提供「不知道怎么开口？点选一个常见困扰直接问周博士」横向胶囊条，点选即发送并由 MiniMax 周博士克隆音色语音回答！
     - **`CallPrepPage.vue`（面对面数字人准备页）**：增加可选的「今天最想聊哪件事？（可不选，接通后自由开口）」情景标签，选中后写入 `sessionStorage`，进入 `SessionPage` 时在顶部/侧栏温柔提示家长刚才选中的话题。
  3. **输入异常与边界状态全兜底**：
     - 空字符串/纯空格禁止提交并温和提示；
     - 输入框显示实时字数（`0 / 500`），超过 500 字给出友好提示而不静默报错；
     - 语音录音 `< 0.8s` 误触松手时提示「刚刚录音太短啦，可以再按一下慢慢说，或直接点上方常见问题」；
     - AI 正在生成回答时锁定重复提交，展示「Dr Minna 正在思考…」柔和呼吸态。

---

## 三、自动化验收门禁与飞书文档输出

1. **新增 Playwright E2E `cv-engine/frontend/e2e/wave8b-auth-and-presets.spec.ts`**：
   - 验证一键填入 `parent / Minna2026!` 与 `vip / Minna2026!` 均直达 `/parent`（且 `vip` 在 `/parent/plan` 可见预置行动计划与历史报告）；
   - 验证「手机号注册」Tab：选择 `+86` 输入随机 11 位手机号（不带 `+86`）+ 设置密码 + `123456` → 注册成功 → 同意免责声明 → 进入 `/parent` 显示 `20 分钟` 额度 → 退出后用刚注册的纯 11 位手机号 + 密码再次登录成功；
   - 验证 `/admin/login` 一键填入 `admin` 与 `reviewer` 均可登录；
   - 验证 `/parent/chat` 与 `/parent/voice` 点击预设问题气泡能正常发起真实问答，首页 8 大分类共 16 条视频、4 条放松音频、4 套工具箱 PDF 全部非空且签名链接返回 200/206；
   - 截取新版登录注册页与预设输入页高清图落盘：`docs/reports/screenshots/w8b_login_register.png`、`docs/reports/screenshots/w8b_chat_presets.png`。
2. **线上实测无 Basic Auth 拦路**：`curl -I https://call-minna.hehaizhao.site/login` 直接返回 `200 OK`（不再返回 `401 WWW-Authenticate`），而 `curl -I https://call-minna.hehaizhao.site/minna/baidu` 仍受 Basic Auth 保护返回 `401`。
3. **飞书汇报必含表格**：在写入 `https://zhihui-ai.feishu.cn/wiki/L9vDwRFkOikj31kVe1IcgpK5nwf?from=from_parent_docx` 的报告最醒目位置，贴出 **「4 组默认体验与管理账号密码速查表」+「新手机号注册体验步骤」+ 新版登录注册/上传中心/预设提问截图**！
