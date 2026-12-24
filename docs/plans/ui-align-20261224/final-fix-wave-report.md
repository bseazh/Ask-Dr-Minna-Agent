# UI-Align 20261224 · Final Fix Wave Report

日期：2026-12-24 · 分支 `feat/ui-align-20261224`（终审 "Ready after fix wave" 的收尾波）
执行者：final fix-wave implementer（单代理，无子代理，未 push）

## 逐条台账（finding → change → verification）

### I1 — hex ratchet 收紧到 825

- **Change**：`scripts/ci.sh` 顶部新增 `HEX_BASELINE=825` 变量；ratchet 步骤改引
  `${HEX_BASELINE}`（echo 与 `-le` 断言均引用变量）；扫描 `--include` 从
  `*.vue *.ts` 扩为 `*.vue *.ts *.css *.json`（src/pages + src/components）；注释
  与 echo 文案同步去掉 1205 字样、改述基线来历（"A1 时点 1205 起，逐波下降；
  最终修复波 2026-12-24 钉 825"）。
- **Verification**：`grep -rEn '#[0-9a-fA-F]{6}' src/pages src/components --include='*.css' --include='*.json' | wc -l` → **0**（扩面无新命中，闸保持绿）；
  `bash scripts/ci.sh` 输出：
  `hex literals in src/pages+src/components (vue/ts/css/json): 824 (baseline 825, 只减不增)`
  （实测 824 < 基线 825：M3 改写 LibraryPage 注释行又净减 1 行 hex 命中，
  ComingSoonPage.vue 本身 0 hex，删除不影响计数）。
- 基线变量留 825（按 brief 指定值）；实际 824 只减不增，符合棘轮语义。

### I2 — evidence 补齐

- **(a)** `docs/plans/ui-align-20261224/evidence/task-B13/`（notes.md）已 `git add`
  并随本波提交。
- **(b)** 用 Playwright（本机主树，createRequire(frontend/package.json)('@playwright/test')）
  抓齐三张缺失 after 图，provisioning 走真实链路（ops 密码登录 →
  POST /admin/invites 发邀请码 → POST /auth/register 注册 → POST /consent/accept，
  API 经 **RUNNING 的 5299 dev server 代理**打到 RUNNING 的 18118 e2e 后端；
  未重启任何服务；随机手机号 +8617116933935）：
  - `evidence/task-C1/after-desktop-disclaimer.png`（1440×900 @1x 全页）：已同意
    家长的**只读存档态**（六节正文 + 四框预勾禁用 + 「已确认」提示 + 站点页脚），
    与既有 `after-mobile-disclaimer-readonly.png` 同状态，对照 `target-desktop.png`（d20）。
    已目检图片内容正确。
  - `evidence/task-B13/after-desktop-404.png`（1440×900 @1x 全页）与
    `after-mobile-404.png`（390×844 @2x 全页）：带种子 parent token 直访
    `/parent/nonexistent`，404 居中卡 + 返回首页 + Header/Footer，已目检。
  - 两份 notes.md 各追加「补记」段：B13 的「本目录不附 PNG」自补记起仅对这
    两张 404 图失效；C1 的「待补抓」说明实际落盘文件名与状态（只读存档态）。
  - 说明：brief 里的 provisioning 模式提到 `goto http://localhost:5299/disclaimer`，
    实抓即走 5299（已核实 5299 的 `MINNA_CORE_PROXY_TARGET=http://127.0.0.1:18118`，
    与 playwright 配置的后端一致）；playwright 配置自带的 5199 webServer 仅在
    闸门 e2e 时由 harness 自起，未动 5299/18118。
- **Verification**：三张 PNG 入库（`git status` 显示 A），尺寸
  1440×2387 / 1440×1250 / 780×2130，逐张 Read 目检通过。

### I3 — gallery hygiene

- **Change**：`git checkout -- docs/reports/screenshots/`（34 个再生成的二进制
  全部还原，不随本波提交）；删除 stray 未跟踪文件
  `docs/reports/screenshots/w11_b7_toolbox_hub_mobile.png`。
- **Verification**：还原后 `git status` 该目录干净。注意：其后的 wave7 e2e 闸门
  会再生成 `w7_home_mobile_final.png`（spec 自带截图步），提交前已再次
  `git checkout --` 还原，确保没有 gallery 二进制混入本波。

### M1 — 死占位页三件套下线

- **Change**：
  1. `git rm cv-engine/frontend/src/pages/parent/ComingSoonPage.vue`（删除前全仓
     grep：仅 router/index.ts:100 的历史注释 prose 提到该名字，零 import/路由引用）。
  2. `src/i18n/messages.ts` 三语删除死 key `parent.placeholder.title`
     （zh「建设中」/ en「Under construction」/ zh-TW「建設中」；删除前 grep 全仓
     仅 ComingSoonPage.vue:23 一处消费）。
  3. `src/router/index.ts` B1 陈旧注释块（原 61-63 行，「C3/C4 建成前用『建设中』
     占位卡顶住（标题由路由静态 props 注入）」）删除，改为一行如实注释
     （B1 teaser 目的地、B11 建成真页、占位注册随 ComingSoonPage 下线移除）。
  4. 配套：`tests/unit/i18nKeys.test.ts` 钉数 1177 → **1176**（单 locale 计，
     每语 -1；首次误按三语合计减 3 钉成 1174 → vitest 红 → 修正为 1176 → 绿），
     并按既有台账格式补日期注释。
- **Verification**：`grep -rn "ComingSoonPage|placeholder\.title|parent\.placeholder"
  src/ tests/ e2e/` → 仅剩两条历史性 prose 注释（router B1/C3 注释内），无代码引用；
  `npm test` → **166/166 绿**（含 i18nKeys 三语 parity + 1176 钉数）。

### M2 — 陈旧注释清扫

- **Change**：
  - `src/components/parent/navItems.ts:3`：「认识 Dr Minna 在 C2 前指向占位页」→
    「指向 C2 真页 /parent/about」。
  - `src/App.vue:5`：「登录/知情同意页由后续任务单独改版」→「B2/B3 已按参考站
    改版，参考稿无站点页脚；/disclaimer（C1 真页）照 d20 挂页脚」（与
    footerVariant 实际逻辑一致：/login、/consent 不挂，/parent* 与 /disclaimer 挂）。
  - 同文件同话术的 router/index.ts:45-46（A2 注释「认识 Dr Minna 在 C2 前用占位页
    顶住」）为同一陈旧断言的另一次出现，随 M2 一并改为 C2 真页措辞（超出 brief
    明示清单的一处，同类同源，如实记录）。
  - ci.sh echo 文案的 1205 已由 I1 覆盖。
- **Verification**：`grep -rn "C2 前\|后续任务单独改版" src/` → 零命中。

### M3 — LibraryPage.vue:1192 hex-in-comment

- **Change**：注释「d11 的 chevron 描边 #4a6650（m08 是灰绿 #6b8570，移动端保留）」
  改写为无十六进制措辞：「d11 的 chevron 描边为深鼠尾草绿（= tokens.css 的
  --color-primary；m08 是更浅的灰绿，移动端保留深色）」，出处以 prose + token
  变量名保留。
- **Verification**：`grep -rEn '#[0-9a-fA-F]{6}' src/pages src/components --include='*.vue' …` → 824 行（本行净减 1），ci.sh ratchet 绿。

### WAVE7 fixture — e2e/fixtures/w7_tiny_video.mp4（控制器全量回归发现，非评审清单）

- **Change**：本机有 ffmpeg（/opt/homebrew/bin/ffmpeg），按 brief 命令生成：
  `ffmpeg -f lavfi -i testsrc=duration=1:size=160x120:rate=10 -pix_fmt yuv420p -y
  e2e/fixtures/w7_tiny_video.mp4`（5400 字节，`file` 识别 ISO Media MP4，h264/yuv420p）。
  `cv-engine/.gitignore` 的 `*.mp4` 规则挡住普通 add，按库内先例
  （w8_tiny_video.mp4 同样被忽略但已跟踪）`git add -f` 入库。
- **Verification**：`npx playwright test e2e/wave7.spec.ts e2e/12-404.spec.ts
  e2e/16-manual.spec.ts`（MINNA_E2E_DATABASE_URL=postgresql+psycopg://Apple@127.0.0.1:5432/minna_e2e）
  → **11 passed**，其中 wave7.spec.ts:135（视频播完出引导卡）与 :174（audio
  ?item= 自动展开）此前因 ENOENT 必红，现均绿。global-setup 的 `psql -U postgres`
  复位语句仍失败——已知环境台账（B13 notes 如实说明 1），非本波改动，不影响结果。

## 闸门汇总（提交前全跑）

| 闸门 | 命令 | 结果 |
|---|---|---|
| 前端单测 | `npm test`（vitest） | **166/166 绿**（首次 165/166：钉数误减 3，修正后全绿） |
| 统一快闸 | `bash scripts/ci.sh` | **ALL GREEN**（Go race、inference、voice-agent、type-check+vitest+build、hex ratchet 824≤825、contracts 9 passed、docs index 0 missing、spec matrix 0 problems） |
| 指定 e2e | `npx playwright test e2e/wave7.spec.ts e2e/12-404.spec.ts e2e/16-manual.spec.ts` | **11 passed (9.7s)** |
| 工作树 | `git status` | 仅本波文件；gallery 二进制已两次还原，无 m1_*.png 等无关改动 |

## 提交

- 单提交：`fix(ui-align): final review wave — ratchet 825 + evidence + gallery hygiene + dead artifacts`
- 内容：I1（ci.sh）、I2（task-B13 notes + 三张 PNG + task-C1 notes 补记）、M1
  （ComingSoonPage 删除 + 三语死 key + router 注释 + i18nKeys 钉 1176）、M2
  （navItems/App/router 注释）、M3（LibraryPage 注释）、WAVE7 fixture（add -f）。
- 报告本文件位于 `.superpowers/sdd/plan/final-fix-wave-report.md`（该目录被
  `.superpowers/sdd/.gitignore` 整体忽略，不入库——与既有各任务报告一致）。

## 如实说明（偏离/备注）

1. **router B1 注释块**：brief 说 delete，实做为一行如实注释替代（保留 teaser
   目的地出处与 ComingSoonPage 下线记录，陈旧内容已全部移除）——本仓路由注释
   惯例浓，留一行比裸路由更一致；如需纯删除可再收。
2. **router/index.ts:45-46**（A2「C2 前用占位页顶住」）不在 brief 清单，但与
   navItems.ts:3 是同一句陈旧断言的另一处，随 M2 一并改写。
3. **i18nKeys 钉数**：首次按三语合计减 3（1174）导致 vitest 红，改为按单 locale
   减 1（1176）后绿——红→绿过程已在本报告留痕。
4. **ratchet 实测 824**：M3 改写 LibraryPage 注释行净减 1 行命中；HEX_BASELINE
   按 brief 固定 825（824 ≤ 825 绿）。
5. **C1 desktop 实拍状态**：按 brief 的 provisioning 链路（consent accept 后）得到
   的是已同意只读存档态（与既有 mobile readonly 图同状态），已写入 task-C1
   notes 补记，未擅自改抓未同意交互态。
6. **未重启任何服务**：5299 dev server 与 18118 api 全程复用；playwright harness
   按配置自起 5199 webServer 跑指定 e2e（配置行为，非重启既有服务）。
7. 未 push；未派子代理。
