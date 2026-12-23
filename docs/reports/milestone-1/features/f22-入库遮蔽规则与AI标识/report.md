# F22 · 入库遮蔽规则与 AI 标识（D-F22-1 分隔符手机号 / D-F22-2 长数字误伤 / D-F22-3 put_memory 绕过 / 徽章三语锁定）

## 一句话效果

家长原话里的手机号不管怎么写（带横线、带空格、带 +86 前缀）都在入库前变成 `[已脱敏]`；学号/订单号不再被当成敏感号误伤，银行卡、澳门手机/固话、带 +852/+853 区号的号码各有专门规则照旧脱敏；大脑提炼的 facts/summary 也不再绕过脱敏；三个会话页的 AI 徽章文案三语逐字锁定、缺翻译时不再冒出裸 key。

## 改前

- **D-F22-1**：`138-1234-5678`、`138 1234 5678`、`+86 138 1234 5678` 原样入库——老规则只认连续 11 位数字，号码里出现分隔符就漏（改前 5 行实测漏 3 行）。
- **D-F22-2**：「≥7 位全脱敏」一条兜底规则同时是银行卡和澳门 8 位手机/固话的唯一防线：学号 `20250101`、12/15 位订单号被误伤成 `[已脱敏]`（改前 3/3 误伤），而试点学校在澳门——`+853 6123 4567`、`香港 +852 9123 4567` 反而漏（改前 2/7 漏）。
- **D-F22-3**：`put_memory` 的 facts（嵌套字典里的 `core_issue`/`key_facts`）与 summary 绕过脱敏，家长原话片段里的号码明文落 `session_memory`。
- **P11**：AI 徽章的 e2e 只写死中文，缺翻译时页面直接显示裸 key（如 `parent.aiBadge.label`），肉眼看是乱码。

改前卡（BASE=24c9a80 真实运行采集）：

![D-F22-1 改前：分隔符号码原样入库（5 行漏 3）](before/D-F22-1_phone_with_separators_stored_raw.png)

![D-F22-2 改前：学号订单号被误伤、澳门号码漏脱敏](before/D-F22-2_long_digit_ids_false_positive_macau_leak.png)

![D-F22-3 改前：facts/summary 明文落库](before/D-F22-3_put_memory_facts_not_redacted.png)

## 改后

- **D-F22-1**：`mobile` 规则吃下号内单空格/横线与 `+86` 前缀，整段一次替换；全角空格因 `\s` 的 Unicode 语义顺带覆盖；脱敏幂等。
- **D-F22-2**：删掉「≥7 位全脱敏」兜底；新增 `bank_card`（16–19 位）、`macau_mobile`（6 开头 8 位）、`macau_landline`（28/29 开头 8 位）、`hk_intl`（带 +852 前缀）；学号/订单号原样保留——「不再误伤」与「敏感号码照旧脱敏」两组测试同时绿才算过。
- **D-F22-3**：`put_memory` 的 facts 先过 `redact_pii_deep`（递归处理字典/列表的值，键不动，非字符串原样）、summary 先过 `redact_pii` 再截 1000 字符；家长端调用与引擎内部写入路由（`PUT /api/v1/internal/sessions/{id}/memory`）同路径覆盖。
- **AI 标识三语**：vitest 锁 `zh-CN`/`zh-TW`/`en-US` 三语 `aiBadge` 文案（非空、非裸键、locale 间不同）；e2e 三页（文字问答/网页语音/数字人通话）×三语断言「文案完全等于预期 + 全页无裸 key」，数字人页另锁「AI 生成」角标。

改后卡（本分支真实运行）：

![D-F22-1 改后：五种写法全部脱敏](after/D-F22-1_phone_with_separators_stored_raw.png)

![D-F22-2 改后：误伤 0/3、敏感数字 7/7 脱敏](after/D-F22-2_long_digit_ids_false_positive_macau_leak.png)

![D-F22-3 改后：facts 递归脱敏、非隐私值原样](after/D-F22-3_put_memory_facts_not_redacted.png)

## 怎么验证的

**本功能新增的测试**：

| 缺陷 | 测试 | 层 |
|---|---|---|
| D-F22-1 | `test_mask_phone_with_separators`（5 参数：hyphen/space/plus86-space/plus86-contiguous/plain） | security(minna-core) |
| D-F22-2 | `test_long_digit_ids_not_false_positive`（3 参数）+ `test_sensitive_numbers_stay_masked_without_long_digits`（7 参数）+ `test_redact_pii_is_idempotent_and_accepts_fullwidth_space` | security(minna-core) |
| D-F22-3 | `test_put_memory_redacts_facts_and_summary`、`test_internal_memory_write_endpoint_is_redacted` | security(minna-core) |
| 徽章三语 | `tests/unit/aiBadgeMessages.test.ts` 4 例 | unit(前端 vitest) |
| 徽章三语 | `e2e/wp6-ai-badge.spec.ts` 三页 3 例 + 三语 3 例（文案完全相等 + 无裸 key） | e2e |

**变异检查**（改坏→红→复原→绿）：

- D-F22-1：`[\s-]?` 改回 `-?` → 恰好两个空格参数红（space、plus86-space）→ 复原 8 passed。
- D-F22-2(a)：删 `bank_card` → card-19/card-16 两参数红；(b) 删 `macau_landline` → mo-landline 红 → 复原 19 passed。
- D-F22-3(a)：facts 的 `redact_pii_deep` 摘掉 → 两条测试红（明文号到 session_memory）；(b) summary 的 `redact_pii` 摘掉 → 同红 → 复原绿（80 passed 面回归）。
- 徽章：`aiBadge.label` 置空串 → vitest en-US 红；整个 `label` 键删掉 → type-check 不红（无 schema 类型约束，如实记录）但 vitest 红 → 复原全绿（84 vitest / type-check 0 错）。

**回归**（Task 15 收口时重跑）：

- 全量闸门（仓库根 `MINNA_DATABASE_URL=…minna_test ./scripts/ci.sh --full`，2026-12-23）：**exit 0，`=== CI gate: ALL GREEN ===`**——脚本 fail-fast（`set -euo pipefail`），任何一步红即中断；全部步骤绿，含 minna-core 全量域套件（捕获尾段：security 步 `112 passed`——本功能的 21 个脱敏用例都在其中逐行 PASSED、scripts 步 `30 passed`；minna-core 自 Task 10 的逐行计数 869 passed / 5 skipped / 0 failed 后零改动，本次闸内重跑绿）。
- 清单 10 条「已覆盖」用例聚焦重跑（映射 7 个测试函数）：`7 passed, 45 deselected in 1.11s`，本功能的 2 行见下表。
- e2e 回归三件套（`wp6-ai-badge` + `wp6-account-data` + `wp6-data-requests`）：**12 passed (25.9s)**——本功能占 `wp6-ai-badge` 6 例（三页徽章 + 三语三页）。
- 清单 F22 的 2 条「已覆盖」行逐条重跑全部 PASS：

| 清单行（Given→When→Then） | 测试 | 结果 |
|---|---|---|
| 家长输入 11 位手机号→入库前→替换为 [已脱敏] | `test_text_chat_transcript_is_masked_before_persist` | PASS |
| 无数字的普通文本→入库→原样保存不误伤 | `test_clean_text_is_stored_verbatim` | PASS |

- e2e：`wp6-ai-badge.spec.ts` 6 例（三页徽章 + 三语三页）全部通过——AI 徽章与账号数据页的端到端锁定即本清单「待写」行（en-US/zh-TW 徽章文案）的落地。

## 提交号

`5f1cbc8`（D-F22-1）、`d2802ae`（D-F22-2）、`6567fc7`（D-F22-3）、`70f736c`（徽章三语测试，零生产改动）；规格/证据共用 `61386df`、`6839787`、`49c754f`

## 没做的已知问题

- **KI-10**：脱敏规则已知边界（全部实测复现后才登记）——12–15 位与 20 位以上数字串原样保留（R6 设计如此）；带空格分组的卡号只脱敏前 8 位、尾部泄漏；双分隔符（`+86  138 …`）国家前缀漏出；3-4-5 分组整体不脱敏；裸 8 位香港号码（不带 +852）与学号不可区分、一律不脱敏；反向误伤：8 位且 6/28/29 开头的号码被当澳门号码脱敏。改任何一条都要先过两组对照测试。
- **KI-12①④**：家长手写的行动计划标题/详情（`action_plans`）入库不脱敏；18 位订单号仍按长度被当证件/银行卡脱敏。
- **KI-14(5)(6)(9)**：vitest `BARE_KEY` 正则首尾锚定，嵌在句子中间的裸 key 逃过检查；zh-TW「文件/檔案」用词不统一（后台知识库页与执行删除提示用「文件」，家长端其余用「檔案」）；`redact_pii(summary)[:1000]` 在第 1000 字符截断可能把一个词切成两半（化妆级）。
- **真机待验（人工验收 ACC-M5-07）**：家长在通话页向数字人口头报手机号（含带分隔符写法）后归档，转写与长期记忆里看不到完整号码——自动化只覆盖文本入库与提炼两条路径的真实运行，真机语音链路留人工验收，不冒充。
