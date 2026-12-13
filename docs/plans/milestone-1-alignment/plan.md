# Plan: 里程碑一对齐——账号入口加固（邀请码 + 密码）、合同缺口补齐、界面统一、仓库整理

Status: accepted（修订 3；提出人 2026-12-13 确认开工，代码交由无头服务器上的 Agent 无人值守执行）· Date: 2026-12-13
Reviewed by: 提出人 2026-12-13 决定现阶段（测试阶段、未上线）免做技术负责人会签 · Accepted by: 提出人 2026-12-13 确认开工（全部待答项已答复，见第 6 节；给执行者的规则见同目录 `handoff-prompt.md`）

方案依据：
- Spec：`intent/milestone-1-alignment/spec.md@working-tree`（draft，待提出人签核；5 条线 47 条必做、4 条建议）
- Intent：`intent/milestone-1-alignment/intent.md@working-tree`（提出人 2026-12-13 accepted，六个决定）
- 流程：`intent/milestone-1-alignment/flow.md@working-tree`（draft-4；旅程 J-ACC-01、J-ACC-02，节点 N1–N8、S1–S2，分支 B1–B16）
- 代码基线：`main@d9aba61`

---

## 先读这里

**提出人 2026-12-13 已把全部待答项答完并确认开工（修订 3），计划里没有未决事项。** 代码在无头服务器上由 Agent 无人值守执行，给它的提示词在同目录的 `handoff-prompt.md`；WP8 上线切换不在无人值守的范围内。 修订 2 之前有三件事没定：Spec 本身还是草稿；读代码发现一批 spec 没写的缺口（最重的是两条登录旁路，合起来能接管管理员账号；其次是线上已有的默认账号不会因为关开关而失效、家长提交的删除申请会被立即执行）；底部导航放哪几项这类界面决定 spec 没写。这三类事在第 5、6 节逐条列出；裁决结果见第 6 节开头。

**这份计划读过两轮。** 第一轮是我自己读。第二轮（修订 2）派了六个只读子 Agent 分块重读（前端页面、后端合同缺口、仓库文档与门禁、部署运维、测试夹具与端到端、前端死代码引用图），每个除了通读，还要逐条核对计划里属于它范围的陈述；它们的结论我又逐条对过代码。修订 2 据此改掉了第一版十多处写错的地方（其中两处是会清空数据库的验收命令，一处是照做会打挂测试的步骤顺序），补了漏掉的文件和约束。「文件:行号」用只读脚本逐条重对了一遍。

**哪些能先动、哪些要等：**

| 工作包 | 对应要求 | 现在的状态 | 卡在哪 |
|---|---|---|---|
| WP0 仓库整理 | K1–K10 | 可锁定 | Q-13、Q-22 已定：日志移出仓库归档，WebRTC 直连文件删 |
| WP1 设计变量与字体 | U1、U2 | 可锁定 | — |
| WP2 账号包 | A1–A11、U3 | 可锁定 | Q-20、Q-21 已定：两条旁路下线，上线时停用默认密码账号。线上自检脚本一起改；线上现状只卡「上线」，不卡写代码 |
| WP3a 内容审核、WP3c 后台字体 | C1、C2、U7 | 可锁定 | Q-16 已定：超管可以自审，标记「自审」 |
| WP3b 文章 | C3、C4 | 条件 | Q-3 文章形式 |
| WP4 同意页、通话前说明、通话页 | U5、U6 | 可锁定 | Q-14 已定：去掉「话题选择」 |
| WP4 首页 | U4 | 可锁定 | Q-10 已定：首页、语音、文字、我的计划 |
| WP5 设备检查、字幕开关、引用 | P1、P2、S4 | 可锁定 | Q-15 已定：恢复引用展示，同步改 10 条端到端断言 |
| WP6 记忆开关、删除导出申请、学校汇总、索引 | P3、P4、P11、P13 | 可锁定 | G-13、G-18 的做法已获同意，已回写 Spec |
| WP6 前后测、试点配置、风险分级、遮蔽、评估数据、值守手册 | P5、P6、P7、P9、P10、P12 | 条件 | Q-4 到 Q-8 |
| WP7 同意书 | A12 | 已落地（推荐措辞） | Q-2 最终文本未到：已按 A12 方向落地并升版本，文案提为常量，文本到手只改字符串（见第 7 节回填） |
| WP8 上线切换 | — | 可锁定 | Q-21、Q-19 已定；Q-1（上服务器看现状）提出人已授权，留到切换前做；Q-9 按推荐执行 |

**读这三份文件的结论：**

1. 方向和范围没有问题。六个决定前后一致，flow.md 的两条旅程和 spec 的 A 组要求对得上（B13「第六次失败」和 A4「第 6 次返回 429」是同一件事）。
2. spec 里我逐条对过代码的结论都站得住，行号也准（漏洞位置、固定验证码默认开、四个默认账号和写死的密码、密码 6 位、无失败计数、上传即发布、夹具传角色、安全测试不在默认命令里、红线脚本只有 5 条、硬编码颜色 1452 处）。
3. spec 标了「未复核」的结论我全部复核了，数字都对得上（见 4.3 节）。
4. spec 漏了两条登录旁路（G-1），不堵的话邀请码等于没设。这是本次评审最重要的发现。
5. flow.md 还把 D3（密码规则）画成待决策，spec 里已经定了（决定 c）；J-ACC-02 的 D1 仍是待决策。两处要同步。
6. 第一版有两处会误导实现，修订 2 已经改掉：验收命令里有两条不带数据库地址，在有默认库的机器上跑会清空业务表；账号包的步骤顺序会让「去掉顺手创建默认账号」打挂至少 10 个测试。
7. G-1 的接管链已在本机临时库上实测复现（4.4 节），不再是读代码推出的。

---

## 1. Baseline and upstream anchors

| 锚点 | 修订/基线 | 确认依据 | 执行依赖或集成条件 |
|---|---|---|---|
| 当前代码 | `main@d9aba61`（提交时间 2026-12-12 08:57 -0800） | 代码基线是 `d9aba61`；计划、Spec 等文档已在 `64a5173` 入库并推送到 `origin/main` | 编码在无头服务器上由 goal-autopilot 管理，每个功能测试全绿后快进合并并推送到 `main`（提出人 2026-12-13 定）。部署脚本要求工作区干净（`deploy/deploy_tencent_full.sh:175–177`），部署前要先拉取并提交 |
| Spec | `intent/milestone-1-alignment/spec.md`，未入库，draft | 提出人 2026-12-13 答复了全部待答项（修订 3） | 第 5 节缺口已回写 Spec；提出人已确认开工 |
| Intent | `intent/milestone-1-alignment/intent.md`，未入库，accepted | 提出人 2026-12-13 回复「可以」 | — |
| 流程 | `intent/milestone-1-alignment/flow.md`，未入库，draft-5 | D1、D2、D3 都已定 | `product-flow.html` 没有重新渲染，图上 D1、D3 的文案还是旧的 |
| 上游任务 | 无 | 本计划不消费任何其他任务的产物 | — |
| 测试基线 | `pytest tests` 共 733 个：728 过、5 跳过、约 8 分钟（Intent 附录 A，本机 PostgreSQL 14）。按目录分：`tests/domains` 加 `tests/integration` 636 个，`tests/security` 78 个，`tests/scripts` 19 个 | 本次没有重跑；733 是按目录数出来的 | 回归验收以 733 为准，数量只增不减。现在的默认测试命令只跑到其中 636 个 |

没有 `upstream-expected` 的路径。下面文件表里的 `existing` 都在 `d9aba61` 上打开核对过；「文件:行号」在修订 2 里用只读脚本逐条重对了一遍，对不上的已经订正。

---

## 2. 工作顺序（总览）

按 Intent 的「先堵风险，再做有截止日的，最后做不赶时间的」，并对照 Leader 的截止日切成四个可独立上线的发布片。

```
WP0 仓库整理 ─────────┐（独立，随时可并行）
WP1 设计变量与字体 ──┐│
                    ▼▼
        WP2 账号包（单独一个版本上线，最优先）
                    │
      ┌─────────────┼──────────────┐
      ▼             ▼              ▼
WP3a 内容审核   WP3b 文章      WP3c 后台字体      ← 12-18 档
      │
      ▼
WP4 家长端重点页（同意页、首页、通话前说明、通话页）
      │
      ▼
WP5 设备检查、字幕开关、引用                        ← 12-24 档
      │
      ▼
WP6 12-24 到 12-31 档的合同缺口                      ← 12-31 档
      │
WP7 同意书（文本到手后任意时点，建议赶在试点开放前）
      ▼
WP8 上线切换演练 → 正式切换
```

**最险的一步是 WP2 的上线切换**，不是写代码。部署这个版本后，固定验证码在正式环境失效，没有密码的老账号登不进去，要等有人跑过「创建首个管理员」脚本、运营给老账号重置了密码才恢复。反过来还有一件事：关掉「自动创建默认账号」并不会让线上已经建好的默认账号失效（12-02 的线上自检还在用它们登录，见 `docs/07:281`），切换清单里必须多一步「停用还在用默认密码的账号」，否则等于没改。所以 WP8 单独成包，带预发演练。

---

## 3. 文件清单（Files that change）

文件名带「建议」的，实现者可以在同一需求内调整，调了就回填本计划。路径都相对仓库根目录。

### WP0 仓库整理（K1–K10）

| 状态 | 文件 | 动作 | 为什么 | 执行前核对 |
|---|---|---|---|---|
| existing | `minna-core/scripts/run_domain_tests.sh` | 修改 | `all` 现在只跑 `tests/domains` 和 `tests/integration`（36–41 行，共 636 个用例），要加进 `tests/security` 和 `tests/scripts`，并加一个只跑账号包的 `accounts` 目标；`brain` 目标列了 8 个文件，`tests/domains` 下实际有 10 个 `test_brain_*.py`；脚本开头自己导出 `PYTHONPATH` 和测试库地址，是唯一不靠调用者记环境的跑法 | 数一遍 `test_brain_*.py` |
| existing | `minna-core/scripts/verify_stage.sh` | 修改 | 红线 7（116–124 行）在找已删除的 `cv-engine/inference/plugins/tts/minimax_tts_plugin.py`，还在 `cyberverse.yaml` 里找已经搬走的音色配置。实际做法（WP0.1 回填，见 findings F-1）：改扫 `handlers.go:136` 的音色常量 `voiceCloneCN` 和 `cv-engine/voice-agent/minimax_tts.py` 的 `VOICE_CN`/`VOICE_YUE`/语速默认 `1.0`——handlers.go 里没有语速常量，语速定版值在 voice-agent。另外四处：L2（71、127 行）调 pytest 不带数据库地址，在有 `postgres` 角色的机器上会清空默认库 `minna_dev`；「Brain 日志零原文」审计（79 行）找的 `_log_latency({` 已经不存在，永远通过；L2 没跑安全测试；红线 8 会被 `docs/reports/wave14_openviking_leader_report.html` 里的 base64 图片数据误报（那一串 93 位，真实密钥编号是 36 位） | `handlers.go` 里两个常量的名字和行号；`test_phase3_cleanup_baseline.py:68–74` 已经在测它们 |
| existing | `scripts/check_all.sh` | 修改 | 没跑 `tests/security`；没带 `MINNA_DATABASE_URL` 时把业务测试标成「跳过」并照样返回成功（74–86 行），看着是绿的；预检红线脚本只在设了 `MINNA_PREFLIGHT_ENV_FILE` 时才跑 | — |
| existing | `minna-core/tests/scripts/test_phase3_cleanup_baseline.py`、`test_release_scripts.py`、`test_phase2_release_checks.py` | 修改 | 它们断言体检脚本和红线脚本的内容，脚本改了要跟着改；`test_phase2_release_checks.py:50` 写死了 `PASS 5 / FAIL 0`，红线加第 6 条必破 | 打开看各自断言了什么。已看过：三份里没有永远为真的断言 |
| existing | `AGENTS.md`、`README.md`、`HANDOFF.md`、`docs/README.md`、`specs/00_认知地图与执行总纲.md` | 修改 / 移动 | 五套入口说法（K1、K2）。搬动 `HANDOFF.md`、`specs/00` 会新增 8 条断链，要和 K7 在同一个提交里改 | — |
| existing | `docs/13_项目目录与文件功能地图.md`、`docs/07_验收对照表.md`、`docs/08_部署与测试入口.md` | 修改 | 文件地图按实际重写；验收对照表登记本轮新待验收项；启动说明改对（K4） | — |
| existing | `specs/16`、`17`、`18` 三份规格，以及另外二十来个含本机绝对路径的入库 Markdown | 修改 | 本机绝对路径改成仓库相对路径（K7）。入库的 Markdown 里共 24 个文件、118 行（`docs/reports` 54 行、`specs` 29 行、`intent` 20 行、`docs/plans` 7 行等）。另有 2 处 spec 没列的断链：`cv-engine/AGENTS.md:3`、`cv-engine/claude.md:3` 引用的 `AGENTS.local.md` 不存在 | 全库 grep 家目录前缀，数出 24 文件 118 行 |
| existing | `.gitignore` | 修改 | 加上体检报告等检查产物的忽略规则（K8） | — |
| existing | `.pipeline/` 下 10 个 `.log`、根目录 `OVERNIGHT_REPORT.md` | 取消跟踪 / 移动 | 日志不该入库；报告归到 `docs/reports/`（K8）。但这些日志被 `docs/07` 和 OpenViking 调优计划当作证据引用，直接删掉会让那两份文档的说法失去出处，去留见 Q-13 | `git ls-files .pipeline`；`git grep -n '\.pipeline' -- docs specs intent` |
| existing | `cv-engine/claude.md` | 改成软链 | 和 `cv-engine/AGENTS.md` 只差第 63 行（K9）。根目录已有先例：`CLAUDE.md -> AGENTS.md`，git 记录为 120000 | — |
| existing | 前端 19 个不可达文件（清单见 3.1） | 删除 | 没有任何可达文件引用（K5） | 删之前重跑引用图脚本（命令见第 9 节） |
| existing | `cv-engine/frontend/public/liukanshan/` 7 张图（7.6MB）、`public/icons.svg` | 删除 | 全仓零引用（K5）。`icons.svg` 是上游模板留下的图标雪碧图，前端代码里没有任何引用 | `git grep liukanshan`、`git grep icons.svg` 结果都为空 |
| existing | `cv-engine/frontend/src/i18n/messages.ts` | 修改 | 删掉上面 19 个文件后，文案文件里会留下孤儿词条：9 个整组命名空间（每种语言 176 个 key，三种语言都要删），加上活命名空间里只被待删文件用的 23 个 key。`locale` 组不能整组删（`locale.switchLabel` 还在用）；`CitationPill.vue` 专用的 6 个 key 要留 | 删之前用两种方法各数一遍孤儿 key |
| existing | `cv-engine/frontend/package.json`、`package-lock.json`、`src/main.ts` | 修改（建议） | 依赖 `@anam-ai/js-sdk` 全仓零使用；删掉两个状态仓库后 `pinia` 只剩 `main.ts:9` 的一次空注册 | 删依赖会改锁文件，单独一个提交 |
| existing | `intent/openviking-integration/repo-capabilities.json`、`specs/16_Wave10_六大模块全面重塑与零Mock端到端真校验.md`、`docs/diagrams/arch-20261209/数字人-架构-正文.md` | 修改 | 这三份还把待删的组件登记成在用：`repo-capabilities.json:50–110` 登记了 12 个；`specs/16` 第 87 行和架构正文第 409 行写着 WebRTC 直连还在通话页用，迁移提交 3201690（2026-12-10）之后已经不用了 | — |
| new-by-this-task | `docs/00_项目现状与入口.md` | 新增 | 唯一的现状入口文档（K1） | — |
| new-by-this-task | `docs/history/` | 新增目录 | 放被取代的文档，每份开头一行写被谁取代（K2） | — |
| new-by-this-task | `scripts/check_docs_index.py`、`minna-core/tests/scripts/test_docs_index.py` | 新增 | 索引覆盖和断链校验，进测试门禁（K3） | — |

**不动的（K10）：** 目录结构；`cv-engine/server/internal/agenttask/`、`rag/`、`recording/`；`cv-engine` 上游遗留；`frontend-prototype/`；`archive/`；`minna_log.py`；`cv-engine/frontend/src/components/parent/CitationPill.vue`（WP5 要重新接上）。

#### 3.1 前端不可达文件清单（我从 `src/main.ts` 建引用图得到的，基线 `d9aba61`）

共 20 个文件 6746 行。去掉要保留的 `CitationPill.vue`，实际删 19 个，6479 行。

`src/components/` 下 12 个：`AppHeader.vue`(113)、`AvatarUpload.vue`(984)、`CharacterCard.vue`(111)、`ChatPanel.vue`(363)、`ControlBar.vue`(74)、`CvSelect.vue`(147)、`KnowledgeSourceManager.vue`(521)、`LanguageSwitcher.vue`(124，只被 `AppHeader` 引用)、`SetupBanner.vue`(41)、`TaskProgressCard.vue`(473，只被 `ChatPanel` 引用)、`VideoPlayer.vue`(259)、`VoiceWaveform.vue`(119)。

连带 7 个：`src/composables/useWebRTC.ts`(1039)、`useDirectWebRTC.ts`(1518)、`useVisualInput.ts`(263)；`src/stores/characters.ts`(50)、`settings.ts`(42)；`src/utils/launchModePreference.ts`(14)、`src/utils/voice.ts`(224，只被 `CharacterCard` 引用——spec 的清单漏了这一个)。

和 spec 的差别：spec 写「顶层 10 个组件约 3100 行」，我数出来是 12 个共 3329 行。不影响范围，但说明删除要按脚本结果执行，不要照固定清单删。

第二轮换了另一种方法（直接扫路径字面量重建入边，164 条边一一对应）独立重算，不可达集合完全相同，没有「其实可达」的文件。删 19 个不产生连带，一遍删完即可，也不会让类型检查报「找不到模块」。其中 `useWebRTC.ts` 和 `useDirectWebRTC.ts` 合计 2557 行，占删除量的四成：代码上确定不可达（迁移提交 3201690 把通话页换成了 `useLiveKitVoice`），git 历史里随时能找回；删之前在 Q-22 确认。

### WP1 设计变量与字体（U1、U2）

| 状态 | 文件 | 动作 | 为什么 | 执行前核对 |
|---|---|---|---|---|
| new-by-this-task | `cv-engine/frontend/src/styles/tokens.css` | 新增 | 暖绿主题的色板、字体、圆角、间距、阴影。取值用 Intent 附录 C：主按钮 `#2b5c2e`、标题 `#2c5026`、正文 `#213f22`、次要文字 `#556b50`、页面底色 `#f5ede0`、卡片 `#fffcf8`、浅底面板 `#f9eede`、边框 `#c8ceba`、紧急 `#9b4a3c` | — |
| existing | `cv-engine/frontend/src/style.css` | 修改 | 现有变量只有上游留下的 `--color-cv-*` 和 `--color-cyber-*`（6–36 行，深色和霓虹两套），没有暖绿；引入 `tokens.css` | — |
| existing | 含硬编码颜色的 35 个 `.vue` / `.css` 文件（共 1452 处） | 修改 | 全站改用变量。先改 5 个重点页和后台外壳，其余页面在 WP4 之后统一扫一遍 | 列文件：`grep -rlE '#[0-9a-fA-F]{3,8}\b' --include='*.vue' --include='*.css' cv-engine/frontend/src` |
| existing | `cv-engine/frontend/src/main.ts` | 修改 | 引入 `tokens.css` | — |

字体的落点（U2）：`style.css:46` 的 Inter、`:58` 的衬线、`:64/80/181` 的等宽；`components/admin/AdminLayout.vue:150` 后台整体是衬线；等宽还散落在 `ParentHeader.vue:540`、`AlertsPage.vue:341/368`、`UsersPage.vue:505`、`AdminLayout.vue:282/349`。规则：标题衬线，正文和表格无衬线，等宽只留给计时数字。

### WP2 账号包（A1–A11、U3；S1 建议一并做）

后端：

| 状态 | 文件 | 动作 | 为什么 | 执行前核对 |
|---|---|---|---|---|
| existing | `minna-core/minna/domains/auth_consent/router.py` | 修改 | `PhoneLoginRequest`（29–33 行）带 `role`、`school_id` 和默认验证码；`RegisterRequest`（36–44 行）不带 `role`，但带 `school_id` 和默认验证码；注册入参改成 `phone`、`invite_code`、`password`；`/auth/wechat/callback`（257–278 行）和 `/auth/merge-phone`（281–299 行）下线，返回 404（提出人已定）；同意书文案在 302–350 行（WP7 用） | — |
| existing | `minna-core/minna/domains/auth_consent/service.py` | 修改 | `login_with_phone`（320–370 行）按请求里的角色建号、已存在的账号原样返回；`verify_otp_code`（188–195 行）读固定验证码开关；开关函数 `fixed_otp_enabled`（149–154 行）默认开；`merge_phone_identity`（424–487 行）随接口下线（G-1，已实测复现） | — |
| existing | `minna-core/minna/domains/admin_users/service.py` | 修改 | `hash_password`（105–111 行）6 位规则；`verify_password`（114–119 行）会因长度不足抛错；`authenticate_password`（395–430 行）无失败计数、还会顺手播种默认账号（402 行）；`list_users`（433–467 行）里也有一次顺手播种（441 行）；`ensure_default_accounts`（122–149 行）只补缺失的账号，不会让已有的失效；`register_phone_account`（563–614 行）有「老账号补设密码」的分支；`default_accounts_enabled`（36–37 行）默认开；`list_users`（433–467 行）返回完整手机号（S1） | — |
| existing | `minna-core/minna/domains/admin_users/router.py` | 修改 | 新增 `/api/v1/admin/invites` 三个接口；`/admin/users`（89–103 行）允许审核员看到完整手机号（S1）；重置密码后清掉失败计数。重置密码的弹窗（`UsersPage.vue:95`）现在预填公开的默认密码、也不校验长度，要一起改 | — |
| existing | `minna-core/minna/api/app.py` | 修改 | 启动时播种默认账号（110–126 行）要受生产判断约束。注意关掉它不会让库里已有的默认账号失效（G-10） | — |
| existing | `minna-core/minna/shared/security.py` | 沿用 | `is_production_env()`（27–28 行）已经是生产环境判断，直接复用 | — |
| existing | `minna-core/minna/db/models.py` | 修改 | 新增 `SchoolInvite`；`User` 加 `invite_id` | — |
| new-by-this-task | `minna-core/minna/shared/login_throttle.py` | 新增 | 进程内的失败计数（A4） | — |
| new-by-this-task | `minna-core/alembic/versions/20261213_0005_accounts_invites.py`（名字建议） | 新增 | `school_invites` 表、`users.invite_id`，向下接 `0004_memory_commit` | — |
| new-by-this-task | `minna-core/scripts/bootstrap_staff.py` | 新增 | 从环境变量创建首个运营和首个审核员，幂等，密码不打印（A3） | — |
| existing | `deploy/minna-api.service` | 只改注释 | 说明 `/etc/minna/env` 里新增的三个变量，以及 `MINNA_ENV=production` 必须在这个文件里（仓库里没有任何地方设置它，见 G-12） | 不改启动命令 |
| existing | `scripts/preflight_redlines.sh` | 修改 | 新增一条红线：固定验证码开关必须关（A11）；RL-4（104–112 行）只认 `false`、`0`、`no`，而代码还认 `off`，两边对齐；红线 8 的密钥检查要排除 base64 图片数据；这个脚本现在不在部署流程里，要不要变成部署门禁见 G-24 | — |
| existing | `scripts/e2e_prod_verify.py` | 修改 | 线上自检。默认账号表在 58–63 行，239–253、290–291 行用用户名和写死的密码登录。账号包上线后它必然失败，而上线后的验证靠它 | 不在文档里抄写脚本里的真实密码 |
| existing | `docs/21_真机与腾讯云上线验收指南.md` | 修改 | 105、108、116、118 行的验收步骤依赖固定验证码 `123456` 和默认管理员账号 | — |
| existing | 会调登录接口的 5 个开发脚本 | 修改 | `minna-core/scripts/load_test_50_parents.py:367–368`（登录时直接传管理员角色）、`minna-core/scripts/seed_rich_media.py:1053、1110`、`minna-core/evals/replay.py:51、141–142`、`minna-core/scripts/e2e_memory_commit_roundtrip.py`、`cv-engine/scripts/e2e_wave15_state_machine_verify.py:1045–1046`。都只在非正式环境用，改成显式建号或密码登录 | 逐个打开看它怎么登录 |
| existing | 写着默认账号或固定验证码的规格文档 | 修改 | `specs/11:25`、`specs/14:31–34、107–112` | — |

测试：

| 状态 | 文件 | 动作 | 为什么 |
|---|---|---|---|
| existing | `minna-core/tests/conftest.py` | 修改 | `login_and_consent`（107–124 行）在请求里传 `role`，改成直接写库造号（现成的先例：`test_knowledge.py:429–438` 直接插 `users` 行并登记不透明令牌），新增造运营、审核员、上传员的夹具。**测试里的默认账号现在是第一次密码登录时顺手建出来的**（`client` 夹具不带 `with`，启动流程不跑），所以这个夹具必须先于「去掉顺手播种」落地。`BUSINESS_TABLES`（27–47 行，共 20 张表）加新表，否则用例之间会串数据；`reset_postgres` 插学校时只写了 `(id, code, name)`（67 行），学校加字段后要跟着改；自动夹具 `reset_state`（76–86 行）要加一行重置登录失败计数；测试要显式运行在非正式环境下，免得谁的终端里残留 `MINNA_ENV` |
| existing | 18 个调用 `login_and_consent` 的测试文件 | 修改 | 带非家长角色的调用共 49 处，集中在 7 个文件：`test_knowledge.py`(24)、`test_media_ov_pipeline.py`(12)、`test_safety_admin.py`(6)、`tests/integration/test_e2e_ladder.py`(3)、`test_catalog_upload_all.py`(2)、`tests/security/test_injection_hardening.py`(1)、`test_idor_and_isolation.py`(1)。另有 7 处绕开夹具、按位置参数传角色，搜 `role=` 搜不到。其余 11 个文件里有 4 个要动：3 个直接用默认账号的用户名和密码登录（`test_admin_users_and_video_upload.py`、`test_auth_consent.py`、`test_identity_verify.py:166`），靠的正是登录时的顺手播种；`test_memory_isolation.py:325–326` 依赖请求里自填的学校。接口不变、不用动的 7 个：`test_brain_context_assembler.py`、`test_catalog.py`、`test_memory_commit.py`、`test_plans_reports.py`、`test_session_center.py`、`test_sessions_ledger.py`、`test_voice_ledger_hooks.py` |
| existing | `minna-core/tests/domains/test_auth_consent.py` | 修改 | 821 行里直接调登录接口的有：验证码登录 12 处、密码登录 10 处、注册 6 处、微信回调 3 处、发短信 3 处、合并手机号 2 处、改密码 2 处。和这次规则直接冲突、要改写的用例（行号是测试子 Agent 报的，动手前再核）：719 行起的注册用例断言「老账号补设密码」，要改成断言 409；762、790 行起的两个和验证码注册有关；52、217、341 行起的三个和 G-1 的两个接口有关；649–651 行有一处读 `default_store.users` 的断言，现在读不到数据，等于空测 |
| existing | 不走夹具、直接调登录或建号接口的文件 | 修改 | 第一版只列了 3 个：`test_seed_rich_media.py`、`test_phase5_session_baseline.py`、`test_brain_state_machine.py`。漏掉的：`test_admin_users_and_video_upload.py`（密码登录 5 处、设密码 1 处）、`test_catalog_upload_all.py:16`、`test_catalog.py:340、377`、`test_identity_verify.py:166`、`test_auth_consent.py` 的多处，以及 `tests/security` 里 5 处直接调验证码接口。全仓只有 `test_seed_rich_media.py:53、89` 用了带 `with` 的客户端，会触发启动播种 |
| existing | `minna-core/tests/domains/test_identity_verify.py` | 修改 | 133–192 行的三个测试类（固定验证码开关、默认账号开关、正式环境拒绝开发密钥）测的是开关的行为，生产行为变了要跟着改 |
| existing | `minna-core/tests/security/` 下 3 个文件 | 修改 | 拿管理员令牌的方式 |
| existing | `minna-core/tests/scripts/test_phase2_release_checks.py` | 修改 | 红线脚本新增检查的用例；50 行写死的 `PASS 5 / FAIL 0` 改成 6 |
| new-by-this-task | `minna-core/tests/security/test_auth_entry_hardening.py` | 新增 | A9 要求的全部回归 |
| new-by-this-task | `minna-core/tests/domains/test_invites.py` | 新增 | 邀请码的生成、停用、三种拒绝、并发核销 |
| new-by-this-task | `minna-core/tests/scripts/test_bootstrap_staff.py` | 新增 | 创建首个管理员的脚本 |

前端：

| 状态 | 文件 | 动作 | 为什么 | 执行前核对 |
|---|---|---|---|---|
| existing | `cv-engine/frontend/src/pages/parent/LoginPage.vue` | 修改 | 934 行。三个标签页（327 行起）；体验账号快捷填入和运营入口（`quickFill` 在 152 行起，模板在 561–576 行，运营入口 572–574 行），现在靠构建变量 `VITE_SHOW_DEMO_HINTS` 才能藏（32 行）；验证码：脚本段 243 行起，注册表单里的验证码框 477–490 行，验证码标签页模板 501–558 行 | — |
| existing | `cv-engine/frontend/src/pages/admin/AdminLoginPage.vue` | 修改 | 后台登录页有自己的演示开关（16 行）和两处写死的密码（130、133 行），第一版漏了 | — |
| existing | `cv-engine/frontend/src/services/parentAuth.ts` | 修改 | 注册请求体；`/auth/wechat/callback`、`/auth/merge-phone` 的封装（211、218 行）一并删除 | 页面没有调用这两个封装 |
| existing | `cv-engine/frontend/src/components/parent/ParentHeader.vue` | 修改 | 客户端密码长度校验还是 6 位（117 行） | — |
| existing | `cv-engine/frontend/src/i18n/messages.ts` | 修改 | 新文案：邀请码三种错误、锁定提示、忘记密码说明、注册页；删掉写死在文案里的验证码 `123456` 和默认管理员密码（575、1001、2404、3806 行附近） | 三种界面语言同步；删之前逐条搜 `123456` |
| existing | `cv-engine/frontend/src/services/adminKnowledge.ts:159–170` 的 `adminLogin` | 删除 | 前端源码里还留着一个带角色的验证码登录封装，全仓没有调用方。不删的话「全仓搜不到传角色登录」这条验收过不了 | `git grep -n 'adminLogin\b' -- cv-engine/frontend` |
| existing | `cv-engine/frontend/src/router/index.ts`、`src/components/admin/AdminLayout.vue` | 修改 | 加后台「邀请管理」路由和导航项（导航表现在 22–28 行） | — |
| existing | `cv-engine/frontend/src/pages/admin/UsersPage.vue`、`src/services/adminUsers.ts` | 修改 | S1 手机号默认脱敏；重置密码弹窗（`UsersPage.vue:95`）不再预填默认密码，提交前校验密码规则 | — |
| new-by-this-task | `cv-engine/frontend/src/pages/admin/InvitesPage.vue`、`src/services/adminInvites.ts` | 新增（名字建议） | 后台邀请管理页（A7） | — |
| new-by-this-task | `cv-engine/frontend/src/assets/brand/dr-minna-portrait.jpg` | 新增 | 登录页和首页头图的照片。原图在仓库外：`000-Assets/User_requirements/07_WEBSITE/replica/assets/d01-portrait-v1.jpg` | 使用许可（Q-11） |
| existing | `cv-engine/frontend/e2e/helpers.ts`、`e2e/global-setup.ts` | 修改 | `adminLoginApi`（32–43 行）靠传角色造管理员，改成启动时播种加密码登录（A10） | — |
| existing | 7 个用 `adminLoginApi` 的 spec | 修改 | `wave10-full-modules.spec.ts`、`capture_gallery.spec.ts`、`wave9-voice-and-upload.spec.ts`、`wave8-upload-center.spec.ts`、`wave11-fe-polish.spec.ts`、`10-admin.spec.ts`、`wave6.spec.ts` | — |
| existing | `cv-engine/frontend/e2e/wave6-media.spec.ts` | 修改 | 第 8 个要管理员令牌的 spec：不经 `adminLoginApi`，直接拿默认管理员密码登录（24–26 行），第一版漏了 | — |
| existing | 依赖演示功能的 4 个 spec | 修改 | `01-login.spec.ts`、`wave7.spec.ts`、`wave8b-auth-and-presets.spec.ts`、`wave6-media.spec.ts` 用的是体验账号或固定验证码，演示功能删掉后要重写或下线。端到端代码不在类型检查范围内（`tsconfig.app.json` 只包含 `src`），写错了只有跑的时候才发现 | 逐个打开确认它用了什么 |
| new-by-this-task | `cv-engine/frontend/e2e/20-register-login-journey.spec.ts` | 新增 | 按 B1 到 B16 走一遍注册登录旅程（S3） | — |

### WP3 内容审核、文章、后台字体（C1–C4、U7）

| 状态 | 文件 | 动作 | 为什么 | 执行前核对 |
|---|---|---|---|---|
| existing | `minna-core/minna/domains/catalog/service.py` | 修改 | `create_catalog_item`（482–540 行）写死 `is_published=True`（516、535 行）；`list_published_items`（313–324 行）是家长端的唯一出口，保持只认已发布；`ensure_catalog_seed`（234–261 行）的示例内容视为已发布 | — |
| existing | `minna-core/minna/domains/catalog/router.py` | 修改 | 三个上传接口（227–345 行）上传即发布；后台列表（348–372 行）只列已发布；下架（375–394 行）不变；新增审核决定接口 | — |
| existing | `minna-core/minna/domains/knowledge/router.py` | 修改 | 上传中心的「一份文件两处用」路径也会直接建内容（429、436 行），要一起进待审核 | — |
| existing | `minna-core/minna/db/models.py` | 修改 | `MediaCatalogItem`（134–153 行）没有审核状态、上传人、正文字段 | — |
| existing | `minna-core/minna/domains/knowledge/router.py:678` 的审核人不能是上传人检查 | 沿用 | 同一条规则用到内容审核：上传人员不能审自己；超管除外，见下一行 | — |
| existing | `minna-core/minna/domains/knowledge/router.py:394–417` | 参考 | 运营上传知识材料时可以「一键发布」，接口自动写一条审核人是自己的审核记录。内容审核如果照搬「审核人不能是上传人」，而上传又只留运营，试点期就没有人能发内容。提出人已定：超管可以审核自己上传的内容，记录上标记「自审」，后台能筛出来 | — |
| new-by-this-task | `minna-core/alembic/versions/20261213_0006_content_review.py`（名字建议） | 新增 | 审核字段、文章类型和正文字段、`school_id` 索引（P13 一并做） | — |
| existing | `cv-engine/frontend/src/pages/admin/KnowledgeReviewPage.vue`、`VideosPage.vue`、`UploadCenterPage.vue` | 修改 | 审核队列扩到视频、音频、工具、文章；上传后的提示从「已发布」改成「已提交审核」 | — |
| existing | `cv-engine/frontend/src/pages/parent/LibraryPage.vue`、`src/services/catalog.ts`、`src/types/index.ts` | 修改 | 文章列表和入口（C4） | — |
| new-by-this-task | `cv-engine/frontend/src/pages/parent/ArticlePage.vue`、`src/pages/admin/ArticleEditorPage.vue`（名字建议） | 新增 | 家长端阅读页、后台图文编辑（C3） | 形式待 Q-3 |
| existing | `cv-engine/frontend/src/components/admin/AdminLayout.vue` 及 8 个后台页面 | 修改 | 只统一字体和留白，不动结构（U7） | — |
| new-by-this-task | `minna-core/tests/domains/test_content_review.py` | 新增 | 待审核不可见、通过后可见、上传人员不能审自己的、超管自审会留「自审」标记、下架即不可见 | — |

### WP4 家长端重点页（U4、U5、U6）

| 状态 | 文件 | 动作 | 为什么 | 执行前核对 |
|---|---|---|---|---|
| existing | `cv-engine/frontend/src/pages/parent/HomePage.vue` | 修改 | 1069 行。按客户稿顺序重排，主区只留一个主按钮，语音和文字入口移到底部导航（四项已定：首页、语音、文字、我的计划） | — |
| existing | `cv-engine/frontend/src/pages/parent/ConsentPage.vue` | 修改 | 文案来自接口（`policy.body_zh`，25 行），版式从长文改成三张说明卡；版本号显示在 70 行，勾选在 86–88 行 | — |
| existing | `cv-engine/frontend/src/pages/parent/CallPrepPage.vue` | 修改 | 版式重排；现在只做余额和排队判断（91–92、120 行），没有设备检查；页面上的「话题快捷选择」只写不读（51 行存进浏览器存储，读取函数全仓没有调用方）。提出人已定：本里程碑去掉 | — |
| existing | `cv-engine/frontend/src/pages/parent/ParentAvatarCallPage.vue` | 修改 | 1493 行。顶部加「Dr Minna 的 AI 分身」和剩余时间（`remainingBadge` 在 176 行）；加默认关闭的字幕开关；对话列表在 478–479 行组装 | — |
| existing | `cv-engine/frontend/src/components/parent/ParentHeader.vue`、`src/router/index.ts` | 修改 | 顶部导航现在是首页、视频库、工具箱、我的计划（49–52 行）；新页面要加进 `PARENT_CATALOG_ROUTES`（179–191 行）。顶栏只留品牌和账号菜单，视频库和工具箱从首页进 | — |
| new-by-this-task | `cv-engine/frontend/src/components/parent/BottomNav.vue`（名字建议） | 新增 | 底部导航，四项：首页、语音、文字、我的计划 | — |

### WP5 设备检查、字幕开关、引用（P1、P2、S4）

| 状态 | 文件 | 动作 | 为什么 | 执行前核对 |
|---|---|---|---|---|
| existing | `cv-engine/frontend/src/pages/parent/CallPrepPage.vue` | 修改 | 加麦克风权限和联网状态检查。麦克风申请已经存在，但在进通话之后才发生（`ParentAvatarCallPage.vue:644` 调 `lk.start`，到 `useLiveKitVoice.ts:428–433` 才申请），页面也不提示被拒；`navigator.onLine` 全仓未用。做法是把已有的检测提前，不是从零写 | — |
| existing | `cv-engine/frontend/src/composables/useLiveKitVoice.ts`、`src/pages/parent/ParentAvatarCallPage.vue` | 修改 | 麦克风被拒的状态 `mic_denied` 已有（`useLiveKitVoice.ts:44`），通话页要把它显示成「去哪里开权限」的提示 | — |
| existing | `cv-engine/frontend/e2e/wave15-fe.spec.ts`、`e2e/wave14-citations.spec.ts` | 修改 | 恢复引用必须同步改：`wave15-fe.spec.ts:57–120` 的循环对 5 个页面 × 2 种窗口宽度生成 10 个常开用例，每个都断言引用胶囊数为 0（76–77 行）；`wave14-citations.spec.ts` 的界面用例默认跳过（150、207 行），但 66–140 行的 4 条纯函数用例锁着 `services/knowledge.ts` 的 6 个导出。回答正文「不提书名」的红线不变（调优计划 D-1），只在回答下方用结构化的引用卡展示 | — |
| existing | `cv-engine/frontend/e2e/` 里会经过通话前页的 spec、`playwright.config.ts` | 修改 | 端到端没有假麦克风，通话前加了设备检查后这些路径会被挡住。要给浏览器配置假音频设备，或在这些 spec 里授予麦克风权限 | 找出哪些 spec 会走到通话前页 |
| existing | `cv-engine/frontend/src/pages/parent/ParentAvatarCallPage.vue` | 修改 | 字幕开关（U6）；在 AI 回答下方渲染依据 | — |
| existing | `cv-engine/frontend/src/composables/useLiveKitVoice.ts` | 沿用 | 引用数据已经收到并挂到每一轮回答上（`turn.citations`，56、138–142、254–265 行），只是页面没渲染 | — |
| existing | `cv-engine/frontend/src/components/parent/CitationPill.vue` | 重新接上 | 267 行，现成的引用展示组件 | 核对它的数据结构和 `turn.citations` 一致 |
| existing | `cv-engine/frontend/src/pages/parent/TextChatPage.vue` | 修改 | 文字通道：业务 API 逐字节转发大脑的流（`minna-core/minna/api/app.py:232–237`），里面有带引用的 `minna_meta` 帧（`brain/app.py:1344、1380`），文字页完全没有消费（页面里搜不到 `minna_meta` 或 `citations`）。只需把引用回调接上（S4） | 实现时抓一次真实流确认字段名 |
| existing | `cv-engine/frontend/src/composables/useChat.ts` | 修改 | 第一版把它当成了文字通道，不对：它是通话页的另一条对话管道，674–675 行把不认识的消息类型（包括引用）直接丢弃。要把引用事件透传给页面 | 核对通话页两条管道各自处理哪些消息 |

### WP6 合同缺口（P3–P13）

| 状态 | 文件 | 动作 | 为什么 | 执行前核对 |
|---|---|---|---|---|
| existing | `minna-core/minna/domains/memory_commit/service.py` | 沿用 + 加接口 | 读开关（155 行）、写开关（165 行）、关闭时作废排队任务（431 行，`cancel_jobs_for_user`）都已存在，只差 HTTP 接口和家长入口（P3）。两个约束：记忆文档每个会话只读一次（缓存最长 2 小时），家长中途关掉要到下一次会话才生效；「行动计划问候」这条回访路径不受任何开关控制，要一并接上（G-18） | — |
| existing | `minna-core/minna/db/models.py` | 修改 | `DeletionRequest`（79–88 行）加申请类型和处理状态（P4）；`School`（32–38 行）加起止日期、人数上限、暂停标记（P6）；`SafetyAlert`（296–313 行）加档位（P7）；声明索引（P13） | — |
| existing | `minna-core/minna/worker/data_purge.py` | 修改 | 处理家长主动提交的删除申请（P4）。现状是后台任务每 30 秒跑一轮（`deploy/minna-worker.service:22`），见到「待处理」的申请就直接执行（`data_purge.py:88–98`）。所以新提交的申请不能落在这个状态，否则家长一点提交，半分钟内数据就没了（G-13）。现有清理也不碰账号本身、登录身份、同意记录、告警和分钟账本，删除到什么程度要 Spec 定 | 读一遍 `purge_user_rows` 清哪些表 |
| existing | `minna-core/minna/domains/safety_admin/persistence.py`、`router.py`、`service.py` | 修改 | 严重度写死成 `critical`（`persistence.py:77`）；学校汇总在 `safety_admin/router.py:475–480`、`persistence.py:434`（P7、P11）。大脑上报的调用点在 `brain/app.py:479–501`，它不等响应、失败也不记日志，`school_id` 传的是空串（G-16） | — |
| existing | `minna-core/minna/domains/sessions_ledger/router.py` | 修改 | `admit_session`（200–270 行）是发起通话的入口，试点暂停或到期的拒绝加在这里（P6）。注意排到队之后的晋升（`promote_queued_to_ready`，`sessions_ledger/persistence.py:342`）不经过这里，会话前检查要覆盖这条路径（G-19） | — |
| existing | `minna-core/minna/domains/session_center/service.py:392`、`minna-core/minna/domains/sessions_ledger/router.py:537` | 修改 | 对话原话进数据库只有这两处（前者直接构造 `ChatMessage`；后者调 `persistence.py:424` 的 `insert_message`），原话的遮蔽集中插在这两处（P9）。从对话提炼出的内容（记忆、总结、告警证据）走别的表，不在「原话」范围里，执行前列全 | `git grep -n 'ChatMessage(' -- minna-core/minna` |
| existing | `minna-core/minna/domains/knowledge/service.py:367` 的 `record_audit` | 沿用 | 导出评估数据时写审计日志（P10） | — |
| existing → new | `minna-core/minna/worker/report_gen.py:59–64` 的 `redact_pii` 挪到 `minna-core/minna/shared/privacy.py` | 新增 | 手机号、身份证号、邮箱、银行卡号的遮蔽（P9）。仓库里已经有这个遮蔽函数（生成报告时在用），第一版写成了「全仓没有」；做法是挪到共享位置、补测试、在两处入库点调用，不从零写 | — |
| new-by-this-task | `minna-core/alembic/versions/20261213_0007_pilot_requests_alerts.py`（名字建议） | 新增 | 试点、申请、档位、前后测相关字段 | — |
| new-by-this-task | `docs/22_值守手册.md` | 新增 | 告警处理流程、分级、升级联系人、常见故障（P12） | Q-6、Q-7 |
| existing | `cv-engine/frontend/src/pages/admin/AlertsPage.vue`、`SchoolsPage.vue`、`src/components/parent/ParentHeader.vue` | 修改 | 按档位排序筛选；学校汇总阈值和导出；账号菜单加记忆开关、删除和导出申请、前后测入口 | — |
| new-by-this-task（名字建议） | 后台 `PilotConfigPage.vue`、`EvalDataPage.vue`、`RequestsPage.vue`；家长端 `AccountRequestsPage.vue`；对应的 `src/services/*.ts` | 新增 | 试点配置、评估数据、申请受理（P4、P5、P6、P10） | — |
| new-by-this-task | `minna-core/tests/domains/` 下 `test_parent_requests.py`、`test_memory_setting_api.py`、`test_pilot_config.py`、`test_alert_tiers.py`、`test_school_summary_threshold.py`、`test_eval_export.py`、`test_survey_entry.py`；`tests/security/test_transcript_masking.py` | 新增 | 每条要求至少一条测试 | — |

> **实际做法（WP6.2a 第一批已落地 2026-12-13，P9＋P12，提交见 `features/wp6.2a-入库遮蔽与值守手册/report.md`）**：
> - **P9 遮蔽**：`redact_pii` 按预判挪到 `minna/shared/privacy.py`（规则集：手机号→座机→证件号→邮箱→≥7 位长数字，依次替换 `[已脱敏]`，幂等）；`report_gen.py` 改 import 时删干净了本地定义。全仓两条对话持久化入口入库前遮蔽——文字通道 `sessions_ledger/persistence.py` 的 `insert_message`、归档通道 `session_center/service.py` 的 `append_archive_message`（新调用方走这两个函数自动受保护）；接口响应仍回显原话，契约不变，P9 只约束入库。新测试 `tests/security/test_transcript_masking.py` 3 用例（文字通道／归档通道／无 PII 逐字存储）；两条通道各做一遍变异（删遮蔽行→对应用例红→还原复绿）。变异检查抓出一个真回归并当场修掉：report_gen 残存本地 `def redact_pii` 覆盖 import、引用已删常量，NameError 被兜底吞掉导致 5 个报告用例全挂——删残存定义复绿。全量 minna-core 808 过 4 跳 0 失败（基线 805＋3）。
> - **P12 值守手册**：新增 `docs/22_值守手册.md`（Q-7 文字手册）。Q-6 三档口径写入第 3 节并给出当前版本可执行的定档规则（护栏自动上报一律按「紧急」起手；手动登记的五类映射；「需留意」当前不自动产生，宁高勿低）；分级字段与置顶筛选留待 WP6.2b，落地前后流程一致。手册里的事实逐一与代码核对：面板按钮与三态文案（待认领/已认领/已归档，认领时填备注、归档闭环）、10 秒自刷、热线表与 `safety_admin/service.py` HOTLINES 一致、`show_notified_badge` 恒 False、护栏 reason_code 固定 `self_harm_or_abuse`、无 token 通道静默关闭、探活两条 curl；面板无会话链接、无手动登记按钮两处如实写明（补录走接口、技术值班代办）。升级联系表留占位不编造；三档响应时限标注为建议默认值待负责人确认。
> - **第二批（WP6.2b）已落地 2026-12-13，P7＋P6＋G-16/G-19，提交见 `features/wp6.2b-风险分级与试点配置/report.md`**：
>   - **P7 分级**：迁移 `20261213_0008_alert_tiers_pilot_config.py` 给 `safety_alerts` 加 `tier`（默认 followup＋CASE 回填，与 `persistence.tier_for` 人工镜像、docstring 注明须同步）、给 `schools` 加试点四列；写入时定档（护栏或四类人身安全码→urgent，手动 other→followup，watch 保留不自动产生）；`list_alerts` 改 `ORDER BY (tier = :urgent) DESC, created_at DESC`；前端 AlertsPage 加档位列（红/琥珀/灰 pill）与筛选 chip。变异抓出一个测试缺陷：置顶排序测试原先「先造 followup 再造 urgent」，纯时间序也能过——反转运造顺序（urgent 先造）后变异才红，测试真正锁住契约。
>   - **P6 试点配置**：`GET/PUT /api/v1/admin/schools/{school_id}/pilot`（仅 ops，整份保存，日期成对必填 end>start、cap≥1）；`admit_session` 开头过 `pilot_admission_error` 门（paused→PILOT_PAUSED / ends<today→PILOT_ENDED / started>today→PILOT_NOT_STARTED / 未配置放行）；G-19：`_maybe_promote_next_queued_pg` 晋升前查 owner school 同一门；注册 cap 在 `admin_users/service.py` redeem 事务内检查（达帽 403 `PILOT_MEMBER_CAP_REACHED` 不烧配额）；新后台 `PilotConfigPage.vue`（＋路由 `/admin/pilot`＋导航项＋`services/safetyAdmin.ts` 两函数），三语文案齐。**F19 关单补齐（2026-12-13，见 `features/f19-试点八周口径/report.md`）**：Q-5 字面「人数上限默认 50」——迁移 `0010_member_cap_default_50` 给 `schools.member_cap` 加列默认 50（只影响未来新学校行，存量/显式 NULL=不限不变，向后兼容），新例锁定（INSERT 无 cap 学校→50）；变异（摘 DEFAULT）红→还原绿；「八周」按 Q-5 以起止日期表达不单列。
>   - **G-16**：brain `_report_internal_alert` 加 `school_id` 参数（text/summary 两个中继带 `X-School-Id`），失败 `logger.error`（仅 session_hash＋error_type，不落正文）；引擎 Go 通道不带（遗留已登记）。
>   - **验证**：新增 15 例（tiers 4＋pilot 9＋g16 2），全量 minna-core 823 过 4 跳 0 失败；7 处变异全红绿闭环；E2E 84 过 4 跳 0 失败（重启 18118）；type-check 0 错；前后截图 5 张（before 值班台无档位/`/admin/pilot` 空白，after 档位列＋筛选＋紧急置顶＋试点配置页）。顺手修掉 WP6.2a 遗漏：`docs/22_值守手册.md` 未登 `docs/README.md` 索引被门禁测试拦下，补登复绿。
> - **第三批（WP6.2c）已落地 2026-12-13，P5＋P10，提交见 `features/wp6.2c-前后测入口与评估数据/report.md`**：
>   - **P5 前后测入口（Q-4）**：迁移 `20261213_0009_survey_config_codes.py`（`schools` 加 `pretest_url`/`posttest_url`，NULL=家长卡隐藏链接；新表 `survey_participations` 带 UNIQUE(user_id,kind) 与 kind CHECK，只存 SHA-256 `code_hash`）；新域 `minna/domains/survey_eval/`（service＋router，登记 `minna/api/app.py`）；`POST /api/v1/survey/code` 12 位随机码（字母表去 0/O/1/I/L 易混字符）、UPSERT ON CONFLICT 重生成=旧码失效、窗外/未配置 403 `SURVEY_WINDOW_CLOSED`（窗口口径与试点门一致 started<=today<=ends，paused 不关测评窗）、明文仅生成响应出现一次、写 `survey_code_issued` 审计（detail 不含明文）；`GET /api/v1/survey/status` 回窗口+两码签发状态永不回明文；家长端 AccountDataPage 第三卡「成长测评」（窗内才显示、一次性明文+复制、重新生成）。
>   - **P10 评估数据（Q-12）**：`GET /api/v1/admin/eval-data`（仅 ops）每校 parent_count/session_count/billable_seconds/alert_count/survey_participants 三汉字汇总，从 users/chat_sessions/safety_alerts/survey_participations 直查（与学校汇总同源的计数口径）；`GET /api/v1/admin/eval-data/export`（仅 ops）CSV 七列无 user_id 无原话，写 `eval_data_export` 审计（沿用 `knowledge/service.py` `record_audit`）；后台 `EvalDataPage.vue`（＋路由 `/admin/eval-data`＋导航项「评估数据」＋条形图标），三语文案齐。
>   - **验证**：新增 test_survey_eval.py 7 例（窗内签发与 hash 存储、窗外/未配置 403、重生成失效旧码、kind 校验与鉴权、汇总数值与权限、CSV 去标识+审计、签发审计不含明文），全量 minna-core 830 过 4 跳 0 失败（基线 823＋7）；5 处变异全红绿闭环（UPSERT 改 DO NOTHING／摘窗口门／摘 export 审计／CSV 加 user_id 列／eval-data 放开给家长）；E2E 84 过 4 跳 0 失败（重启 18118 加载新域，迁移 0009 对 minna_test 与 minna_e2e 均已执行）；type-check 0 错；前后截图 5 张（before 家长页无测评卡/`/admin/eval-data` 空白，after 测评卡＋明文一次性展示＋评估数据表）。conftest BUSINESS_TABLES 补 `survey_participations` 防测试间残留。

> - **第四批（WP6.2d）已落地 2026-12-13，F22 后半（FR-RT-08＋NFR-C-02），提交见 `features/wp6.2d-AI标识展示/report.md`**：
>   - **AI 标识**：新组件 `AiIdentityBadge.vue`（胶囊徽章：机器人图标＋「AI 数字人」，可选附注；法务确认样式未到，按平静胶囊默认落地，样式到位只改此文件）。三页接入——TextChatPage 标题行右侧（`chat-title-row`）、VoiceSessionPage 标题下（`voice-ai-badge-row`）、ParentAvatarCallPage 顶栏（带「不是 Dr Minna 本人」附注）＋画面 stage 内「AI 生成」角标（深绿半透明、不挡操作）。文案三语齐备（`messages.ts` aiBadge 区块）。FR-RT-08 后半（欢迎语说明是 AI）改前已由 `spoken_copy.py` 欢迎语满足，未改。
>   - **验证**：常驻 E2E `wp6-ai-badge.spec.ts` 3 例（两页徽章断言＋数字人页合成 launch state 断言顶栏徽章与画面角标），全量 E2E 87 过 4 跳 0 失败（基线 84＋3）；变异（摘除 TextChatPage 徽章）→ 用例红 → 还原复绿；type-check 0 错；前后截图 6 张（三页 before 无标识 / after 徽章＋角标，同视口同后端采集）。

### WP7 同意书（A12）

| 状态 | 文件 | 动作 | 为什么 |
|---|---|---|---|
| existing | `minna-core/minna/domains/auth_consent/router.py` | 修改 | 302–350 行的文案。要改的句子：「只根据 Dr Minna 自己的内容和资料库回答」（315 行）和「AI 分身只根据 Dr Minna 自己的内容和资料库回答。」（323 行），英文在 319、336 行 |
| existing | `minna-core/minna/shared/contracts.py` | 修改 | `CURRENT_CONSENT_VERSION = "2026.11-v2"`（65 行）升一级 |
| existing | `cv-engine/frontend/src/i18n/messages.ts` | 修改 | 如果界面里有同义的静态文案，一并改 |

家长端的同意页直接读接口返回的文案，所以改措辞只动后端。

> **实际做法（WP7 已落地 2026-12-13，Q-2 最终文本未到、按 A12 方向先行，提交见 `features/wp7-同意书措辞/report.md`）**：四处措辞（中英摘要 + 中英卡内条目）按 A12 改写——「AI 分身主要根据 Dr Minna 的内容和资料库回答；资料库没有覆盖时，会按一般育儿常识回答，并提醒你咨询专业人士。」；三个组起点前缀一字未动（三卡分组不受影响，既有结构测试与 E2E 零改动通过）。`CURRENT_CONSENT_VERSION` 升 `2026.12-v1`，「老家长重新同意一次」由既有版本闸门自动生效（`require_consented_parent` 403 `CONSENT_REQUIRED` 带回 `required_version`），新测试锁定 403→重新接受→恢复访问整条链。整份文案提为 `auth_consent/router.py` 模块级常量（Q-2 注的方式）：最终文本到手只改 4 个常量字符串。全量：minna-core 805 过 4 跳 0 失败（净增 2）、E2E 84 过 4 跳 0 失败、type-check 0 错（前端零改动）；变异（改回旧措辞）→ 措辞测试红 → 还原复绿；before（HEAD 后端临时副本 18119）/after（18118）真实渲染截图入库，页面正文断言 before 含「只根据」、after 含「主要根据」「一般育儿常识」且不含「只根据」。已知边界：最终文本待周博士一方确认；重新同意页无「更新了什么」差异提示；同意记录按版本分组查询暂无报表。

---

## 4. 评审结论细目

### 4.1 我对过代码、确认成立的 spec 结论

| spec 的说法 | 我看到的 |
|---|---|
| 登录和注册接口接受请求里的 `role`、`school_id` | `auth_consent/router.py:29–33`、`36–44` |
| 固定验证码 `123456`、`000000`，开关默认开 | `auth_consent/service.py:53`、`153–154` |
| 四个默认账号和密码写死，开关默认开 | `admin_users/service.py:72–98`、`36–37`；管理员密码的默认值在 102 行 |
| 密码登录没有失败次数限制 | `admin_users/service.py:395–430` |
| 密码至少 6 位 | `admin_users/service.py:107–108` |
| 夹具通过登录接口传角色 | `minna-core/tests/conftest.py:107–124` |
| 安全测试不在默认测试命令里 | `run_domain_tests.sh:36–41`、`verify_stage.sh:71`、`check_all.sh:74–86` |
| 红线脚本漏了固定验证码开关 | `scripts/preflight_redlines.sh` 只有 RL-1 到 RL-5 |
| 上传即发布 | `catalog/service.py:516、535`；上传中心的旁路在 `knowledge/router.py:429、436` |
| 硬编码颜色 1452 处 | 实测 1452 处，分布在 35 个文件 |
| `.pipeline` 入库 10 个日志；`docs/reports` 99 个文件 | 一致（`docs/reports` 共 19MB） |
| 63 个入库文件含本机绝对路径 | 一致 |
| `liukanshan` 7 张图 7.6MB 零引用 | 一致 |
| `cv-engine/AGENTS.md` 与 `claude.md` 差 1 行 | 一致，第 63 行 |
| 阶段体检红线 7 找已删除的插件文件 | 一致。`plugins/tts/` 下只有 `qwen_tts_plugin.py` |
| 页面地址 `/minna` 已不存在 | 一致。路由里没有，`vite.config.ts` 也没设 `base` |
| 「8 个域」实为 9 个 | 一致，`domains/` 下 9 个目录 |
| 引用数据语音通道有、家长端展示已移除 | 一致，而且数据已经挂在每一轮回答上 |
| 记忆开关有表、无家长入口 | 一致，读写函数都在 |
| 对话入库前没有遮蔽 | 入库前没有调用遮蔽，一致。但第一版在这里写的「全仓没有遮蔽工具」是错的：`worker/report_gen.py:59–64` 已有 `redact_pii`，生成报告时在用 |

### 4.2 数字对不上的地方（不影响范围）

| spec 的说法 | 我数出来的 | 怎么处理 |
|---|---|---|
| 夹具被 21 个测试文件共用 | 18 个测试文件（加 `conftest.py` 自身是 19 个） | 以实际搜索结果为准 |
| 前端顶层 10 个组件约 3100 行无人引用 | 顶层 12 个共 3329 行；全部不可达 20 个文件 6746 行，清单漏了 `utils/voice.ts` | 删除按引用图脚本执行 |

**第一版计划里订正的说法（修订 2）：**

| 第一版写的 | 订正为 |
|---|---|
| 传角色的非家长登录 50 处，`test_knowledge.py` 25 处 | 49 处、24 处；另有 7 处绕开夹具、按位置参数传角色 |
| 其余 11 个测试文件只用家长身份，不用动 | 4 个要动：3 个直接用默认账号密码登录，1 个依赖请求里自填的学校 |
| 开关相关的测试在 143–190 行 | 133–192 行（含「正式环境拒绝开发密钥」那一组） |
| 需要管理员令牌的端到端 spec 7 个 | 8 个（`wave6-media.spec.ts` 直接用默认管理员密码） |
| 对话入库只有两处，第二处在 `persistence.py:434` | 原话确实两处，第二处的调用点在 `sessions_ledger/router.py:537`；从对话提炼的内容另算 |
| 注册接口带 `role` | 不带，只带 `school_id` |
| 上线后默认账号失效 | 关掉的是「自动创建」，库里已有的不会失效（G-10） |
| 全仓没有遮蔽工具；前端没有 `getUserMedia`；文字通道在 `useChat.ts` | 都不对，见 4.1 和 WP5 文件表 |
| 验收命令 453、464 行 | 不带数据库地址，会清空默认库；已换成 `run_domain_tests.sh`，见第 9 节 |

### 4.3 spec 标了「未复核」的结论（修订 2 全部核完）

| spec 的说法 | 核对结果 |
|---|---|
| `docs/README.md` 漏了文档和子目录 | 成立。顶层漏 4 份文档（`20`、`21`、`refactor-plan`、`refactor-spec`）和 1 张图（`18_架构全景图.png`）；子目录漏 `api`、`diagrams`、`plans`、`reports`。`specs/00` 的索引只到 09，实际有 20 份 |
| `docs/13` 目录树 126 条里 50 条不存在 | 成立。126 条里不存在 50 条：本来就标着计划中的 37 条（`[拟]` 33、`[拟/条件]` 2、`[待]` 2）；没标记却不存在的 11 条（4 个规划中的目录，加 `admin-web/` 下 7 条）；标 `[原]` 却不存在的 2 条（`cv-engine/frontend/src/pages/SessionPage.vue`、`src/embed/baidu/BaiduTestPage.vue`）。数法：只数带树线符号的行，每个代码块第一行的根目录不算 |
| 断链 39 处 | 合计一致。另有 2 处 spec 没列：`cv-engine/AGENTS.md:3`、`cv-engine/claude.md:3` 引用的 `AGENTS.local.md` 不存在。三类的精确划分以 WP0.2 的校验脚本输出为准 |
| 默认启动不含业务 API | 成立。`cv-engine/scripts/minna_run.py:76–93`，默认只起 brain、inference、engine、frontend |
| 字体：等宽 55、衬线 14、Inter 5、继承 113 | 成立，合计 187 处。`var(--` 的使用 18 处，变量定义 33 个 |

统计上的两个坑（给后面的人）：`git ls-files` 默认把中文路径转成八进制转义，匹配文件名前要加 `-c core.quotepath=false`；`sans-serif` 里含 `serif`，分类衬线要用 `(?<!sans-)serif`。

### 4.4 G-1 接管链的本机实测记录（2026-12-13，提出人授权）

在一个全新的临时库上走了一遍：建库 → 迁移到 `0004_memory_commit` → 用应用的测试客户端依次调接口 → 删库。只记状态码和是否，不记密码、令牌和手机号。

| 步骤 | 结果 |
|---|---|
| 对照：随手编的令牌访问 `/admin/users` | 401 |
| 对照：默认管理员账号加默认密码登录 | 200，角色是运营管理员 |
| ① `POST /auth/wechat/callback`，随手填一个身份 | 200，新建一个家长账号；用它访问 `/admin/users` 是 403 |
| ② 用①的令牌调 `POST /auth/merge-phone`，填管理员的手机号和固定验证码 | 200，合并目标就是管理员账号 |
| ③ 用①同一个身份再调 `POST /auth/wechat/callback` | 200，拿到的是管理员账号本人的令牌，角色是运营管理员 |
| 用③的令牌访问 `/admin/users` | 200，响应带手机号字段 |
| 用③的令牌调「改角色」接口（故意填不存在的用户） | 404，说明鉴权已经通过 |

结论：G-1 从「读代码推出」变成「已复现」。整条链不需要邀请码、不需要同意书、不需要任何真实凭据。回归测试 `test_auth_entry_hardening.py` 按这张表写断言：下线之后两个接口都应返回 404。

---

## 5. 编码前必须回写 Spec 的缺口

这些不是实现细节，是 spec 没写、但会改变产品行为或安全边界的事。按 plan-first 的规矩，计划不改需求，所以这里只给事实和推荐。裁决结果在本节末尾，已同步回写 Spec 的「Plan 评审回写的缺口」一节。

| 编号 | 缺口 | 证据 | 推荐 | 阻塞 |
|---|---|---|---|---|
| **G-1** | **两条 spec 没列的登录旁路。** ① `POST /api/v1/auth/wechat/callback`：微信后端默认是假的（`WECHAT_BACKEND=mock`），任何人随便填一个 `openid` 就能建一个家长账号并拿到令牌，学校还是请求里自己填的，不需要邀请码。② `POST /api/v1/auth/merge-phone` 配合 ① 可以接管任意账号：先用①拿到一个匿名账号，再用它调②、填别人的手机号和固定验证码，自己的微信身份就挂到了对方账号上；再用①登录，接口按这个身份查到的是对方的账号，直接签发对方的令牌。管理员账号的手机号在源码里是公开的 | `auth_consent/router.py:257–299`；`service.py:373–412`（按身份查账号并返回）、`424–487`（把身份挂到目标账号，454 行）。**这条链我是读代码推出来的，没有实际运行。** | 本轮直接下线这两个接口和前端封装（返回 404），`test_auth_consent.py` 里对应的 5 处改成断言接口不存在。微信登录本来就在「不做」里，留着接口只是留口子 | WP2 |
| G-2 | 用户名也能登录（`admin`、`reviewer`），spec 写的是「登录 = 手机号 + 密码」 | `admin_users/service.py:395–430` 先按手机号找，找不到再按用户名找 | 生产环境关闭用户名登录；创建管理员的脚本只建手机号身份。开发和测试环境保留 | WP2，需技术负责人确认 |
| G-3 | 密码输错时，如果输错的密码不足最低位数，接口返回的是「密码太短」而不是「账号或密码错误」 | `admin_users/service.py:114–119`：校验密码时调用的函数自带长度检查 | 把「算摘要」和「检查规则」拆开；失败的尝试一律按认证失败处理并计数 | 不阻塞，WP2 内处理 |
| G-4 | 运营重置密码之后，家长身上的「10 分钟锁定」要不要一起清 | spec 没写。flow 的 B16 是「核实身份后重置」，家长紧接着回到登录页 | 重置密码时清掉该账号的失败计数，否则家长重置完还要等最多 10 分钟 | 不阻塞，WP2 内处理，建议写进 spec |
| G-5 | 底部导航放哪几项、顶部导航去不去 | 决定 h 只写了「语音和文字入口移到底部导航」。客户网页稿的首页没有底部导航，用的是汉堡菜单（我看了 `customer-web/mobile-home.png`）；客户原型 v1.13 里也搜不到底部导航 | 底部 4 项：首页、语音、文字、我的计划；顶栏只留品牌和账号菜单，视频库和工具箱从首页进 | WP4 的首页 |
| G-6 | 注册接口会暴露「这个手机号有没有注册」 | spec 的设计里写了手机号已注册时提示去登录 | 按 spec 做。邀请码本身要够长（见 WP2 设计），让穷举不可行 | 不阻塞 |
| G-7 | 文章、前后测、试点配置、风险分级、遮蔽、评估数据、值守手册的具体规则没定 | spec 末尾 9 个待答问题 | 见第 6 节，每条给了推荐默认值 | WP3b、WP6、WP7 |
| G-8 | 新表都要带 `school_id`，而且要加进测试的清表名单 | `AGENTS.md` 的约定；`verify_stage.sh:153` 会逐表检查；`minna-core/tests/conftest.py:27–47` 的清表名单（20 张表） | 纯实现事项，写在这里免得漏 | 不阻塞 |
| G-9 | S1（后台用户列表默认脱敏手机号）是建议项，但它和这次漏洞的影响是同一类：审核员现在能读到全校家长的完整手机号 | `admin_users/router.py:99`、`service.py:459` | 并进账号包一起做 | 建议提出人确认 |
| **G-10** | **线上已有的默认账号不会因为关开关而失效。** A3 关掉的是「自动创建」；这四个账号还各绑着手机号，所以只关用户名登录（G-2）也挡不住 | `ensure_default_accounts` 只补缺失的账号（`admin_users/service.py:122–149`），账号规格在 72–98 行；12-02 的线上自检用它们登录成功（`docs/07:281`） | 正式切换时停用所有还在用默认密码的账号（或强制改密），管理员用新脚本重建。验收加一条：线上用默认账号密码登录必须失败 | WP8；Q-21 |
| G-11 | 线上自检和验收文档依赖默认账号：自检脚本用用户名和写死的密码登录，验收文档依赖固定验证码和默认管理员 | `scripts/e2e_prod_verify.py:58–63、239–253、290–291`；`docs/21:105、108、116、118` | 随账号包一起改：自检从环境变量读账号和密码，文档同步 | WP2 |
| G-12 | 「正式环境」这个标记没有落点。A2、A3 的「正式环境强制关闭」靠 `MINNA_ENV=production`，仓库里没有任何地方设置它。没设的话强制关闭根本不触发，JWT 会用开发默认密钥签 | `shared/security.py:27–28`；`deploy/minna-api.service:21` 只写了 `EnvironmentFile=/etc/minna/env`；守卫的测试在 `test_identity_verify.py:177–192` | 上线前上服务器核对 `/etc/minna/env`，写进切换清单第一项 | WP8；Q-1 |
| G-13 | **家长提交的删除申请会被立即执行。** 后台任务每 30 秒把所有「待处理」的申请直接清掉。另外现有清理不碰账号本身、登录身份、同意记录、告警和分钟账本，「删除」删到什么程度没有定义 | `worker/data_purge.py:88–98`；`deploy/minna-worker.service:22` | 新申请落在「已提交」，运营点了受理才转成「待处理」交给清理任务；Spec 的状态机补这一格，并写明删除范围 | WP6（P4） |
| G-14 | **恢复引用展示要同步改端到端。** 10 个常开用例硬性要求页面上引用数为 0。OpenViking 调优计划的 D-1 定的是「接口给结构化引用、正文不提书名、前端当期不做」，并写明展示引用卡要另起 Intent，就是这一次 | `e2e/wave15-fe.spec.ts:57–120`；详见 WP5 文件表 | 按 Spec P2 恢复（合同 F09 要求），同一个提交里把断言改成「有依据时显示、没有时不显示」；正文「不提书名」的红线不动 | WP5 |
| G-15 | 三个内部接口不校验调用方：回访问候、知识白名单、知识检索。公网被网关规则挡着，但线上网关文件比仓库里多一条路由，要以线上为准；内网不设防 | `plans_reports/router.py:314–335`；`knowledge/router.py:740–763`；`deploy/call-minna.caddy:51–53` | 加上仓库里现成的内部令牌校验（`sessions_ledger/router.py` 的 `require_internal_token`） | 不阻塞，并入账号包 |
| G-16 | 大脑上报的告警可能静默丢失：不等响应、出错不记日志；`school_id` 传的是空串 | `brain/app.py:479–501`，调用点在 768 行 | 失败记一条错误日志；`school_id` 从会话带过来 | 并入 WP6 的风险分级 |
| G-17 | 通话前页的「话题快捷选择」没有效果：选了存进浏览器，全仓没有代码读它 | `CallPrepPage.vue:51`；读取函数在 `constants/parentPromptPresets.ts:125–128`，没有调用方 | 本里程碑重排时去掉这个控件（「选了没用」比没有更伤信任）；要保留就得接到大脑，那是新功能，另议 | WP4；Q-14 |
| G-18 | 记忆开关的生效时机没写：记忆文档每个会话只读一次（缓存最长 2 小时），中途关掉要到下一次会话才生效；「行动计划问候」这条回访路径不受任何开关控制 | 见 WP6 文件表第一行（后端合同缺口子 Agent 读出来的，我核对了读写函数的位置） | Spec 写明「从下一次会话起生效」，界面如实说明；行动计划问候一并受控 | WP6（P3） |
| G-19 | 排队之后的晋升绕过会话前检查：晋升不经过 `admit_session`；引擎那边有准入接口但没有调用方 | `sessions_ledger/persistence.py:342` | 晋升前重做一遍准入检查 | 并入 WP6（P6） |
| G-20 | 试点期谁审内容：Spec 要求审核人不是上传人，而上传只留运营。知识库那边现在允许运营「一键发布」，并自动写一条审核人是自己的审核记录 | `knowledge/router.py:394–417` | 超管可以自审，记录上标记「自审」，后台能筛出来（沿用 12-09「先发后审」的思路）；上传人员仍然不能审自己 | WP3a |
| G-21 | `.pipeline` 的日志被 `docs/07` 和 OpenViking 调优计划当作证据引用，架构复盘里也提过「测试结果不留历史」。K8 要把它们移出仓库，两边有张力 | `git grep -n '\.pipeline' -- docs specs intent`；`docs/diagrams/arch-20261209/图文架构-正文.md:315` | 移出仓库、归档到仓库外的报告目录，文档里的引用改成归档位置 | WP0；Q-13 |
| G-22 | 没有生产库的定期备份和异地恢复演练。合同 F24（01-15 档）要求演练，之前唯一一次是在本地库上做的 | 部署运维子 Agent 读出来的，我没有亲手复核 | 切换前手工备一次并放到另一台机器；定期备份和演练排进 01-15 档 | WP8；Q-19 |
| G-23 | 同意书的结构对不上：客户稿是三张卡（关于 AI 分身 / 关于你的资料 / 关于称呼），接口只返回平铺的 10 句话，没有分组 | `auth_consent/router.py:302–350`；客户网页稿 `frontend-prototype/comps/mobile/` 的同意页 | 接口按三组返回，前端按组排卡；分组和最终文本一起交周博士确认 | WP4、WP7 |
| G-24 | 门禁和预检脚本自身的毛病（纯实现，列在这里免得漏）：`verify_stage.sh` 不带数据库地址、日志审计恒真、红线 7 找已删文件、红线 8 被 base64 误报；`check_all.sh` 没有测试库时假绿；`run_domain_tests.sh` 的 `brain` 目标漏 2 个文件；`test_phase2_release_checks.py:50` 写死条数；红线脚本 RL-4 只认 `false`、`0`、`no`，代码还认 `off`；`auth_consent/service.py:147–148` 的注释说红线脚本会查验证码开关，不对；预检脚本不在部署流程里 | 见 WP0 文件表 | WP0.1 一次改完；预检脚本要不要变成部署门禁由提出人定 | 不阻塞 |

**提出人 2026-12-13 的裁决（全部已回写 Spec）：**

| 编号 | 裁决 |
|---|---|
| G-1 | 两个接口直接下线。接管链已在本机实测复现（4.4） |
| G-2 | 正式环境关闭用户名登录 |
| G-4 | 运营重置密码时解除失败锁定 |
| G-5 | 底部导航四项：首页、语音、文字、我的计划；顶栏只留品牌和账号菜单，视频库和工具箱从首页进 |
| G-10 | 上线时停用所有还在用默认密码的账号，管理员用新脚本重建 |
| G-14 | 恢复引用展示。不算推翻 D-1：D-1 本来就写着「如需家长端展示引用卡，另起前端 Intent」，这次就是那个 Intent；「回答正文不提书名」的红线不变 |
| G-17 | 通话前页去掉「话题快捷选择」 |
| G-20 | 超管可以审核自己上传的内容，记录上标记「自审」 |
| G-21 | `.pipeline` 日志移出仓库归档，文档引用跟着改 |
| 其余（G-3、G-6、G-8、G-9、G-11 到 G-13、G-15、G-16、G-18、G-19、G-22 到 G-24） | 按各自的「推荐」列执行 |
| G-7 | 九条规则仍按第 6 节的推荐默认值执行，外部答复到位再替换 |

提出人同时说明：现阶段是测试阶段、没有上线，线上只有提出人一个人在用，所以可以大改；技术负责人会签在这个阶段免做。

---

## 6. 需要人回答的问题

前九条是 spec 原有的待答问题，Q-10 到 Q-12 是第一版新发现的，Q-13 起是修订 2 新增的。每条写了「卡什么」和「等不及时的推荐做法」。
**提出人 2026-12-13 的答复：** Q-10、Q-13 到 Q-22 按推荐全部同意。其中 Q-16 按提出人看到的建议定为「超管能自审，标记『自审』」；Q-17 技术负责人会签在测试阶段免做；Q-18 已执行，结果见 4.4；Q-1 上服务器已授权，因为还没上线，留到切换前做。Q-2 到 Q-9、Q-11、Q-12 要等客户或 Leader 给材料，暂时按「推荐」列的默认值执行，材料到位再替换；其中 Q-9（没有密码的老账号）提出人说明线上目前只有本人使用，实际没有存量账号。

| 编号 | 问题 | 谁来答 | 卡什么 | 等不及时时的推荐 |
|---|---|---|---|---|
| Q-1 | 正式环境的现状：两个开关的值、`MINNA_ENV` 有没有设成 `production`、库里有哪些账号还在用默认密码、JWT 密钥是不是开发默认值、「不落库」开关的值 | 需要有人上服务器看 `/etc/minna/env` 和数据库。「不落库」开关是 Go 引擎读的；brain、引擎、推理三个服务也不读这个文件 | WP8 上线 | 不推断。改完之后固定验证码和默认账号由代码强制关闭，不再依赖开关的值；但 `MINNA_ENV` 没设成 `production` 的话强制关闭根本不触发，所以切换前必须确认 |
| Q-2 | 同意书新措辞的最终文本 | 周博士一方 | WP7 | 方向已定（A12 给了改法），代码可以先把文案做成一处常量，文本到手只改字符串 |
| Q-3 | 文章的形式和首批内容 | 客户 | WP3b | 按图文页做后台编辑和阅读页；首批内容没有就先不上线文章入口 |
| Q-4 | 前后测的问卷链接、参与码规则、匿名保证 | Leader | WP6 的 P5 | 参与码随机生成、与账号的对应关系加密保存、导出不带原话；问卷链接做成配置项 |
| Q-5 | 试点配置的规则 | Leader | WP6 的 P6 | 起止日期必填；人数上限默认 50、可改；暂停只有运营能操作；暂停或到期不能发起新通话，进行中的不受影响 |
| Q-6 | 风险告警分几档、每档做什么、要不要主动通知 | 客户或 Leader | WP6 的 P7 | 三档（需留意、需跟进、紧急）；紧急档置顶；通知仍然只进后台面板 |
| Q-7 | 值守培训的对象和形式 | 提出人 | P12 | 先写一份文字手册放 `docs/` |
| Q-8 | 「敏感输入处理」在合同里的确切含义 | Leader | WP6 的 P9 | 按「入库前遮蔽个人信息」做 |
| Q-9 | 上线前注册了但没有密码的账号怎么办 | 提出人 | WP8 上线 | 上线时由运营逐个重置密码，通过学校通知；不保留验证码登录作为退路 |
| Q-10 | 底部导航放哪几项（见 G-5） | 提出人 | WP4 的首页 | 已定（2026-12-13）：首页、语音、文字、我的计划 |
| Q-11 | 周博士照片和分类图标的使用许可 | 提出人或客户 | WP2 登录页、WP4 首页 | 素材从客户网页复刻版取（路径见 WP2 文件表），放进仓库的前端资源目录 |
| Q-12 | 评估数据页看的是什么数据 | 提出人 | WP6 的 P10 | 从会话流水出汇总（次数、时长、告警数），不含原话；离线评测报告包继续线下交付 |
| Q-13 | `.pipeline` 的 10 个日志留还是删（见 G-21） | 提出人 | WP0 | 移出仓库，归档到仓库外的报告目录；文档里的引用改成归档位置 |
| Q-14 | 通话前页的「话题快捷选择」去掉，还是接上让它真的起作用（见 G-17） | 提出人 | WP4 | 本里程碑先去掉；接到大脑是新功能，另议 |
| Q-15 | 恢复引用展示（调优计划 D-1 留的「另起 Intent」就是这次，见 G-14） | 提出人 | WP5 | 已定（2026-12-13）：恢复（合同 F09 要求），同步改 10 条端到端断言 |
| Q-16 | 试点期超管能不能审核自己上传的内容（见 G-20） | 提出人 | WP3a | 已定（2026-12-13）：能。记录上标记「自审」 |
| Q-17 | 技术负责人会签（登录、权限、数据库迁移属于高风险变更） | 提出人决定 | — | 已定（2026-12-13）：测试阶段、未上线，免做 |
| Q-18 | 允许在本机的测试库上实际跑一遍 G-1 的接管链（只打本机，不碰线上） | 提出人 | 把「读代码推出」变成「实测复现」 | 已定（2026-12-13）：已授权并执行，接管成功，见 4.4 |
| Q-19 | 生产库的定期备份由谁做、备份放哪（见 G-22） | 提出人或运维 | WP8；01-15 档 | 切换前手工备一次，放到另一台机器；定期备份排进 01-15 档 |
| Q-20 | G-1 的两个接口直接下线吗 | 提出人 | WP2 | 下线。微信登录本来就在「不做」里 |
| Q-21 | 线上已有的默认账号怎么处置（见 G-10） | 提出人 | WP8 | 停用所有还在用默认密码的账号，管理员用新脚本重建 |
| Q-22 | 两个 WebRTC 直连文件（合计 2557 行）确认删除吗 | 提出人 | WP0.3 | 删。代码上已不可达，git 历史里能找回 |

---

## 7. 各工作包的做法

### WP0 仓库整理

1. 先改门禁：`run_domain_tests.sh` 的 `all` 加上 `tests/security` 和 `tests/scripts`，加 `accounts` 目标，`brain` 目标补上漏的两个文件；`verify_stage.sh` 自己带上数据库地址、红线 7 改指向现在的位置、L2 加安全测试、把恒真的日志审计换成真的检查、红线 8 排除 base64 数据；`check_all.sh` 没有测试库时返回非 0，而不是跳过后报成功。跑一遍全量，确认基线是绿的。
2. 写新的唯一入口 `docs/00_项目现状与入口.md`；`AGENTS.md` 精简成命令、约定、常见错误；`README.md` 缩到 30 行内；`HANDOFF.md`、`specs/00` 等被取代的文档移到 `docs/history/`，开头一行写「已被 X 取代」。
3. `docs/README.md` 覆盖全部文档和子目录；写 `scripts/check_docs_index.py`，报告未入索引数和断链数，任何一项不为 0 就退出码非 0；挂进测试门禁。
4. 改掉写错的说明；按实际重写 `docs/13`。
5. 删死代码和演示图，分四小步，各自一个提交：
   - 先在基线上跑一次类型检查和构建，记下结果。本机 12-10 记录过构建失败（既有问题），要先分清是环境问题还是代码问题，否则删完分不清是谁弄坏的。
   - 删之前重跑第 9 节的引用图脚本，结果和 3.1 节一致再删；同时构建一次，把产出的样式文件留底。
   - 删 19 个文件、零引用的静态资源、零使用的依赖和本次产生的孤儿文案；再构建一次，和留底的样式文件做对比，逐个看消失的样式类有没有被可达页面用拼接的方式用到。
   - 跑类型检查、构建和常开的端到端用例；把还把待删组件登记成「在用」的三份文档改掉。

   **实际做法（WP0.5 回填，2026-12-13，提交 `5d6db88` + `cbb62c2`，记录见
   `docs/reports/milestone-1/features/wp0.5-死代码删除/report.md`）：** 基线双绿（709ms 构建；
   12-10 的「构建失败」在本 HEAD 不复现，定性为当日生产 bundle 校验环节问题）。引用图脚本固化成
   `scripts/check_frontend_reachability.py`（内置护栏：发现动态装载构造即拒绝分析），输出与 3.1
   逐文件一致，另用文件名全仓扫入边独立交叉验证。孤儿文案按脚本重数：15 整组（每组 393 key ×3
   语言）+ 活组散 key 14 ×3，非本表写的 9 组 + 23（plan 自己的规矩：以重跑脚本为准）；删后孤儿分析
   复跑为零。样式留底对比：28/29 个 chunk CSS 逐字节一致，index.css 少的 210 个 Tailwind 类与剩余
   模板字面类候选零交集。全量门禁绿（minna-core 773、pytest 231 + go 全 ok、E2E 74 过 4 跳、
   type-check）；E2E 首轮 2 失败均为 18118 启动环境漏配（`MINNA_MAX_CONCURRENT_AVATAR=1` 与
   `BRAIN_INTERNAL_TOKEN`，config 头部有写），补齐后复跑绿。
6. 断链清零；过程产物归位；`cv-engine/claude.md` 改软链。
   **实际做法（WP0.6 回填，2026-12-13，记录见 `docs/reports/milestone-1/features/wp0.6-断链清零与归档/report.md`）：**
   入库 Markdown 绝对路径清零（78 行 / 89 处，四类改写：仓库内删前缀 12、`~/` 化 46、旧机 `file:///Users/Apple/…`
   死链接降级行内代码 24、特殊语义行逐句改 6；评测 JSON 快照与活代码默认路径按边界保留）。`.pipeline` 16 个
   跟踪文件逐个 `cmp` 校验后归档到仓库外 `~/reports/2026-12-13-ov-tuning-pipeline-archive/` 再从仓库删除，
   docs/07（9 处）与调优 plan（7 处）引用改指归档位置，交接提示词清单保留 `.pipeline/` 并注明去向。根目录
   `OVERNIGHT_REPORT.md` 入位 `docs/reports/`（3 处引用改新路径，历史审计句加括注）。`cv-engine/claude.md`
   改软链→`AGENTS.md`（120000，第 63 行漂移随之消失），`cv-engine/AGENTS.md:3` 死 `@./AGENTS.local.md`
   删除，根 `AGENTS.md` 的「两份手工同步」踩坑条改写为软链事实。校验器 0 missing / 0 broken；全量门禁绿
   （minna-core 773 过 4 跳、pytest 231 过 + go 全 ok）；E2E 未跑（本批零前端文件改动，WP0.5 已验前端全绿）。

### WP1 设计变量与字体

先建 `tokens.css`，再改 `style.css` 的全局字体规则，然后按「5 个重点页 → 后台外壳 → 其余页面」的顺序替换硬编码颜色。每替换一批截一次图，防止改出视觉回归。

**实际做法（WP1 回填，2026-12-13，记录见 `docs/reports/milestone-1/features/wp1-配色字体/report.md`）：**
`tokens.css` 用 `:root` 纯 CSS 变量（不是 Tailwind v4 `@theme`——独立文件由 main.ts import 时不经 Tailwind 编译，
`@theme` 变量不会展开），九色主色 + 扩展功能色 + 三族字体 + 字号/圆角/阴影。本批切换 6 个重点文件
（HomePage、ParentAvatarCallPage、ParentHeader、AdminLayout、AlertsPage、UsersPage/InvitesPage）共 286 处颜色映射
（脚本映射 277 + 人工补漏 9），改后残留十六进制仅白名单 7 处（插画 SVG 固有色 4 + 装饰渐变 3）。字体规则落地 8 处：
后台衬线正文删除，表头/单元格等宽删除（`.mono-cell` 改 `.time-cell`），等宽只留 `ParentHeader` 通话计时。
其余页面批次在 WP4 后扫尾（toolbox/voice/emergency/queue 页面局部色值与 TextChatPage）。视觉防回归按 plan 执行：
capture_gallery 10 屏真实截图改前（worktree `0dd8e07`）/改后各一 + capture.py 重采 11 屏 × 2 侧共 22 张带凭据截图，
LoginPage 负面对照逐字节一致；前后对照报告归档 `~/reports/2026-12-13-wp1-配色字体/`。顺手修复本批采图时复现的
构建隐患：`cv-engine/.gitignore` 的 `assets/` 未锚定根级，吞掉了 WP2 引用的 `frontend/src/assets/brand/dr-minna-portrait.jpg`
（全新克隆 vite build 解析 import 必失败）——规则改 `/assets/` 并入库头像。全量门禁绿：E2E 74/4/0、minna-core 773/4/0、
pytest 231/7、type-check 0 错误、build 成功；go test 7 包 ok，livekit/mediapeer/orchestrator 3 包因本机缺 pkg-config
编译失败（stash 前端改动后同样失败，与本批无关）。

### WP2 账号包（单独一个版本上线）

内部顺序有讲究，**第一步是改测试夹具，不是改登录代码**：

1. **先改夹具。** `login_and_consent` 改成直接写库造号，新增造运营、审核员、上传员的夹具；同时把现有测试里「用默认账号密码登录」和「绕开夹具按位置传角色」的写法全部换掉——测试里的默认账号是靠登录时顺手播种出来的，第 7 步去掉之后这些测试就登不进了。同一提交里给 `reset_state` 加重置登录失败计数（第 4 步要用），并让测试显式运行在非正式环境下。单独一个提交。此时漏洞还在，全量测试应该还是绿的——这一步只证明夹具改对了，没有把测试改瞎。
   > **实际做法（2026-12-12 已落地）**：造号后令牌用登录接口同款的 `issue_access_token` **自签**，不走密码登录接口——`authenticate_password` 在登录时会顺手播种四个默认账号（`admin_users/service.py:402`），家长/vip 的赠额度行会污染「全表无多余行」类账本断言（实测 `test_idor_minute_ledger_only_own_entries_visible` 变红）。显式测登录接口的用例（`test_admin_users_and_video_upload.py` 的密码登录路径、`test_auth_consent.py` 的播种机制参数化用例）保留直调接口。
2. **先写会失败的回归测试。** 新建 `tests/security/test_auth_entry_hardening.py`，覆盖 A9 的五种情况。在基线上跑，应该全红。
   > **实际做法（2026-12-12 已落地）**：与步骤 3–8 合并为一个提交（86fe438）——步骤 2 的「先红后绿」窗口在单提交内无法单独留证，改用变异检查补证：每处修复临时去掉、确认对应回归测试变红、再恢复（见步骤 13 的记录方式）。该文件最终 13 个用例，覆盖超出 A9 五种情况（节流、密码规则、邀请码三分类、并发核销都在内）。
3. 关旁路：请求里的 `role`、`school_id` 不再生效；验证码登录只对家长有效；生产环境固定验证码强制关闭（`fixed_otp_enabled` 里先判 `is_production_env()`）；G-1 的两个接口下线（返回 404，前端封装一并删除）；G-2 的用户名登录在正式环境关闭。
   > **实际做法（已落地）**：G-1 的 `/auth/wechat/callback` 与 `/auth/merge-phone` 直接删除（含 service 函数与前端封装），不是 404 桩——全仓零引用，符合「替换旧路径必须删旧入口」红线；G-2 落点 `admin_users/service.py:532`（生产拒绝非 E.164 账号串）。
4. 失败计数（`shared/login_throttle.py`）：进程内，按账号记，10 分钟窗口内第 5 次失败后锁定，第 6 次起返回 429 `TOO_MANY_ATTEMPTS`。成功登录、运营重置密码时清零。日志只记账号的哈希（`shared/contracts.py:60` 的 `hash_text`）。密码登录、注册、验证码三条路共用。时钟做成可注入的，测试不靠等待。账号能查到用户时按用户编号计数，查不到时按提交的账号字符串计数，避免同一个人换着手机号和用户名试。
5. 密码规则：至少 8 位，含字母和数字，错误码 `PASSWORD_TOO_WEAK`。只管新设的密码，已有的短密码照常能登录。前端两处校验同步（`LoginPage.vue`、`ParentHeader.vue:117`）。
6. 邀请码：
   - 表 `school_invites`：编号、`school_id`、码、可用人次、已用人次、有效期、状态（启用 / 停用）、创建人、创建时间。`users` 加 `invite_id`。
   - 码的格式：8 位，字母数字，去掉容易看错的 0、O、1、I，用 `secrets` 生成，输入时不分大小写。8 位意味着穷举不可行，这是「注册失败按手机号计数」挡不住换号穷举的兜底。
   - 核销用一条带条件的 `UPDATE`（`已用 < 可用`、状态启用、未过期），原子，并发下只有一人成功。更新到 0 行时再查一次，区分三种错误码：`INVALID_INVITE_CODE`、`INVITE_EXPIRED`、`INVITE_EXHAUSTED`。
   - 每个学校同时只有一个在用的码；用完或停用后运营再生成新的，旧的留作记录。
   - 注册只建新账号。手机号已注册返回 409 `PHONE_ALREADY_REGISTERED`，不再给老账号补设密码。
7. 不播种默认账号：生产环境 `default_accounts_enabled` 恒为假；去掉登录和列表接口里顺手播种的两处调用（`admin_users/service.py:402、441`），只在启动时播种一次。**这一步必须在第 1 步合入之后做**，否则至少 10 个测试会因为登不进管理员而失败。关掉播种不影响库里已有的默认账号，那是上线切换的事（G-10）。新增 `scripts/bootstrap_staff.py`：从环境变量读手机号和密码，找不到环境变量时交互式输入，创建首个运营和首个审核员，幂等，只打印编号和角色。密码要求同第 5 步。
8. 后台邀请管理页（仅运营）：生成、停用、列表（剩余、已用、谁用了）。S1：用户列表默认脱敏，运营可展开。
9. 登录页和注册页：照片、品牌字、手机号 + 密码、注册入口；注册三项。删掉体验账号快捷填入、运营入口、验证码标签页——是删代码，不是加开关。
10. 门禁：红线脚本加一条「固定验证码开关必须关」；RL-4 认的取值和代码对齐。
11. 线上自检、验收文档和开发脚本：`scripts/e2e_prod_verify.py` 改成从环境变量读账号和密码，不再内置默认账号；`docs/21` 的验收步骤同步；5 个会调登录接口的开发脚本改成显式建号或密码登录（G-11）。
    > **实际做法（已落地）**：5 个脚本 + 2 个夹具共用新工具 `scripts/_dev_provisioning.py`（随机手机号/密码只在进程内存活，不落盘不打印，docstring 声明生产自检不得 import）；`bootstrap_staff.py` 对 reviewer 缺省也会交互输入，脚本注入时 ops/reviewer 两对环境变量都要给足；specs/11、specs/14 加已下线标记。红线 RL-6（固定验证码开关必须关）与 RL-4 取值对齐进 `preflight_redlines.sh`，2 个门禁测试锁住（提交 a9f6e94）。
12. 端到端：`helpers.ts` 改成启动时播种 + 密码登录；`wave6-media` 改走同一个办法；新增注册登录旅程的 spec；依赖演示功能的 4 个 spec 重写或下线。
    > **实际做法（已落地）**：凭据由 global-setup 随机生成 → 跑 `bootstrap_staff.py` → 落 `e2e/.staff-credentials.json`（gitignored），helpers 从文件读取后密码登录；家长 = `registerParentOnly`（铸码 + 邀请码注册）+ 同意，uploader 额外走 PATCH 指派角色再重登。01-login 下线，15 个 spec 适配，新增 `20-register-login-journey.spec.ts`（J-ACC-01 B1–B8、J-ACC-02 B9–B16 真实 UI）。踩坑两处：邀请码每校单码语义——journey 测试 setup 注册必须用台里发的码，helpers 自铸码会把台码停用（B7 超时根因）；`browser` fixture 没有 `.request`，API 调用要用测试签名注入的 `request`。全量 74 过 4 跳 0 失败（提交 64d61bd）。
13. **变异检查**：每修一处，临时把修复去掉，确认对应的回归测试变红，再恢复。结果记进提交说明。

### WP3 内容审核、文章、后台字体

- `media_catalog_items` 加审核状态、上传人、审核人、审核时间、退回原因。新上传一律进待审核并且不对家长可见；审核通过才置为可见。
- 已有内容和示例内容保持发布，不回溯。迁移只加字段，老数据回填成「已发布」，新数据由代码显式写「待审核」——不给字段设「已发布」的默认值，免得以后漏写就直接发布。
- 审核接口拒绝「审核人 = 上传人」。上传中心那条「一份文件两处用」的路径同样进待审核。
- 试点期谁传谁审（提出人已定）：超管可以审核自己上传的内容，记录上标记「自审」，后台能筛出来；上传人员仍然不能审自己。Spec 的 C1 据此加了一条例外。
- 后台的「审核发布队列」扩到四类内容。
- 文章在 Q-3 确认前只做后端类型和接口，不做界面。
- 部署脚本回滚只回代码、不降数据库，所以迁移必须向后兼容：老代码配上新库还能跑。
  > **实际做法（已落地）**：迁移 `20261213_0006_content_review.py` 纯新增 8 列，老数据回填 `approved`、字段无发布默认值；家长可见改双条件取严（`is_published AND review_status=='approved'`，play-url 路径同样校验）。Q-3 已确认按图文页做，所以文章不只做了后端：`content_type='article'` 五个端点（后台 POST/PATCH/GET 全量、家长 GET 列表/详情，未过审 404），后台新页 `ArticleEditorPage`、家长新页 `ArticlePage`（列表+阅读二合一）、`LibraryPage` 文章入口（无文章时整段隐藏）；编辑文章任何字段 → 重置回 pending。分离职责在 `router.review_catalog_item`：上传人审自己 403 `SELF_APPROVAL_FORBIDDEN`，ops 例外落 `self_review=true`；「一份文件两处用」镜像带 `uploader_id` 进同一道门。审核队列 `GET /admin/catalog/review-queue` 四类按创建时间升序；`KnowledgeReviewPage` 加内容审核面板（文章渲染正文、媒体签名预览）。上传中心 shelf 改拉全量审核状态（上传人看得到自己的待审行与「待审核」徽标），「已上线 N」KPI 只数过审行；上传/完成文案三语改「送审」。后台字体（U7）经审计只修真实差异：Billing/Schools gap 16→18px、AdminLayout 显式锚定 `var(--font-sans)`，AdminLoginPage 衬线为布局外品牌页保留。E2E 契约升级：wave6 ops 自审批准（断言 self_review 标记）、wave8 三用例 uploader 上传→待审徽标→家长不可见→ops 批准→可见。验证：minna-core 全量 781 过 4 跳 0 失败（基线 773+8）；变异检查两条（删审核门条件→3 用例红、删自审拦截→自审用例红，还原逐字节一致）；E2E 74 过 4 跳 0 失败；cv-engine pytest 231 过 7 跳、go 7 包 ok（8 项 build failed 为本机缺 pkg-config 环境问题，本批未改 server/ Go 代码）；type-check 0 错、vite build 成功。详细记录见 features 报告。

### WP4 家长端重点页

五个页面都可以做。底部导航四项已定（首页、语音、文字、我的计划），顶栏只留品牌和账号菜单，视频库和工具箱从首页进；通话前页去掉「话题快捷选择」。五个页面都用 375–390 宽度的单列版式。每个功能的改前改后截图存进仓库：`docs/reports/milestone-1/features/<编号>-<功能名>/` 下的 `before/` 和 `after/`，对比图写进同目录的 `report.md`（提出人 2026-12-13 要求）。仓库里已有一套改前截图和客户目标稿，在 `docs/reports/milestone-1/reference/`。

  > **实际做法（已落地 2026-12-13，编号注：验收表的 WP4.1=同意页、WP4.2=首页、WP4.3=通话前+通话页；功能记录里先落地的底部导航编号 wp4.0 以免撞名）**：
  > - **底部导航（G-5/Q-10，记录 wp4.0，提交 `84e97d6`）**：新组件 `ParentBottomNav` 固定底部四项（首页 `/parent`、语音 `/parent/voice`、文字 `/parent/chat`、我的计划 `/parent/plan`），<900px 显示、safe-area 适配、当前页高亮；`ParentHeader` 加 `immersive` prop——文字聊天/语音会话/数字人通话三页不挂底栏（输入区在页面底部），汉堡按钮与折叠面板整体删除，桌面 ≥900px 顶栏四项导航原样保留（「只留品牌和账号菜单」在桌面端暂缓：语音/文字/计划在桌面还没有替代入口，全删会让桌面用户无路可走，桌面导航精简等通话前页落地后一并处理）；`style.css` 全局给滚动型家长页预留底栏高度；三语加 `parent.bottomNav` 段。E2E 74 过（wave10 mobile 加底栏断言），变异（禁用底栏→wave10 红）→还原复绿。记录：`features/wp4.0-底部导航与顶栏精简/report.md`。
  > - **首页（WP4.2，提交 `0ce22ba`）**：按客户稿 `reference/customer-web/mobile-home.png` 单列改版——全宽照片（`assets/brand/dr-minna-portrait.jpg`，与登录页同源）+ 居中分钟卡（「本月面对面聊天还剩」大数字 + 计费规则 + 主按钮「和 Dr Minna 聊聊」带零分钟降级原逻辑 + 「我的计划 →」）；「免费语音聊聊/文字聊聊」双副按钮与四枚信任徽章删除（入口已在底栏/文字页）；8 分类卡改移动端即 4 列彩色品牌 PNG（复刻素材复制到 `public/images/icon-*.png`，8 类一一映射，未覆盖类目回落线形 SVG 不出现空盒子），「共 N 节微课」计数删除；音频块曲目行直接平铺 +「听一听」进音频页（折叠 chip 删除）；工具箱抽屉删除直接平铺；页脚改深绿品牌 footer（原 5 个链接全保留——无孤儿页面约定不变，加紧急提示行 999/110/120；客户稿的电话/WhatsApp 无确认来源，不编造）。三语加 `minutesHeading/minutesUnit/footerEmergency` 删 11 个退役键。E2E 74 过：wave7 图标断言改 img/svg 双兼容、wave11 计数断言随版式改品牌 PNG、capture_gallery 去抽屉点击；变异 M1（删 `nav-link--sos`→wave7 红）/M2（清 `CATEGORY_IMAGES`→wave11 红）均还原复绿。改前改后截图入库。记录：`features/wp4.2-首页改版/report.md`。
  > - **内容库单列化（WP4.3，提交 `9cea7b9`）**：LibraryPage/ArticlePage 删 ≥560px 双列与 ≥900px 三列断点，课程卡与文章卡全程单列（375px 本就单列，改动消除的是 ≥560px 的多列）；桌面保留 1080px 加宽画布与 720px 阅读栏。E2E 全量 74 过 0 失败（`.course-card` 断言与列数无关，零改动通过）、vue-tsc 0 错误、900px 改前改后截图入库。工具库（F05）对照客户稿核对后不改码：本就单列、功能等价（wave8 覆盖），行内缩略图/描述依赖后台字段登记为后续增强，见 `features/wp4.4-工具库核对/`。记录：`features/wp4.3-内容库单列化/report.md`。
  > - **同意页三卡（WP4.1 + WP2.7 登录页 tokens 收尾，提交 `346e350`）**：接口 `/api/v1/consent/latest` 新增 `groups` 字段——按条目「关于 X：」/「About X:」起点前缀把平铺 10 句切成三组（avatar/data/names），前缀剥离、平铺字段原样保留（老客户端不受影响），起点对不上时返回空数组而不是错位分组（WP7 改措辞的保险）；`ConsentPage.vue` 按客户稿渲染三张说明卡（线条 SVG 图标 + 组标题），`groups` 空时回落平铺清单；顶部加居中品牌字。三语键零新增（组标题来自接口）。参考稿的「称呼输入框」不做（接大脑属新功能，同 G-17 原则另议）。新增 2 条 domain 测试（结构往返 + 兜底回落）+ 1 条 E2E（三卡数量/组标题/图标/前缀不残留），变异（删 names 标记→结构测试红）还原复绿；勾选/解锁/撤回既有用例零改动通过；375 视口改前改后截图入库。登录页残留 38 处 hex 一并换 `var(--color-*)`（样式块十六进制清零，模板与逻辑零改动）。记录：`features/wp4.1-同意页三卡/report.md`、`features/wp2.7-登录页配色收尾/report.md`。
  > - **通话前页删话题快捷选择（WP4.3 通话前部分，Q-14/G-17，提交 `03c14cf`）**：删「今天最想聊哪件事？」8 chip 区块（`CallPrepPage.vue` 模板/脚本/样式）、`parentPromptPresets.ts` 的 `PREP_TOPIC_STORAGE_KEY`/`savePrepTopic`/`loadPrepTopic`（读取函数全仓无调用方，死代码）、`messages.ts` 三语 `prepTopicTitle`/`prepTopicOptional`/`sessionTopicNotice`（后者同样无消费方）；`PARENT_PROMPT_PRESETS` 保留（`/parent/chat` 卡片与 `/parent/voice` chip 轨在用）。全仓 grep 旧入口=0、vue-tsc 0 错、minna-core 783 过 4 跳、E2E 75 过 4 跳（无 spec 断言过被删元素，零改动通过）、375 视口改前改后截图入库。记录：`features/wp4.5-通话前页精简/report.md`。
  > - **剩余**：通话前说明与通话页（WP4.3 验收表的通话部分：通话页改版）未动，设备检查属 WP5。

### WP5 设备检查、字幕开关、引用

- 通话前检查顺序：联网 → 麦克风权限 → 原有的余额和排队。不通过时提示怎么处理，给「重试」，并且始终能返回首页。浏览内容库不需要麦克风，不能被这个检查挡住。
- 字幕开关默认关，放在通话页顶部。
- 引用：语音通道直接渲染 `turn.citations`，并让 `useChat.ts` 把引用事件透传给页面；文字页消费流里的 `minna_meta`。没有依据时什么都不显示。
- 引用要和端到端在同一个提交里改：`wave15-fe.spec.ts` 那 10 个用例的断言，从「引用数为 0」改成「有依据时显示、没有时不显示」；`wave14-citations.spec.ts` 锁着的 6 个导出保持不变。提出人已确认恢复引用，这条照做；回答正文「不提书名」的红线不动。
- 设备检查会挡住端到端里走到通话前页的路径：先给浏览器配假麦克风（`playwright.config.ts` 里授予权限并指定假设备），再合入通话前检查。

  > **实际做法（已落地 2026-12-13）**：
  > - **设备检查（SES-1/SES-2）**：`CallPrepPage.vue` 在余额/排队之前加联网 → 麦克风两步——`navigator.onLine` 为假出「网络断开」修复卡；`getUserMedia` 被拒出「还没有麦克风权限」修复卡（含浏览器设置恢复指引）；两卡 `role="alert"` 带「重试」，页面始终有「返回首页」；通过前不渲染「开始通话」；online/offline 事件实时重查，检查中显示状态行。内容库不经此页，天然不被挡。
  > - **字幕开关（O5/F07）**：`ParentAvatarCallPage.vue` 顶栏加「打开字幕/关闭字幕」chip（`aria-pressed`，testid `avatar-call-captions`），默认关；关闭时对话区显示引导文案，开启后显示双方气泡、思考中气泡与空态。顺带删 `voice.subtitles`/`subtitleHint` 三语死键（全仓无消费方）。
  > - **引用恢复（KB-1/O7/F09）**：`TextChatPage.vue` 消费 `/chat/text` SSE 的 `minna_meta`（`searching`→检索中胶囊，`citations`→挂到回答气泡下方）；`useChat.ts` 新增 `kb_status`/`citations` WS case（原来直接丢弃），`kbSearching` + `pendingCitations` 随 final transcript 透传；`ParentAvatarCallPage.vue` 渲染 `CitationPill`（组件一行未改，红线遵守）；`VoiceSessionPage.vue` SSE 通道接 `onMeta`，LiveKit 通道沿用 Wave 14 的 `turn.citations` 只补渲染。无依据时什么都不显示。
  > - **断言与测试基建**：`wave15-fe.spec.ts` 10 个常开用例改「无交流时引用面为 0」；stub 四轮用例改「每条回答下方胶囊可见 + 检索中清零 + 正文不含『先连心』」；新增 `wave16-prep-checks.spec.ts`（3 例：假麦克风通过/断网卡+离线重试不误放行+恢复自动重查/真实拒绝）与 `wave16-citations-captions.spec.ts`（2 例：文字页引用只随有依据的回答/通话页字幕默认关开启翻转）；`playwright.config.ts` 全局配假麦克风自动授权，真实拒绝用例单独 launch `--deny-permission-prompts`（chaos B 同步改造，语义不变）。
  > - **验证**：vue-tsc 0 错；E2E 全量 80 过 4 跳 0 失败（基线 75 过，净增 5 例）；minna-core 全量 783 过 4 跳 0 失败（本波次未改后端）；变异两条（字幕默认改 `true`→字幕用例红；`onMeta` 不落 citations→文字页引用用例红）均还原复绿；截图：通话前页 before/after（含麦克风被拒修复卡）+ 通话页字幕关/开，公共截图库只更新受影响两页（`m1_call_prep_mobile.png`、`w10_avatar_call_cream.png`）。记录：`features/wp5-设备检查字幕引用/report.md`。



### WP6 合同缺口

能先做的四条（记忆开关、删除导出申请、学校汇总阈值和导出、索引）做法清楚，直接做，但各带一个约束：删除申请要先有「已提交、待受理」这个状态，运营点了受理才交给清理任务（G-13）；记忆开关从下一次会话起生效，「行动计划问候」一并受控（G-18）；会话前检查要覆盖排队之后的晋升（G-19，属于试点配置那一条）；大脑上报告警失败要记日志（G-16）。其余六条按第 6 节的推荐默认值准备，规则一到位就能接上。

> **实际做法（WP6.1 已落地 2026-12-13，提交见 `features/wp6.1-账号与数据/report.md`）**：四条全交付。
> - **记忆开关（MEM-1/G-18）**：`GET/PUT /api/v1/memory/setting` 挂在 `memory_setting` 新路由（读写 `memory_commit` 既有的 per-parent 开关行，缺行=开）；家长端新页 `/parent/account-data`（头部账号菜单新入口）带开关卡，如实显示部署总开关状态；G-18 按裁决落地——`plans_reports/router.py` 的家长版与 brain 内部版回访话术各加一道 `memory_enabled_for_user` 门，关闭时返回 `has_saved_plan=false`（内部版多 `plan_title: null`），计划行本身不动。变异 B（删两道门）→ 两个 G-18 用例红，还原复绿。
> - **删除/导出申请（REQ-1/G-13）**：`deletion_requests` 沿用旧表加 `request_type` 列（迁移 `20261213_0007`，纯新增），`parent_requests` 新域提交/查我的申请/运营工作台/受理；状态机 `submitted→accepted→purged`，purge worker 只消费 `accepted` 的 delete 行（变异 A：去掉 accepted 过滤→删除全链用例红），export 停在 `accepted` 等运营下载，payload 只有账户身份/同意历史/计数（banned keys 断言无对话正文）；同类型 open 再提交 409 `REQUEST_ALREADY_OPEN`；旧 `withdraw_consent` 路径零改动。
> - **学校汇总阈值与导出（SCH-1/P11）**：`schools.alert_threshold`（NULL=默认 3，严格大于；变异 C：`>`→`>=`→默认阈值用例红），PATCH 可改可置空恢复默认，非法值 422、未知学校 404、家长 403；CSV 导出 9 列无 PII（既有零 PII 用例扩展断言 alert_threshold/over_threshold 类型）。
> - **索引（DB-1）**：迁移 `0007` 给 19 张业务表补 `ix_<table>_school`，测试用 pg_indexes 与 `SCHOOL_ID_INDEX_TABLES` 常量对齐断言。
> - 前端：`AccountDataPage.vue` 新页 + `ParentHeader` 入口 + `SchoolsPage` 阈值列/超阈列/导出按钮，三语键齐全；E2E 新增 `wp6-account-data.spec.ts` 4 例（开关翻转持久/删除申请防重/菜单跳转/阈值保存与 CSV 下载），并抓出修掉 `type=number` v-model 返回 number 使保存按钮无响应的真实 bug。全量：minna-core 803 过 4 跳 0 失败（基线 783 净增 20）、E2E 84 过 4 跳 0 失败（基线 80 净增 4）、type-check 0 错；before（HEAD 临时副本 5220）/after（5210）真实渲染截图入库。已知问题（并发防重先查后插、导出就绪无家长侧通知、阈值改动无审计）登记在 features 报告。

### WP8 上线切换

1. 上服务器核对现状（提出人已授权；现在还没上线，这一步留到切换前做。Q-1）：`/etc/minna/env` 里有没有 `MINNA_ENV=production`、两个开关的值、JWT 密钥是不是开发默认值；库里有哪些账号还在用默认密码；Go 引擎那边「不落库」开关的值。
2. 备份数据库（Q-19）。现在没有生产库的定期备份，切换前手工备一次，备份文件放到另一台机器。
3. 预发环境演练八步：部署 → 跑创建管理员的脚本 → 运营登录 → 生成邀请码 → 停用所有还在用默认密码的账号 → 给老账号重置密码 → 学校发码 → 跑线上自检。确认固定验证码和默认账号密码都登不进去。
4. 定切换窗口。切换后到运营登录之前，没有人能登录后台，家长端的登录也会受影响，所以要和客户约好时间。
5. 部署前确认工作区是干净的：部署脚本见到未提交的改动就拒绝执行（`deploy/deploy_tencent_full.sh:175–177`），现在未提交的计划和 intent 目录要先提交。默认会重启 6 个服务单元（88 行），窗口要留够。
6. 出问题回滚代码即可恢复旧行为；迁移是纯新增，不用回退。但已经被停用的默认账号不会自动恢复，回滚清单里要写上「重新启用」。

---

## 8. 任务 × 验收时机 × 检查类型 × 场景 × 集中任务

检查类型按共享的验收约定：接口（pytest）、浏览器（Playwright 实际操作）、视觉（`smoke` 看可见性和基本布局，`parity` 和确认过的设计稿逐项比对）。「集中任务」是一个单独的验收任务，等成员任务都做完后，在集成好的代码上一次验完。

| 任务 | 验收时机 | 接口 | 浏览器 | 视觉 | 场景 | 集中任务 / 说明 |
|---|---|---|---|---|---|---|
| WP0.1 门禁脚本 | per_card | false | false | none | — | 脚本退出码为 0，全量测试通过 |
| WP0.2 文档与索引 | per_card | false | false | none | — | 校验脚本报告未入索引 0、断链 0 |
| WP0.3 死代码与演示图 | per_card | false | false | none | — | 类型检查和构建通过；删前删后的样式差异人工看过；没有本次删除产生的孤儿文案 |
| WP1 设计变量 | milestone | false | true | smoke | UI-3、UI-4、UI-5、UI-6、UI-7 | CA-3 |
| WP2.1 夹具改造 | per_card | true | false | none | — | 全量测试绿；变异检查见第 7 节 WP2 第 13 步 |
| WP2.2 关旁路与只建家长 | milestone | true | false | none | ACC-1、ACC-2 | CA-1 |
| WP2.3 失败计数与密码规则 | milestone | true | false | none | ACC-4、ACC-5、J-ACC-02 B9–B14 | CA-1 |
| WP2.4 邀请码 | milestone | true | false | none | ACC-8、J-ACC-01 N2、N2E、S1 | CA-1 |
| WP2.5 不播种与管理员脚本 | per_card | true | false | none | ACC-3 | 单独验：生产模式下脚本跑通 |
| WP2.6 邀请管理页、手机号脱敏 | milestone | true | true | smoke | N7 | CA-1 |
| WP2.7 登录页与注册页 | milestone | true | true | smoke | UI-3、J-ACC-01 N1–N3 | CA-1、CA-3 |
| WP2.8 红线脚本 | per_card | true | false | none | — | 脚本测试覆盖新检查 |
| WP2.9 端到端夹具与旅程 | milestone | true | true | none | J-ACC-01 B1–B8、J-ACC-02 B9–B16 | CA-1 |
| WP2.10 线上自检、验收文档、开发脚本 | per_card | true | false | none | ACC-2、ACC-3 | 和 WP8 一起在预发环境验 |
| **CA-1 账号包集成验收** | per_card | true | true | none | 上面各项的并集 | 依赖 WP2.1 到 WP2.10 全部 |
| WP3a 内容审核 | milestone | true | true | none | CON-1、CON-3 | CA-2；超管自审留「自审」标记 |
| WP3b 文章 | milestone | true | true | smoke | CON-4、O4 | CA-2；条件：Q-3 |
| WP3c 后台字体留白 | milestone | false | true | smoke | UI-8 | CA-3 |
| **CA-2 内容与文章集成验收** | per_card | true | true | smoke | 并集 | 依赖 WP3a、WP3b |
| WP4.1 同意页 | milestone | false | true | smoke | UI-5、J-ACC-01 N4 | CA-3 |
| WP4.2 首页 | milestone | false | true | smoke | UI-4、O4 | CA-3 |
| WP4.3 通话前说明、通话页 | milestone | false | true | smoke | UI-6、UI-7、O6 | CA-3 |
| **CA-3 家长端界面集中验收** | per_card | false | true | smoke | 5 个重点页各一对改前改后截图 | 依赖 WP1、WP2.7、WP3c、WP4 全部 |
| WP5 设备检查、字幕、引用 | per_card | true | true | none | SES-1、SES-2、KB-1、O5、O7 | 浏览器操作要真实拒绝麦克风权限、真实断网；引用已确认恢复，同步改 `wave15-fe.spec.ts` |
| WP6.1 记忆开关、删除导出申请、学校汇总、索引 | per_card | true | true | none | MEM-1、REQ-1、SCH-1、DB-1 | — |
| WP6.2 条件的六条 | milestone | true | true | smoke | PIL-1、SAF-1、SUR-1、AI-2、EVA-1、OPS-1 | CA-4；条件：Q-4 到 Q-8 |
| **CA-4 合同缺口集中验收** | per_card | true | true | smoke | 并集 | 依赖 WP6 全部 |
| WP7 同意书 | per_card | true | true | none | UI-5、ACC-7 | 条件：Q-2 |
| WP8 上线切换演练 | per_card | true | false | none | ACC-2、ACC-3、ACC-9 | 在预发环境，用和正式一样的环境变量（含 `MINNA_ENV=production`）；演练八步 |
| 汇报材料（F 编号对照表） | none | false | false | none | — | 理由：人工审阅即可 |

**验收配置（提出人 2026-12-13 已确认）：** 五个重点页配的是 `smoke` 加「和客户稿并排人工对照」，没有配 `parity`。原因是客户网页稿和我们的内容不一样（它登录页是邮箱和微信两种方式，首页没有底部导航），没法逐像素比。如果你希望做自动比对，需要先为每一页出一张确认过的目标稿。

---

## 9. Proof：怎么证明做完了

**通用命令**（都在仓库根目录）。两条规矩：跑后端测试一律通过 `run_domain_tests.sh`，它自己导出 `PYTHONPATH` 和测试库地址（默认 `minna_test`）；任何时候都不要裸跑 pytest 或 `verify_stage.sh`——它们不带数据库地址时会连默认库 `minna_dev`，而测试夹具每个用例都会清空全部业务表（第一版这里有两条这样的命令，修订 2 已换掉）。本机没有 `cv-engine/.venv`，用临时虚拟环境，把解释器路径传给 `PYTEST_BIN`：

```bash
# 后端全量。WP0.1 做完后包含安全测试和脚本测试
cd minna-core && PYTEST_BIN=<虚拟环境>/bin/pytest ./scripts/run_domain_tests.sh all

# 只跑账号包的回归（WP0.1 新增的目标；在它做完之前，把两个测试文件的路径直接传给 pytest，并照脚本里那样显式带上环境变量）
cd minna-core && PYTEST_BIN=<虚拟环境>/bin/pytest ./scripts/run_domain_tests.sh accounts

# 前端类型检查
cd cv-engine/frontend && npm run type-check

# 前端构建（先在基线上跑一次留底，见 WP0 第 5 步）
cd cv-engine/frontend && npm run build

# 前端引用图（删死代码前后各跑一次；脚本是 WP0.3 新增的）
python3 scripts/check_frontend_reachability.py

# 发布红线（用预发环境的变量文件）
./scripts/preflight_redlines.sh --env-file <预发环境文件>

# 阶段体检：必须显式带测试库地址；需要本机整套服务在跑。WP0.1 修好这个脚本之前不要跑
cd minna-core && MINNA_DATABASE_URL=postgresql+psycopg://localhost:5432/minna_test ./scripts/verify_stage.sh wave1

# 文档索引与断链
python3 scripts/check_docs_index.py

# 端到端（不在任何门禁里）。前置：minna_e2e 库升到最新迁移、18118 端口的业务 API 在跑、浏览器配了假麦克风
cd cv-engine/frontend && npx playwright test e2e/20-register-login-journey.spec.ts
```

端到端跑完看一眼 `git status`：它会往 `docs/reports/screenshots/` 写截图（那里已经入库了 49 张）。端到端代码不在类型检查范围内（`tsconfig.app.json` 只包含 `src`），写错了只有跑的时候才发现。

**变异检查**（A9 要求「故意去掉修复时这些测试必须失败」）：对每一处修复，临时去掉，跑对应的回归测试，确认变红，再恢复。逐处记录在提交说明里。

**前端引用图脚本**：本次用的是一段只读的 Python——从 `src/main.ts` 出发解析静态导入和动态导入，递归得到可达集合（仓库没有配置 `@` 路径别名，引用全是相对路径）。第二轮用另一种方法（直接扫路径字面量重建入边）独立算过，164 条边一一对应；全仓没有 `import.meta.glob`、`defineAsyncComponent` 和全局组件注册，所以静态解析是完整的。WP0.3 把它固化成 `scripts/check_frontend_reachability.py`（新增），输出不可达文件清单。

**每个功能另有记录要求（提出人 2026-12-13 要求，做法见 `handoff-prompt.md` 第五节）：** 做完一个功能，写它的 `report.md`，留下改前改后的真实效果，更新 `docs/reports/milestone-1/report.md` 总表，测试全绿后推送 `main`。

**各工作包的完成标准：**

| 工作包 | 完成标准 |
|---|---|
| WP0 | 入口文档只有一个；校验脚本报告未入索引 0、断链 0；`AGENTS.md` 里点名的待清理目录标明「不能删」；`verify_stage.sh` 退出码 0（整套服务在跑时）；类型检查和构建通过；删前删后的样式差异人工看过；文案文件里没有本次删除产生的孤儿 key；`agenttask/`、`rag/`、`recording/` 原样 |
| WP1 | `tokens.css` 存在并被引入；重点页和后台外壳不再有硬编码颜色 |
| WP2 | A9 的五种情况各有测试且变异检查通过；20 个并发请求抢最后一个名额只有 1 个成功；生产模式下固定验证码和默认账号都不可用；管理员脚本跑通且日志里没有密码；全仓搜索（测试、端到端、前端源码、开发脚本），不再有通过登录接口传角色的写法，也搜不到写死的默认密码和验证码；线上自检脚本不再内置默认账号；全量测试通过且数量不少于 733 加上新增 |
| WP3a | 新上传的内容家长端看不到，通过后才可见；上传人不能审核自己的内容；下架后立即不可见；已有内容保持可见 |
| WP4、WP5 | 5 对截图齐全；正文和表格无衬线、标题衬线；登录页没有体验账号和运营入口；麦克风被拒和断网各有一段实际操作记录；通话前页没有「选了没用」的控件（或者已经接上） |
| WP6 | 每条要求至少一条测试或一张截图；Leader 24 项对照表里不再有「整项没有」 |
| WP8 | 预发演练的八步全部走通并留记录；用默认账号密码登录线上必须失败；切换前有数据库备份，并且放在另一台机器 |

**验收准备的三个层次**（按 plan-first 的口径）：

| 层次 | 现在的状态 |
|---|---|
| 场景已定义 | J-ACC-01、J-ACC-02 的 16 个分支、内容审核、设备检查、引用、记忆开关、删除导出申请、学校汇总都已写清。文章、前后测、试点配置、风险分级、遮蔽、评估数据只有方向，没有可执行的预期 |
| 可以执行 | 后端测试可以（本机测试库要先升到最新迁移）。端到端目前不可以：需要手动起一套 18118 端口的栈，且 e2e 的管理员登录方式依赖这次要改掉的漏洞，改完才能跑。阶段体检需要整套服务在跑。截图需要先取到照片素材。后端测试跑之前，测试库要先升到最新迁移（`alembic upgrade head`，带 `MINNA_DATABASE_URL` 和 `PYTHONPATH=.`） |
| 功能已验收 | 全部没有。本计划没有验收任何真实功能 |

---

## 10. Scenario and visual implementation map

| 场景 / 状态 | 实现工作 | 设计依据与确认范围 | 验证方式 |
|---|---|---|---|
| J-ACC-01 N1 登录页 | `LoginPage.vue` 重做 | spec U3；客户网页稿 `mobile-signin.png` 的版式（品牌字、照片、说明卡、按钮）；登录方式按决定 3 改成手机号 + 密码 | 390 宽截图；浏览器实际操作 |
| J-ACC-01 N2 注册页 | `LoginPage.vue` 注册表单加邀请码；后端注册接口 | spec A5、A6；flow 行为已确认 | 浏览器：填三项提交，进入同意页 |
| J-ACC-01 N2E 邀请码不可用 | 三种错误码和文案；留在注册页，**已填的手机号和密码不丢** | spec 设计节；flow B4、B5 | 浏览器：三种码各试一次 |
| J-ACC-01 B6 手机号已注册 | 409 后回登录页，**手机号带回** | spec 设计节 | 浏览器 |
| J-ACC-01 N3 同意页 | `ConsentPage.vue` 三张说明卡 | spec U5；文案沿用现状（WP7 之后用新文案） | 截图；浏览器：不勾选不能继续 |
| J-ACC-01 N4 首页 | `HomePage.vue` | spec U4；决定 h；底部导航四项已定 | 截图 |
| J-ACC-01 N7 邀请管理 | `InvitesPage.vue` | spec A7；后台结构沿用现有页面 | 浏览器：生成、停用 |
| J-ACC-02 N5 密码错误 | 401 文案；计数 | spec A4；flow B11 | 浏览器 + 接口 |
| J-ACC-02 N5L 失败过多 | 429 文案「尝试次数过多，请 10 分钟后再试」 | spec 设计节；flow B13 | 接口：第 6 次 429；浏览器看文案 |
| J-ACC-02 N6 找回提示 | 「忘记密码」说明：联系学校或工作人员 | spec ACC-6；flow B14 | 浏览器 |
| J-ACC-02 N8 重置密码 | 后台现有功能；重置后清计数（G-4） | flow B16 | 浏览器：重置后立即能登录 |
| O5 通话前检查 | `CallPrepPage.vue` | spec P1、U6 | 浏览器：拒绝麦克风、断网各一次，有操作记录（端到端的浏览器配假麦克风） |
| O6 通话页 | `ParentAvatarCallPage.vue` | spec U6、P8 | 截图；字幕默认不显示 |
| O7 回答下方标依据 | 渲染 `turn.citations`；`useChat.ts` 透传；文字页消费 `minna_meta` | spec P2、S4（已确认恢复） | 浏览器；无依据时不显示；`wave15-fe` 的断言同步改 |
| 内容审核 | `catalog/*`、`knowledge/router.py`、审核队列页 | spec C1、C2；后台结构沿用 | 接口 + 截图 |
| 记忆开关 | 账号菜单 + 接口 | spec P3 | 浏览器：从下一次会话起不再提起 |
| 删除导出申请 | 家长端提交和看状态；后台受理 | spec P4；状态机加「已提交、待受理」（G-13） | 接口：提交之后清理任务不动它；浏览器 |

---

## 11. 风险与对策

| 风险 | 影响 | 缓解 | 验证 |
|---|---|---|---|
| **上线切换出乱子** | 高。两个方向都要防：验证码关了、老账号没密码，会登不进；反过来库里已有的默认账号不会自动失效，等于漏洞还在 | WP8 单独成包；预发先演练八步；创建管理员的脚本在部署后立刻跑；停用所有还在用默认密码的账号；和客户约窗口 | 预发演练记录；线上用默认账号密码登录必须失败；红线检查通过 |
| **G-1 的两条旁路没堵** | 高。邀请码形同虚设，②可以接管管理员账号（本机已实测复现） | WP2 下线；回归测试覆盖 | 去掉修复时测试变红 |
| 改夹具把测试改瞎 | 高。18 个文件共用，改错了后面全不可信 | 夹具改造单独提交，先在全绿基线上证明它没改变断言；再做变异检查 | 变异检查记录 |
| 线上现状未知 | 中。两个开关可能现在就是开着的；`MINNA_ENV` 没设成 `production` 的话，「正式环境强制关闭」根本不触发，JWT 还可能用开发默认密钥签 | 切换前上服务器看（Q-1），写进切换清单第一项 | — |
| 限流按手机号计数，换号可以穷举邀请码 | 中 | 邀请码 8 位随机，穷举不可行 | 码长度和字母表的单元测试 |
| 限流是进程内计数 | 低。重启清零；多进程各算各的 | spec 已接受。线上是单进程（`minna-api.service` 没有多 worker 参数） | — |
| 迁移必须向后兼容 | 中。部署脚本回滚只回代码 | 只加字段；老数据回填；新字段不设会绕过审核的默认值 | 在预发用「老代码 + 新库」跑一遍登录和浏览 |
| 审核流改变运营习惯 | 中。首批内容没传的话上线初期内容库是空的 | 超管可自审并标记「自审」（已定）；提前安排上传；示例内容保持发布 | — |
| 全站替换颜色引出视觉回归 | 中。35 个文件 1452 处 | 分批替换，每批截图 | 改前改后截图 |
| 端到端不在任何门禁里 | 中。需要手动起栈，容易漏跑；代码不在类型检查范围内；每跑一次往仓库的 `docs/reports/screenshots/` 写截图 | 把起栈命令写进入口文档；旅程 spec 做成一条命令；跑完检查 `git status` | — |
| 阶段体检依赖本机整套服务 | 低 | 报告写进仓库外，结论以「整套服务在跑」为前提 | — |
| 删死代码误删 | 中 | 删前重跑引用图脚本；删后类型检查、构建、端到端冒烟 | 三项都过 |
| **验收命令清空数据库** | 高。第一版有两条命令不带数据库地址 | 修订 2 已换成 `run_domain_tests.sh`；WP0.1 让 `verify_stage.sh` 自己带地址、让 `check_all.sh` 没有测试库时报错而不是跳过 | 在只有默认库有数据的机器上跑一遍门禁，确认默认库没被动 |
| **去掉顺手播种打挂测试** | 中。测试里的管理员账号是靠它建出来的 | WP2 第 1 步先换掉所有依赖它的测试写法，第 7 步才去掉；顺序写死 | 第 7 步合入后全量测试绿 |
| **恢复引用和端到端硬断言冲突** | 中。10 个常开用例断言引用数为 0 | P2 和改断言在同一个提交 | 改后的断言在「有依据」的桩数据下通过 |
| **删除申请被立即执行** | 高。家长一点提交，半分钟内数据就没了 | P4 先加「已提交、待受理」状态；清理任务只认「待处理」 | 接口测试：提交后跑一轮清理任务，数据还在 |
| **演示痕迹清不干净** | 中。前端文案、后台登录页、开发脚本里还有写死的密码和验证码 | 验收用全仓搜索（含前端源码和 `scripts/`），不只是测试目录 | 搜索结果为空 |
| **删文件后样式变化** | 低到中。待删文件里出现的样式类会让构建多生成一段样式，删掉后就消失了 | 删前删后各构建一次做对比（WP0 第 5 步） | 对比结果人工看过 |
| **登录失败计数误伤测试** | 低。计数记在进程里，用例之间不清理会累计 | `reset_state` 夹具里重置 | 全量测试不出现 429 |
| **工作区不干净挡住部署** | 低。部署脚本要求先提交 | 上线前把计划和 intent 目录提交 | 部署脚本预检通过 |
| **没有生产库备份** | 高。切换涉及停用账号和数据库迁移 | 切换前手工备份并放到另一台机器；定期备份排进 01-15 档（Q-19） | 备份文件存在，并且在另一台机器上能打开 |
| 同意书升版本会让所有家长重新同意一次 | 低 | 赶在试点开放前上线，避免中途打扰；文本先给客户确认 | — |
| 工期紧 | 高。到 12-18 只有 5 个工作日，账号包、内容审核、文章、后台字体同档 | 切成四个可独立上线的发布片；条件项不阻塞其余；文章形式没确认就先不做界面 | — |

---

## 12. 主动体验检查（从原始目标推出来的边界）

这些是 spec 的代表场景没细写、但实现时不定就会各做各的。标「推荐」的是我补的做法，需要随 spec 确认。

| 路径 | 应该发生什么 | 不该发生什么 |
|---|---|---|
| 家长用手机打开登录页 | 只有一个主操作；网络慢时按钮有等待态 | 出现体验账号、运营入口、验证码（正式环境） |
| 邀请码错了 | 留在注册页，说明是哪种错，已填的手机号和密码还在（推荐） | 表单被清空；跳到别的页 |
| 手机号已注册 | 回登录页，手机号带回（推荐） | 让家长重新输 |
| 连错 5 次 | 提示 10 分钟后再试，并告诉家长可以找学校或工作人员 | 只说「错误」不给出路 |
| 运营重置密码后 | 家长马上能登录（推荐，G-4） | 还要再等锁定过期 |
| 余额为 0 时点主按钮 | 照旧进语音（沿用现状） | 按钮变灰 |
| 麦克风权限被拒 | 告诉家长去哪里开，给「重试」，能返回首页 | 把家长困在这一页；连看视频也被挡 |
| 通话页 | 「AI 分身」标识始终看得见；字幕默认不显示 | 标识随滚动消失；字幕自己弹出来 |
| 回答没有依据 | 什么都不显示 | 显示空的「依据」框 |
| 关掉记忆 | 从下一次会话起不再写入、不再提起；界面如实说明（推荐） | 界面说「立即生效」，实际下一次才生效；行动计划问候照旧提起 |
| 试点暂停 | 有说明，不能发起新通话；正在聊的不受影响 | 正在进行的通话被掐断 |
| 通话前页 | 没有「话题快捷选择」（已定：去掉） | 留着一个选了没用的控件 |
| 提交删除申请 | 显示「已提交，等工作人员处理」；运营受理之后才删除 | 提交后半分钟内数据消失 |

---

## 13. 明确不做

- 真实短信登录、微信登录、邮箱链接登录。
- 收费、扣费、账单结算。
- 两校同时启用和完整的跨校隔离验证。
- 仓库目录结构重组；`cv-engine` 上游遗留的处置。
- 同意页的昵称输入；告警的主动通知渠道；「答不上来记下、明天答复」。
- 不动 `agenttask/`、`rag/`、`recording/`、`frontend-prototype/`、`archive/`。
- 不引入 Redis 或其他新组件；不改网关配置；不改隔离逻辑。
- 不改部署脚本本身（创建管理员的步骤写成文档里的手动一步，降低部署脚本的风险）。
- 与本次删除无关的既有孤儿文案（6 个命名空间 217 个 key，加散落的 56 个）：另开小任务，不混进这一轮。
- 生产库的定期备份自动化：本轮只在切换前手工备份（Q-19）。
- 「写这份计划」的任务不含编码、部署和线上操作。编码按同目录 `handoff-prompt.md` 在无头服务器上执行；部署和线上操作（WP8）要提出人另行发话。

---

## 14. 放弃的备选方案

- **正式环境保留验证码登录作为退路** — 不采用。固定验证码就是漏洞的根源（Intent 决定 3）。老账号用运营重置密码解决。
- **用构建变量继续藏着体验账号和运营入口** — 不采用。`AGENTS.md` 把「换了新的实现，旧的不删」登记为常见错误，要求合并前删掉旧入口。直接删。
- **限流放数据库或 Redis** — 不采用。spec 定了进程内存；仓库用 PostgreSQL 的任务队列代替 Redis，不为这件事引入新组件。
- **每人一个一次性邀请码** — 不采用。决定 b 是每校一个码。
- **内容审核复用知识审核表** — 不采用。那张表按知识版本编号关联，套不到内容上；spec 的设计也是在内容表上加字段。
- **文章做成知识材料的一种** — 不采用。家长端需要标题、封面、正文、摘要和独立的发布流程。
- **把微信回调改成需要邀请码** — 不采用。微信登录本来就在「不做」里，直接下线比改造省事，也不留口子。
- **给 `wave15-fe` 的引用断言加跳过条件，绕过去** — 不采用。那 10 条是 Wave 15 家长端清理的守卫；恢复引用是合同要求，应该改断言本身，而不是让它失效。
- **保留登录时顺手播种，只在正式环境关掉** — 不采用。测试靠它拿管理员，等于把漏洞的入口留在请求路径上；改成测试直接造号，入口整个删掉。
- **用任务卡模式管理这份计划** — 不采用。Spec 是独立文件，按文件模式把计划放在 `docs/plans/milestone-1-alignment/plan.md`，和仓库里已有的两份计划一致。

---

## 15. 自我拷问

**这个改动可能破坏什么？**

- 现有 733 个测试里所有靠「登录时传角色」拿管理员身份的用例（49 处夹具调用，加 7 处绕开夹具的），以及靠默认账号密码登录、靠顺手播种拿管理员的用例。
- 端到端里 8 个要管理员令牌的 spec、4 个依赖演示功能的 spec，以及 10 个断言「页面上没有引用」的常开用例。
- 线上所有用固定验证码登录的人，和所有没有密码的账号。
- 运营「上传即发布」的习惯。
- 全站的视觉（35 个文件的颜色）。

**最险的一步？** 上线切换。代码可以反复改，切换只有一次机会做对。

**放弃了什么？** 见第 14 节。

**哪些地方我可能判断错？**

- G-1 的接管链已在本机临时库上实测复现（4.4 节），不再是读代码推出的。
- 「线上是单进程」是从 `minna-api.service` 的启动命令没有多 worker 参数推出来的，没有上服务器确认。
- 文字通道的引用字段名是按大脑代码里的 `minna_meta` 推的，实现时要抓一次真实的流核对。
- 第一轮派出的六个只读子 Agent 全部没有回报（四个撞了并发上限，两个因额度用尽中断）。第二轮两个一批放，六个都已回报（前端页面、后端合同缺口、仓库文档与门禁、部署运维、测试夹具与端到端、死代码引用图），它们的结论我逐条对过代码。只有两处是子 Agent 的结论、我没有亲手复核：「没有生产库定期备份」（G-22）和记忆文档的缓存时长（G-18），表里已注明。
- 线上网关文件比仓库里的多一条 LiveKit 路由。「内部接口在公网被挡住」是按仓库里的配置读的，上线时要以线上文件为准。
- 仍然只是读出来、没有运行验证的：线上的一切现状（开关、`MINNA_ENV`、库里有没有默认账号）；删文件后样式会不会变（没有跑构建）；端到端没有跑；构建在本机基线上能不能过（12-10 的记录是失败，原因没查）。

---

## 修订记录

- 修订 1（2026-12-13）：初稿。基于 `main@d9aba61` 只读扫描写成；发现两条 spec 未列的登录旁路（G-1）和七处需要回写 Spec 的缺口；等待 Spec 签核、技术负责人会签和第 6 节的答复。
- 修订 2（2026-12-13）：按提出人「先读完，我们再来修改」的指示，六个只读子 Agent 分块重读并逐条核对第一版，结论逐条对过代码后修订。改掉第一版写错的十多处（两条会清库的验收命令、账号包的步骤顺序、「上线后默认账号失效」、引用所在的管道、「没有遮蔽工具」、「没有 `getUserMedia`」、若干数字和行号）；补上漏掉的文件和约束（线上自检脚本、演示痕迹、开发脚本、端到端硬断言、删除申请会被立即执行、记忆开关的生效时机、排队晋升、孤儿文案、样式对比、生产库备份）；新增缺口 G-10 到 G-24、问题 Q-13 到 Q-22。请提出人先答 Q-20、Q-15、Q-21、Q-10。
- 修订 3（2026-12-13）：提出人答复全部待答项。G-1 两个接口下线；恢复引用展示（不算推翻调优计划 D-1，正文不提书名的红线不变）；上线时停用所有还在用默认密码的账号；底部导航四项；超管可自审并标记「自审」；其余按推荐。技术负责人会签在测试阶段免做。G-1 的接管链在本机临时库上实测复现，新增 4.4 节。`flow.md` 同步到 draft-5（D1、D3 转为已定）。计划里已无未决事项。提出人同日确认开工：代码交由无头服务器上的 Agent 按 `handoff-prompt.md` 无人值守执行，WP8 除外；Spec 状态转为 accepted。提出人随后补充执行规则：测试通过就推送 `main`；每做完一个功能必须写记录，并保留改前改后的效果。参考图和总表骨架已入库（`docs/reports/milestone-1/`）。
