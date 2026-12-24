# Task B3 证据说明 — consent（d08 / m05）对齐 + 称呼（nickname）+ 白屏修复

## 改前的问题（为什么要改）

1. **双语引文前言是参考稿没有的**：旧版页面顶部渲染 `summary_zh` + `summary_en` 两段引用块（`.summary-line`），参考稿 d08/m05 的页面就是「字标 → 大标题 → 三张卡 → 称呼输入 → 勾选框 → 同意按钮」，没有任何前言（diff-report §consent）。
2. **缺「称呼」输入（参考稿有）**：参考稿有「你希望 AI 分身怎么称呼你？」输入框（选填、≤12 字），旧版没有这个字段，后端也没地方存。本次全链路补上：前端输入 → `consent/accept` 带 `nickname` → 落库 → `consent/latest` 返回（B8 我的计划将用它问候家长）。
3. **勾选框文案不一致**：旧版是「我已阅读并同意这份免责声明。」，参考稿逐字是「我已阅读并同意以上关于 AI 使用和隐私的说明。」；三张说明卡的文案也按参考稿精简（旧版是后端 10 条长文按 3 卡分组渲染，参考稿是 3 句短文案 × 3 卡）。
4. **已同意白屏/重复表单 bug**：已同意的家长再访问 /consent 会重新看到整张表单（可再勾再提交，append-only 又插一条 accepted 记录）；brief 记录的更糟时序下还会闪现裸空白页。参考稿是静态稿没有这个问题——我们是真状态机，必须有「已同意」兜底态。证据：`before-desktop-consent.png` 与 `before-desktop-consent-already-accepted.png`（新注册未同意家长 vs 已通过 API 同意的家长访问 /consent）两张截图 **md5 完全相同**（a4ab5e51…）——说明改前「已同意」家长看到的和没同意的一模一样，页面没有任何已同意状态。

## 改了什么

- **前端**（`cv-engine/frontend`）：
  - `src/pages/parent/ConsentPage.vue` 按 d08/m05 重排：居中衬线字标 → H1「开始之前，请先读一读」→ 三张图标卡（icon-ai-head / icon-shield-lock / icon-people，文案逐字取 texts/d08，经 i18n 三语下发）→「你希望 AI 分身怎么称呼你？」输入（maxlength=12，选填）→ 逐字勾选框 → 「同意并继续」（未勾选禁用）。删双语前言与版本角标。
  - **已同意兜底卡**：`consent/latest` 带令牌返回 `accepted`，页面据此渲染「你已同意，可以开始使用」卡 + 「开始使用」按钮；本页所有跳转一律 `router.replace`（不再 push），杜绝 /parent ⇄ /consent 回跳环和裸空白。
  - `src/services/parentAuth.ts`：`acceptConsent(nickname?)` 发 `{ nickname }`；遇到 422（老后端严格形态）自动重发 `{}` 兜底（现行后端 `extra=ignore` 不会 422，此为纯保险，R8）。`ConsentLatest` 增加 `accepted` / `nickname`。
  - i18n：`parent.consent.*` 新增 9 个 key（三语同步），勾选框/H1 三语改成参考稿口径。
- **后端**（`minna-core`，ruling R8/R9）：
  - alembic `20261224_0015_users_nickname.py`：`users` 加 `nickname VARCHAR(40) NULL`（带 downgrade）；已应用到 minna_test、minna_e2e 两个本地库（psql 验证列存在）。
  - `consent/accept` 接受可选 `nickname`（service 层 trim + ≤12 校验，超长 400 NICKNAME_TOO_LONG，空串存 NULL）；撤回同意时一并清空（隐私级联删除）。`consent/latest` 保持公开，带有效令牌时附带 `accepted` + `nickname`（新增 `get_optional_actor` 依赖）。
  - OpenAPI 快照重新导出（ci 契约测试过了）。

## 对照图清单

| 文件 | 内容 |
|---|---|
| `before-desktop-consent.png` | 改前桌面 1440（A3 基线，未同意新家长）：双语前言 + 长文卡 + 无称呼输入 |
| `before-mobile-consent.png` | 改前移动 390（同上） |
| `before-desktop-consent-already-accepted.png` | 改前「已同意家长再访问 /consent」：与上一张 md5 相同（没有任何已同意状态） |
| `after-desktop-consent.png` | 改后桌面 1440（未同意新家长）：参考稿版式 + 称呼输入 |
| `after-mobile-consent.png` | 改后移动 390（scrollWidth=390，无横向溢出） |
| `after-desktop-consent-accepted.png` | 改后「已同意」兜底卡（你已同意，可以开始使用 + 开始使用按钮） |
