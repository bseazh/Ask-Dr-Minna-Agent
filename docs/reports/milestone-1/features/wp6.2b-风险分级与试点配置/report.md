# WP6.2b 风险分级与试点配置(P7 + P6 + G-16/G-19)

- **所属里程碑**:Milestone 1 对齐 · WP6.2 第二批
- **对应功能**:F18(风险识别分级告警,本批完成分级部分)、F19(试点配置)
- **完成日期**:2026-12-13

## 六栏记录

| 栏 | 内容 |
| --- | --- |
| 一句话效果 | 安全告警按「紧急/需跟进/需留意」三档定档并紧急置顶,运营可按档位筛选;每所试点学校可配置时间窗、家长人数上限与暂停开关,暂停/过期/未开始只拦新通话与排队晋升,进行中通话不中断;大脑上报护栏告警带上学校归属,失败不再静默。 |
| 改前 | 告警只有状态(待认领/已认领/已归档)没有档位,值班按时间排序读;学校没有任何试点配置,无法限制人数或暂停接新;大脑上报告警 `school_id` 恒为空串、上报失败完全无日志(G-16);排队晋升不检查学校状态(G-19)。 |
| 改后 | 迁移 0008 给 `safety_alerts` 加 `tier`、给 `schools` 加 `pilot_started_at`/`pilot_ends_at`/`member_cap`/`paused`;写入时按规则定档(护栏或四类人身安全码→紧急,手动其他→需跟进,需留意档位保留未启用),值班列表紧急置顶+前端档位筛选 chip;`GET/PUT /api/v1/admin/schools/{school_id}/pilot`(仅运营)整份配置,起止日期成对必填且结束晚于开始,人数上限为家长账号注册上限(注册是唯一入口,达帽 403 `PILOT_MEMBER_CAP_REACHED`);`admit_session` 与排队晋升(G-19)都过试点门,拒新通话返回 `PILOT_PAUSED`/`PILOT_ENDED`/`PILOT_NOT_STARTED`,未配置学校不拦(向后兼容);brain `_report_internal_alert` 带 school_id(header `x-school-id` 经 minna-core 两个中继传入),失败记 error 日志(仅会话哈希+错误类型,不落正文)。 |
| 怎么验证的 | minna-core 全量 823 passed / 4 skipped / 0 failed(808 基线 + 新增 test_alert_tiers.py 4 例、test_pilot_config.py 9 例、test_alert_report_g16.py 2 例);7 处变异检查全部红→绿(insert_alert 改死档位、list_alerts 去置顶排序、admit 门摘除、晋升门摘除、注册 cap 摘除、brain 失败日志摘除、text 中继去 X-School-Id,各自锁定测试先红后绿);E2E 84 passed / 4 skipped / 0 failed(重启 18118 加载新代码);前端 `npm run type-check` 0 错;前后截图 5 张(见下)。 |
| 提交号 | feat:`087b497`(代码);docs:`待回填`(总表与 plan 回填) |
| 没做的已知问题 | ①「需留意」档位规则未接入轻信号规则,当前不自动产生,仅保留档位与筛选;②`tier` 的迁移回填 CASE 与 `tier_for` 是人工镜像,改规则要同步两处(persistence.py docstring 已注明);③引擎(Go)侧对话通道未带 `X-School-Id`,护栏告警的 school 归属目前只覆盖 text 与 summary 中继(登记为遗留,不影响家长触发告警——那条走业务 API 自带 school);④试点门的暂停/过期不给家长端专门文案,家长看到的是通用「无法开始通话」;⑤E2E 库家长已累积 3353 个,截图演示用 cap=9999,生产配置时应按真实规模设。 |

## 前后截图

截图均在同一 E2E 后端(18118,minna_e2e 库)、同一视口(1280×720)、同数据契约(2 条告警:先造医疗紧急=紧急档,再造其他=需跟进档)下采集:

- `before/alerts-no-tier.png` — 改前值班台:无档位列、无筛选,紧急告警靠后造的时间序恰好在前(排序契约未锁定);侧边栏无「试点学校配置」。
- `after/alerts-tier-full.png` — 改后值班台:档位列(紧急红/需跟进琥珀)、筛选 chip、紧急置顶(紧急先造仍排前);侧边栏新增「试点学校配置」。
- `after/alerts-tier-filter-followup.png` — 点「需跟进」chip 后只显示需跟进档。
- `before/pilot-absent.png` — 改前 `/admin/pilot` 路由不存在,页面空白(absent 证据)。
- `after/pilot-config.png` — 改后试点学校配置页:起止日期、人数上限(当前家长数 3356/9999)、暂停开关、整页说明(暂停只拦新通话,进行中不中断)。

## 测试入口

- 单元/接口:`cd minna-core && MINNA_DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:5432/minna_test' PYTHONPATH=. ../cv-engine/.venv/bin/pytest tests/domains/test_alert_tiers.py tests/domains/test_pilot_config.py tests/domains/test_alert_report_g16.py -q`
- 全量:`cd minna-core && MINNA_DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:5432/minna_test' ./scripts/run_domain_tests.sh all`
- 迁移:`cd minna-core && MINNA_DATABASE_URL=... .venv/bin/alembic upgrade head`(0008 已对 minna_test 与 minna_e2e 跑过)
- 前端:`cd cv-engine/frontend && npm run type-check`;E2E:`npx playwright test`
