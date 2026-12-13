# F10 结束总结与会话记录 · 核对关单

- **所属里程碑**:Milestone 1 对齐 · 收尾核对批
- **对应功能**:F10(结束总结与会话记录)
- **完成日期**:2026-12-13
- **性质**:**核对关单,零代码变更**——结束总结与会话记录在既有波次已交付,本批核对映射并登记证据。

## 六栏记录

| 栏 | 内容 |
| --- | --- |
| 一句话效果 | 通话挂断自动生成会话报告(带风格判定,失败标失败不阻塞挂断、同一会话不重复生成、报告里没有原话手机号),家长在语音页看到结束报告卡(可复制、可再来一次),在「我的计划」页看到历史报告列表;对话原话入库前统一遮蔽,服务端归档支撑跨轮上下文与回访问候。 |
| 改前 | 总表 F10 标「未开始」。 |
| 改后 | **结束总结**=`plans_reports` 域:`create_report`/`latest_report_for_session`/`list_reports`(`minna/domains/plans_reports/service.py:196/227/239`),挂断触发(`test_t0604_report_is_generated_at_hangup_with_style_verdict`)、幂等(`test_report_trigger_is_idempotent_per_session`)、归属校验(`test_report_requires_an_owned_session`)、不落原话手机号(`test_report_never_persists_raw_phone_numbers`)、生成失败标 failed 不抛(`test_report_generation_failure_marks_row_failed_without_raising`,worker `report_gen.py`);前端语音报告卡 `voice-report-card`(复制/重来,`VoiceSessionPage.vue:559`)。**会话记录**=服务端归档(brain `app.py` FR-021/FR-022 持久化,fire-and-forget 不阻塞回答、无内部令牌整体关闭)+原话入库两处遮蔽(WP6.2a 已交付)+家长端「我的计划」页报告列表(`MyPlanPage.vue:29/249` reports 渲染)+回访问候从归档读计划(G-18,`test_t0602_opt_in_saves_and_greeting_uses_final_template`)。brain summary 通道为读回卡(读整段逐字稿,不走检索,降级文案按文字通道)。 |
| 怎么验证的 | 上述 plans_reports 用例全部在刚推送的全量 minna-core **831 passed / 4 skipped / 0 failed**(2026-12-13 实测)内;浏览器 E2E 87 passed 覆盖语音页报告卡渲染路径。零新增测试,零代码改动。 |
| 提交号 | docs:`待回填`(本记录与总表一起提交) |
| 没做的已知问题 | ①「我的计划」页报告列表没有直接断言其内容的 E2E(后端 list 接口与挂断生成链有 10 例锁定,前端列表渲染无专项用例)——如需补一条 `MyPlanPage` 报告项断言属小改动;②报告正文由 LLM 生成,质量(风格判定通过率)是评测集阶段指标,本批只验证机制;③对话记录导出(给家长下载)是 F09/F12 之外的数据权利通道,已由「账号与数据」页导出申请覆盖(WP6.1)。 |

## 测试入口

- `cd minna-core && MINNA_DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:5432/minna_test' PYTHONPATH=. ../cv-engine/.venv/bin/pytest tests/domains/test_plans_reports.py -q`
