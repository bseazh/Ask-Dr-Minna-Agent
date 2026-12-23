# 验收标准（brain）

- **AC-BR-01**（BR-1）全部通道经 brain；直连大模型的代码路径不存在（契约：唯一 LLM 出口在 brain）。
- **AC-BR-02**（BR-2）噪声轮返回澄清且不消耗 LLM；澄清后下一有效轮正常；短答白名单直通并补槽位。
- **AC-BR-03**（BR-2）共情一轮后第二轮进入挖掘；状态不因噪声倒退。
- **AC-BR-04**（BR-3）检索两段 meta（searching→citations）；引用卡过脱敏（无 viking://、.md、英文 slug、emoji）。
- **AC-BR-05**（BR-4）多轮历史窗 ≤4 轮、每条 ≤500 字、parent→user 其余→assistant。
- **AC-BR-06**（BR-5）跨通道会话键一致（文字 header / 语音 metadata）。
- **AC-BR-07**（BR-6, RED 队列）F12 按注册日重置 / F18 先语义判定超时一律上报 / F19 含结束日次日 0 点拦——**口径已裁决未实现，测试先写（RED），实现后转 GREEN**。F14 硬删+二次确认一项已实现，移入 auth-consent 规格的 AC-AU-08（`specs/auth-consent/acceptance-criteria.md`），本规格不再追踪。
- **AC-BR-08**（BR-3）OpenViking 断连/402 降级到 local fallback，不 5xx。
