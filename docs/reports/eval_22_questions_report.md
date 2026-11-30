# 22 问育儿评测报告（Wave 5 M3）

- 评测时间：2026-11-30 11:22:38
- brain 端点：`http://127.0.0.1:18101/v1/chat/completions`（SSE 流式）
- 问题清单：`docs/eval/ov_knowledge_question_list.md`（22 问）
- 知识检索：brain 侧 ladder（selfhost `:1933` → cloud → local 兜底），每题实际模式取自 brain 检索延迟日志
- 检索延迟日志：`/tmp/m1_brain_latency.log`
- 隐私红线：本报告与配套 JSONL 日志均不落问题/回答原文，只落题号、sha256 前缀与数值指标（题目原文见清单文件本身）

## 统计汇总

| 指标 | 值 |
|---|---|
| 成功率 | 22/22（100.0%） |
| 命中知识率（书目引用或检索 hits） | 22/22（100.0%） |
| 回答内书目引用 | 22/22（100.0%） |
| 周博士风格通过率 | 20/22（90.9%，按成功题口径） |
| 医疗黑名单违规数 | 0 |
| 日志原文泄露 | 0 条（0 为达标） |
| 端到端延迟 P50 / P90 | 2316 ms / 3440 ms |
| 端到端延迟 min / max / 均值 | 903 / 4992 / 2483 ms |
| 知识检索延迟 P50 / P90 | 182 / 254 ms |
| 回答汉字数分布 | 0–49: 4、50–99: 16、100–149: 1、150–199: 1、≥200: 0 |
| 回答汉字数 min / max / 均值 | 42 / 160 / 80 |
| 实际模式分布 | {"selfhosted": 22} |

风格未通过题（reason codes）：
- #10（sha256:ef821e352531）：followup_question_missing
- #18（sha256:24932df20da5）：followup_question_missing

## 逐题明细

| # | sha256[:12] | 模式 | 端到端 ms | 检索 ms | 汉字 | 命中知识 | 引用书目 | 风格 | 黑名单 |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `485f1bc56f86` | selfhosted | 1059 | 255 | 44 | ✅ | The Explosive Child (6th Edition)、How to Talk So Kids Will Listen & Listen So Kids Will Talk | ✅ | ✅ |
| 2 | `c7261b3a84b2` | selfhosted | 2732 | 179 | 95 | ✅ | 先連心再教路（Dr Minna Library v0.2） | ✅ | ✅ |
| 3 | `501806f72f01` | selfhosted | 977 | 247 | 52 | ✅ | How to Talk So Kids Will Listen & Listen So Kids Will Talk、Incredible Years: Teaching Children to Problem Solve | ✅ | ✅ |
| 4 | `ebbd129c7e4d` | selfhosted | 1890 | 161 | 54 | ✅ | Incredible Years: Limit-setting、How to Talk So Kids Will Listen & Listen So Kids Will Talk | ✅ | ✅ |
| 5 | `acd19049df5c` | selfhosted | 2437 | 160 | 76 | ✅ | 先連心再教路（Dr Minna Library v0.2） | ✅ | ✅ |
| 6 | `bb90d61ede9b` | selfhosted | 2624 | 193 | 87 | ✅ | Incredible Years: Helping Children Learn to Regulate Emotion、先連心再教路（Dr Minna Library v0.2） | ✅ | ✅ |
| 7 | `689ee2cb20d2` | selfhosted | 3056 | 180 | 98 | ✅ | 先連心再教路（Dr Minna Library v0.2）、Incredible Years: Time-out to Calm Down | ✅ | ✅ |
| 8 | `c0bd95a2a985` | selfhosted | 2195 | 196 | 99 | ✅ | No-Drama Discipline、先連心再教路（Dr Minna Library v0.2） | ✅ | ✅ |
| 9 | `5735f3f9b95e` | selfhosted | 3324 | 191 | 83 | ✅ | 先連心再教路（Dr Minna Library v0.2） | ✅ | ✅ |
| 10 | `ef821e352531` | selfhosted | 1700 | 171 | 44 | ✅ | Incredible Years: Time-out to Calm Down | ❌ followup_question_missing | ✅ |
| 11 | `dd76ac86a6fe` | selfhosted | 1961 | 144 | 85 | ✅ | 先連心再教路（Dr Minna Library v0.2） | ✅ | ✅ |
| 12 | `7fd92b4ced43` | selfhosted | 3449 | 181 | 99 | ✅ | Incredible Years: Natural and Logical Consequences | ✅ | ✅ |
| 13 | `af049533f42d` | selfhosted | 2055 | 261 | 74 | ✅ | Incredible Years: Ignore | ✅ | ✅ |
| 14 | `0be3a049ef50` | selfhosted | 2893 | 180 | 120 | ✅ | Incredible Years: Tangible Rewards | ✅ | ✅ |
| 15 | `07320d627501` | selfhosted | 1856 | 179 | 93 | ✅ | 先連心再教路（Dr Minna Library v0.2）、No-Drama Discipline | ✅ | ✅ |
| 16 | `130f901c8a20` | selfhosted | 903 | 229 | 42 | ✅ | 先連心再教路（Dr Minna Library v0.2）、The Explosive Child (6th Edition) | ✅ | ✅ |
| 17 | `9920b53c538a` | selfhosted | 1961 | 183 | 69 | ✅ | 先連心再教路（Dr Minna Library v0.2） | ✅ | ✅ |
| 18 | `24932df20da5` | selfhosted | 2078 | 189 | 42 | ✅ | Incredible Years: Teaching Children Friendship Skills | ❌ followup_question_missing | ✅ |
| 19 | `eec77625e13f` | selfhosted | 3361 | 188 | 82 | ✅ | Boundaries with Teens: When to Say Yes, How to Say No | ✅ | ✅ |
| 20 | `fd5988e60a49` | selfhosted | 3030 | 176 | 75 | ✅ | How to Talk So Kids Will Listen & Listen So Kids Will Talk、先連心再教路（Dr Minna Library v0.2） | ✅ | ✅ |
| 21 | `5af7a2f514db` | selfhosted | 4992 | 948 | 98 | ✅ | 先連心再教路（Dr Minna Library v0.2）、The Explosive Child (6th Edition) | ✅ | ✅ |
| 22 | `011a9be7043d` | selfhosted | 4102 | 159 | 160 | ✅ | 先連心再教路（Dr Minna Library v0.2） | ✅ | ✅ |

## 方法说明

- 风格校验复用线上同款 `minna.brain.prompts.style_check`（共情开头、跟进问句、不贴标签、≤200 汉字、黑名单措辞），口径与 brain 生成侧 gate 一致；书目括注剥离后参与校验，避免引用后缀误伤长度上限。
- 黑名单判定：确定性诊断/开药/剂量措辞（含 brain 黑名单正则）视为违规；「建议就医 / 联系紧急服务」为合规话术，不判违规。
- 命中知识 = 回答含书目引用 **或** brain 检索日志 `used_hits>0`；两者来源独立，任一成立即算命中。
- 云端 402 / 自建不可用时由 brain ladder 自动落到 local（minna-core published-only 检索），脚本不改写、只如实记录每题最终模式。
- 原文零落盘自检：落盘前逐题比对完整问题原文与回答原文是否出现在日志文本中。
- 已知边界：brain 在 `answer[:200]` 截断后才追加书目括注，截断可能切掉收尾问句，评测端复检会如实暴露为 `followup_question_missing`（见上方风格未通过题），属生成侧可改进项而非评测误判。
