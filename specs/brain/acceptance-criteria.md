# 验收标准（brain）

- **AC-BR-01**（BR-1）全部通道经 brain；直连大模型的代码路径不存在（契约：唯一 LLM 出口在 brain）。
- **AC-BR-02**（BR-2）噪声轮返回澄清且不消耗 LLM；澄清后下一有效轮正常；短答白名单直通并补槽位。
- **AC-BR-03**（BR-2）共情一轮后第二轮进入挖掘；状态不因噪声倒退。
- **AC-BR-04**（BR-3）检索两段 meta（searching→citations）；引用卡过脱敏（无 viking://、.md、英文 slug、emoji）。
- **AC-BR-05**（BR-4）多轮历史窗 ≤4 轮、每条 ≤500 字、parent→user 其余→assistant。
- **AC-BR-06**（BR-5）跨通道会话键一致（文字 header / 语音 metadata）。
- **AC-BR-07**（BR-6）F12 按注册日重置 / F18 先语义判定超时一律上报 / F19 含结束日次日 0 点拦——三条口径 **全部已实现（2026-12-24，分支 feat/m1-day4-risk-pilot-language），本规格不再持 RED 行**。实现归属按生产代码落位：F18 语义判定（C-2，brain/guideline_router `judge_emergency_risk` + brain/app 紧急门）行见 `specs/safety-alerts` 矩阵 AC-SA-04；F19 试点门行见同矩阵 AC-SA-07；F12 账本守卫与周期重置行见 `specs/calls-and-ledger` 矩阵 AC-CL-08/09。F14 硬删+二次确认一项已实现，移入 auth-consent 规格的 AC-AU-08（`specs/auth-consent/acceptance-criteria.md`），本规格不再追踪。
- **AC-BR-08**（BR-3）OpenViking 断连/402 降级到 local fallback，不 5xx。
- **AC-BR-09**（F23 三语一致，2026-12-24 实现）语言钉制契约：`X-Minna-Language` 头优先于 body `language` 字段（冲突以头为准）；粤语家长浏览器 locale 回落 zh-TW UI 字典、语音会话 pin 独立于 UI locale；三语（zh-CN/zh-TW/en-US）i18n 叶子键集合逐字节一致、无空值无裸 key（前端 `i18nKeys.test.ts` 递归比对）。
