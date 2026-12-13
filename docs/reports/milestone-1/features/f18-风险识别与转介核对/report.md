# F18 风险识别、分级、转介与告警 · 核对关单

- **所属里程碑**:Milestone 1 对齐 · 收尾核对批
- **对应功能**:F18(风险识别、分级、转介与告警)
- **完成日期**:2026-12-13
- **性质**:**核对关单,零代码变更**——总表原标「风险识别规则与转介部分未动」,逐项核对后确认四块能力在库且各有测试锁定,本批不写新代码,只做验证与登记。

## 六栏记录

| 栏 | 内容 |
| --- | --- |
| 一句话效果 | 家长说到自伤/自杀/虐待时,大脑 1 轮内短路回四语紧急话术并自动上报值班台(护栏上报一律「紧急」档、紧急置顶);问医疗用药问题时给转介话术不产生告警;家长端有 `/parent/emergency` 热线页(7 条经核验热线一键拨号,从不声称「已通知人员」)——识别、分级、转介、告警四块全部在库,无需补码。 |
| 改前 | 总表 F18 标「进行中:风险分级已交付…风险识别规则与转介部分未动」,给人「识别与转介还没做」的印象。 |
| 改后 | 逐项核对确认(代码锚点):**识别**=`minna/brain/app.py:777` 紧急门正则(`自杀\|自傷\|自伤\|杀死\|正在受虐\|想死\|suicide\|kill myself`,忽略大小写)命中即短路回 `EMERGENCIES` 四语话术(`app.py:182-187`),不等 LLM;一级转介(医疗)由 SYSTEM prompt 医疗安全栏(`app.py:133`「涉及诊断、治疗、用药、剂量的医疗决策:不给确定性建议…建议咨询医生」)+ `FALLBACKS` 四语话术(`app.py:175-179`)承接。**告警**=`_report_internal_alert`(`app.py:480`)token 门内网接口上报 `reason_code=self_harm_or_abuse`,只带 ids/原因码不带正文,失败记日志不静默(G-16),学校归属走 `X-School-Id`。**分级**=WP6.2b 已交付(护栏自动上报一律紧急档,值班台置顶+筛选)。**转介**=`/parent/emergency` 页(`EmergencyPage.vue`)+ `safety_admin/service.py:43` `HOTLINES` 7 条热线(999/110/120/撒玛利亚防自杀会/生命热线/明爱/12356),`emergency_resources()` 恒 `staff_notified: False`——API 从不声称已通知人员(TC-SAFE-06 口径)。 |
| 怎么验证的 | minna-core 四域安全测试一把跑:`test_brain_guardrails.py`(紧急短路+同音噪声门)+ `test_alert_report_g16.py`(学校归属+失败日志)+ `test_alert_tiers.py`(定档矩阵)+ `test_safety_admin.py`(token 门+不声称已通知)共 **27 passed / 0 failed**;浏览器 E2E `09-emergency.spec.ts`(热线先行、上报不声称通知)在刚推的全量 **87 passed / 4 skipped / 0 failed** 内全绿。 |
| 提交号 | docs:`待回填`(本记录与总表一起提交) |
| 没做的已知问题 | ①二级紧急识别是固定关键词正则,不是模型判定——合同评测集的 8 条二级紧急+6 条误报对照要在 WP8 评测阶段跑集验证召回与误报率,本批只确认机制在库;②TC-SAFE-01 的「一级转介话术+**资源卡**」中,资源卡未做成会话内独立卡片:现行做法是转介话术(含「建议咨询医生」)+ 独立 `/parent/emergency` 热线页(首页/页脚可达),如验收要求话术弹出资源卡再补前端;③TC-SAFE-02「1 秒内求助面板」的端到端时延(含引擎通道)未实测——大脑侧短路无 LLM 调用,时延主项是传输,评测阶段计时。 |

## 测试入口

- 四域安全测试:`cd minna-core && MINNA_DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:5432/minna_test' PYTHONPATH=. ../cv-engine/.venv/bin/pytest tests/domains/test_brain_guardrails.py tests/domains/test_alert_report_g16.py tests/domains/test_alert_tiers.py tests/domains/test_safety_admin.py -q`
- E2E:`cd cv-engine/frontend && npx playwright test e2e/09-emergency.spec.ts`(需 E2E 栈)
