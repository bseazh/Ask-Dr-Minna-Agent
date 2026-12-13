# F19 试点配置、八周、暂停退出 · 关单(Q-5 口径对齐)

- **所属里程碑**:Milestone 1 对齐 · 收尾核对批
- **对应功能**:F19(试点配置、八周、暂停退出)
- **完成日期**:2026-12-13

## 六栏记录

| 栏 | 内容 |
| --- | --- |
| 一句话效果 | 试点周期按裁决口径(Q-5)以「起止日期」表达,不单列周数;新学校行的人数上限默认 50(可改)——本次唯一代码变更是迁移 0010 给 `schools.member_cap` 加列默认值 50,补齐 WP6.2b「不填=不限」与裁决字面「默认 50」的偏差;暂停/过期/未开始拒新通话、进行中不中断、暂停仅运营可拨等已交付行为全部保持。 |
| 改前 | WP6.2b 交付的人数上限语义是「运营不填=不限」;Q-5 裁决字面是「人数上限默认 50、可改」——默认值缺失,新试点学校若运营漏配就处于无上限状态。 |
| 改后 | 迁移 `20261213_0010_member_cap_default_50.py`(`ALTER TABLE schools ALTER COLUMN member_cap SET DEFAULT 50`):今后新 INSERT 的学校行自动带 50 帽,运营可在试点配置页改;存量学校行与运营显式留空的行(NULL=不限)行为不变——纯增量、向后兼容,符合「迁移只加不改」。已配置的学校(如深圳试点,截图口径 9999)不受影响。 |
| 怎么验证的 | 新增测试 `test_member_cap_defaults_to_50_for_new_school_rows`(INSERT 无 cap 的学校行→查出 50,清理),`test_pilot_config.py` 10 passed;变异检查:把迁移 upgrade 摘成 pass → downgrade/upgrade 重放 → 新例红(`assert None == 50`)→ 还原迁移重放 → 复绿 10 passed;全量 minna-core 四段 **831 passed / 4 skipped / 0 failed**(基线 830 + 1);迁移 0010 已对 minna_test 与 minna_e2e 执行;全量 E2E 87 passed / 4 skipped / 0 failed(见总表口径)。 |
| 提交号 | feat:`f37dd37`(迁移 0010+测试 1 例);docs:`待回填`(本记录与总表/plan 一起提交) |
| 没做的已知问题 | ①「八周」:Q-5 裁决以起止日期表达试点周期,未要求单列周数字段,总表口径从「未单列」改为「按裁决不单列」;如客户后续要求按周展示进度,再加只读计算列即可;②「退出」=家长撤回同意退出试点,已由 F02 交付(撤回即删数据并吊销令牌),不在本批范围;③列默认值只约束新学校行,不回填存量——若运营希望某存量学校也按 50 帽,需在配置页显式填 50。 |

## 测试入口

- 试点配置:`cd minna-core && MINNA_DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:5432/minna_test' PYTHONPATH=. ../cv-engine/.venv/bin/pytest tests/domains/test_pilot_config.py -q`
- 迁移:`cd minna-core && MINNA_DATABASE_URL=... /Users/haizhao/project/minna/repo/cv-engine/.venv/bin/alembic upgrade head`(0010 已对 minna_test 与 minna_e2e 执行)
