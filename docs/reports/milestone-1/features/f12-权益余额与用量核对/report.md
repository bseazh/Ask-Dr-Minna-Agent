# F12 权益余额与用量 · 核对关单

- **所属里程碑**:Milestone 1 对齐 · 收尾核对批
- **对应功能**:F12(权益余额与用量)
- **完成日期**:2026-12-13
- **性质**:**核对关单,零代码变更**——分钟账本与用量展示在 Wave 5-10 已交付,本批核对映射并登记证据。

## 六栏记录

| 栏 | 内容 |
| --- | --- |
| 一句话效果 | 每位家长每月 20 分钟面对面额度:计时从第一句话开始(不是从接通),支持暂停/恢复;剩两分钟时提醒一次且只提醒一次;通话结束按实计秒入账本(重复结束只扣一次、账本只追加不改);文字问答与网页语音免费不扣额度,数字人额度耗尽自动降级音频通道;首页分钟卡、通话页分钟徽章实时显示余额。 |
| 改前 | 总表 F12 标「未开始」。 |
| 改后 | 能力映射:额度常量 `MONTHLY_DEFAULT_SECONDS=20*60`/`TWO_MINUTE_WARNING_SECONDS=120`(`minna/shared/contracts.py:70-73`);计时与账本=`sessions_ledger` 域,`test_t05_01_timer_starts_on_first_utterance_with_pause_resume`(首句起表+暂停恢复)、`test_t05_02_two_minute_reminder_fires_exactly_once`(两分钟提醒恰好一次)、`test_t05_02b_reminder_after_balance_already_dropped`(余额已掉仍提醒)、`test_t05_03_double_finish_deducts_once_and_returns_same_entry`(重复结束只扣一次同条目)、`test_t05_05_l1_l2_free_and_zero_balance_degrades_to_audio`(L1/L2 免费+零余额降级音频)、`test_ledger_me_lists_append_only_entries`(账本只追加)、`test_pg_sessions_and_messages_persist_with_idempotent_finish`(Postgres 路径幂等)、`test_pg_state_machine_and_zero_balance_degrade`;前端=首页分钟卡(`wave10-full-modules.spec.ts`「parent home: cream header with minutes badge」,余额来自 `/auth/me`)、通话页 `avatar-call-minutes` 徽章、免费语音「不消耗每月 20 分钟面对面额度」徽章(`07-voice-page.spec.ts` zero deduction)。 |
| 怎么验证的 | 上述用例全部在刚推送的全量 minna-core **831 passed / 4 skipped / 0 failed** 与浏览器 E2E **87 passed / 4 skipped / 0 failed**(2026-12-13 实测)内。零新增测试,零代码改动。 |
| 提交号 | docs:`待回填`(本记录与总表一起提交) |
| 没做的已知问题 | ①月度重置按自然月,「家长中途加入按比例给额度」之类政策未实现(合同无此要求,登记备忘);②充值/付费核实通道在「付费核实与学校汇总」后台页(WP6.1 交付:凭据上传→审核→一次入账,重复审核 409),属于 F26/F14 记录范围,本表不重复展开;③提示音(两分钟提醒)在语音通道的播报时机由引擎侧控制,端到端真实播报时延无自动化断言。 |

## 测试入口

- `cd minna-core && MINNA_DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:5432/minna_test' PYTHONPATH=. ../cv-engine/.venv/bin/pytest tests/domains/test_sessions_ledger.py -q`
