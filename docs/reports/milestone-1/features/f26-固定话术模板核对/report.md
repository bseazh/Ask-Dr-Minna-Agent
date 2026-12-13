# F26 学校级汇总与模板 · 模板部分核对关单

- **所属里程碑**:Milestone 1 对齐 · 收尾核对批
- **对应功能**:F26(学校级汇总与模板)的「模板」半边;汇总半边(阈值+CSV)见 [wp6.1](../wp6.1-账号与数据/report.md)
- **完成日期**:2026-12-13
- **性质**:**核对关单,零代码变更**——「模板」即《01_产品与整体架构.md》6.5 固定话术模板(9 场景),逐场景对照现行实现后确认全部在库、关键确认稿逐字一致且有测试锁定。

## 六栏记录

| 栏 | 内容 |
| --- | --- |
| 一句话效果 | 6.5 合同的 9 个固定话术场景全部有实现与归属:两分钟提醒与合同 S02 确认原文逐字一致、回访接续语逐字断言锁定、二级紧急四语满足三条硬性要求(≤60 字/不声称已报警/不继续教学)、资料未覆盖与降级话术按语言组织;欢迎语支持环境变量运行时覆盖——无需补码,只登记「话术运行时配置化」一项差距。 |
| 改前 | 总表 F26 标「模板部分未开始」,给人话术模板还没做的印象。 |
| 改后 | 逐场景对照表(合同 6.5 → 现行实现):①欢迎(无计划)[建议]→`minna/shared/spoken_copy.py`(env `MINNA_WELCOME_TEXT` 可覆盖,注释注明转录自确认音频、试点前须客户逐字确认);②欢迎(有计划)[S02 确认顺序]→`contracts.py` `RETURN_GREETING_TEMPLATE`(Spec 06 逐字 pin,`test_plans_reports.py:86` 断言);③看不到上次内容[转述 S06]→回访块规则(无计划不带接续语,不逐字);④资料未覆盖[转述 S06]→`brain/app.py` `FALLBACKS` 四语;⑤信息不够[转述 S06]→SYSTEM「不索要个人资料」+状态机(语义实现);⑥一级转介[建议]→SYSTEM 医疗安全栏+FALLBACKS(「建议咨询医生」,与建议稿语义等价);⑦二级紧急[C14]→`EMERGENCIES` 四语(zh-CN 45 字,三条硬性要求全满足,`test_brain_guardrails.py` 锁定);⑧两分钟提醒[S02 确认原文]→`contracts.py` `TWO_MINUTE_REMINDER_COPY`——与合同原文**逐字一致**,voice hooks 测试锁定;⑨生成超时[建议]→`DEGRADES_BY_CHANNEL` 按通道按语言。语言维度:紧急/未覆盖/降级三组已四语字典;欢迎/回访/两分钟为确认中文单语——粤语/英语话术模板合同明文后置(01 文档 546 行「配置化设计已在 02 预留」)。 |
| 怎么验证的 | 逐字比对合同 6.5 表与 `contracts.py`/`spoken_copy.py`/`brain/app.py` 常量;S02 材料核对(`frontend-prototype/requirements/Spoken-copy-exact.md` v0.83 data-line 原文在库);测试锁定链:`test_plans_reports.py`(回访逐字断言)、`test_sessions_ledger.py:82/111`(两分钟提醒消费断言)、`test_brain_guardrails.py`/`test_brain_lang_and_degrade.py`(紧急/降级四语)——全部包含在刚推的全量 831 passed 里,零新增测试。 |
| 提交号 | docs:`待回填`(本记录与总表一起提交) |
| 没做的已知问题 | ①「模板按语言存在配置中」的**运行时配置化**只落地了欢迎语(env 覆盖),其余话术是代码常量——改文案要发版;合同同段要求「新增或改写文案须经 Dr Minna/法律审核」,在审核流程下代码常量+PR 审核可控,配置化(如管理端文案表)留待有真实改稿需求时再做;②欢迎语逐字稿文件注释自证「转录自原型音频、标点按转录、试点前须客户逐字确认」——S02 材料含回访等 data-line 原文但无欢迎词 DOM 字段原文,欢迎语最终确认仍悬;③「语音过渡」确认话术对应 `AUDIO_CONTINUE_COPY`(「我还在听,你可以接着说。」),不在 6.5 九场景表内,已随 voice hooks 测试锁定。 |

## 测试入口

- 回访逐字:`cd minna-core && MINNA_DATABASE_URL='...' PYTHONPATH=. ../cv-engine/.venv/bin/pytest tests/domains/test_plans_reports.py -q`
- 两分钟提醒:`... pytest tests/domains/test_sessions_ledger.py -q`
- 紧急/降级四语:`... pytest tests/domains/test_brain_guardrails.py tests/domains/test_brain_lang_and_degrade.py -q`
