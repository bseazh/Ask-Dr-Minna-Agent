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

## 2026-12-25 追加：周五批（D-F26-2 话术逐字钉制 / D-F26-1·2 学校汇总 CSV 重写 / RF4 阈值与人数上限封顶）

| 栏 | 内容 |
| --- | --- |
| 一句话效果 | 模板半边从「测试锁定零散」升级为「逐字钉制一套齐全」：两分钟提醒/继续收听/回访接续语/欢迎语逐字等于确认稿、紧急话术四语 ≤60 汉字且零「已通知」宣称、路由复用同一合同对象（`is` 同一性，分叉即红）——此前审计发现 EMERGENCY_COPY 等零断言、按变量比较的钉法会随常量漂移静默失效。汇总半边：导出 CSV 重写为 csv.writer+逐格公式转义（表头/9 列不变、正常数据逐字节等价），阈值/人数上限加 10 万封顶（超限 422、恰 10 万接受、留空语义不变）。 |
| 改前 | `EMERGENCY_COPY`、`TWO_MINUTE_REMINDER_COPY` 等固定话术无逐字断言（改文案不发红）；部分用 `== contracts.X` 按变量比较（常量改了测试跟着过）；sessions_ledger 路由若本地复制一份字符串无人察觉；学校汇总导出是 f-string 手拼 CSV（引号/逗号会破格式、`=cmd` 开头的学校编号落盘即公式）；阈值/人数上限无上限校验（10^9 照单入库）。 |
| 改后 | 新 `tests/domains/test_fixed_copy_pins.py`（8 例）：逐字断言 + `is` 同一性 + 四语字数/宣称词正则双查；`safety_admin/router.py` 导出改 `io.StringIO + csv.writer(lineterminator="\\n")` 逐格 `escape_csv_cell`；路由级常量 `MAX_ALERT_THRESHOLD`/`MAX_MEMBER_CAP`=100000，>上限 422 `INVALID_THRESHOLD`/`INVALID_MEMBER_CAP`。 |
| 怎么验证的 | 模块对测试 17 passed（minna_test_b）；钉制变异验证：改任一常量或往紧急话术加「已通知您」对应断言即红（docstring 载明变异步骤）；上限/转义各有接口级测试（10^9→422、恰 100000→200、`=cmd|rm_rf`/`-minus_school` 编号落盘带 `'`、JSON 汇总保留原始 id）；7 键证据卡 `D-F26-4` 真实运行改前 200 照单入库 vs 改后 422（psql 抽验库里只留 100000）。 |
| 提交号 | feat：ee022af（分支 feat/m1-day5-b，并入 feat/m1-day5-ops-eval=9ffbb8a）；docs：`待回填` |
| 没做的已知问题 | ①阈值 PATCH 与试点 PUT 成功路径零审计（谁改的阈值不可追溯，safety_admin 路由整体无 record_audit）登记 KI-45；②宣称词正则漏「已经报警/已经上报」等变体登记 KI-47；③话术运行时配置化、欢迎语最终逐字确认维持前次记录口径不变。 |

**证据**：`docs/reports/milestone-1/features/_day5-evidence/`（`D-F26-4` 键 × 改前/改后，改后观测值与 `test_threshold_upper_bound`/`test_member_cap_upper_bound` 断言逐条核对）；规格半边：`specs/safety-alerts` AC-SA-09 + `specs/brain` AC-BR-10。
