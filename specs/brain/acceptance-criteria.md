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
- **AC-BR-10**（F26 固定话术逐字钉制，2026-12-25 实现）家长听到的每一句固定话术改为逐字断言（此前审计发现 EMERGENCY_COPY 等零断言、按变量相等比较的用法在常量漂移时静默失效）：两分钟提醒与继续收听（S02 确认稿原文）、回访接续语模板（Spec 06 逐字 + `brain/prompts` 再导出同一对象）、欢迎语逐字稿；紧急话术四语（zh-CN/yue/en/zh-Hant）每条 ≤60 汉字（en ≤200 字符）且不含任何「已通知」宣称（已报警/已通知/已联系/已经通知/已经联系/已上报及英文等价——AC-SA-01 红线的话术半边）；`contracts.EMERGENCY_COPY` 逐字且无宣称；sessions_ledger 路由必须以 `is` 同一性复用合同对象（路由本地字符串分叉即红）。
