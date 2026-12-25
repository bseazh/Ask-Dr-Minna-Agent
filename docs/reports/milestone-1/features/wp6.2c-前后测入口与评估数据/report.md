# WP6.2c 前后测入口与评估数据(P5 + P10,Q-4/Q-12 口径)

- **所属里程碑**:Milestone 1 对齐 · WP6.2 第三批
- **对应功能**:「新增|前后测入口」行(P5/Q-4)、F25(评估数据导出,P10/Q-12)
- **完成日期**:2026-12-13

## 六栏记录

| 栏 | 内容 |
| --- | --- |
| 一句话效果 | 试点窗内的家长在「账号与数据」页看到「成长测评」卡:可一键生成/重新生成前后测匿名参与码(12 位随机码,避开易混字符),明文只在生成时展示一次并附复制按钮;问卷链接是运营配置项(schools.pretest_url/posttest_url,未配置则不显示链接)。运营端新增「评估数据」页:各校家长数/会话次数/计费秒数/告警数/问卷参与数汇总,可导出去标识化 CSV(无 user_id、无原话),导出写入 eval_data_export 审计行。 |
| 改前 | 家长端没有任何前后测入口,问卷无法匿名发放;运营端看不到各校评估口径的汇总(学校汇总页只有运营计数,没有问卷参与数,导出也不含),评估要靠人工拼数据。 |
| 改后 | 迁移 0009:`schools` 加 `pretest_url`/`posttest_url`(NULL=家长卡隐藏链接),新表 `survey_participations`(UNIQUE(user_id,kind),只存 SHA-256 `code_hash`,CHECK kind IN ('pre','post'))。新域 `survey_eval`:`GET /api/v1/survey/status`(家长,回窗口+两码签发状态,永不回明文)、`POST /api/v1/survey/code`(家长,窗外/未配置 403 `SURVEY_WINDOW_CLOSED`;UPSERT ON CONFLICT 重生成=旧码失效;写入 `survey_code_issued` 审计且 detail 不含明文)、`GET /api/v1/admin/eval-data`(仅运营)、`GET /api/v1/admin/eval-data/export`(仅运营,CSV 列=school_id/school_name/parent_count/session_count/billable_seconds/alert_count/survey_participants,写 `eval_data_export` 审计)。窗口口径与试点门一致(started<=today<=ends;paused 不关测评窗,只拦新通话)。前端:AccountDataPage 第三张「成长测评」卡(窗内才显示,生成→一次性明文+复制→重新生成)、EvalDataPage(/admin/eval-data,汇总表+导出)、后台导航「评估数据」、三语文案齐备。 |
| 怎么验证的 | minna-core 全量 830 passed / 4 skipped / 0 failed(823 基线 + test_survey_eval.py 7 例);5 处变异检查全部红→绿(①UPSERT 改 DO NOTHING 不覆盖旧 hash→重生成失效测试红;②摘除窗口门→窗外 403 测试红;③摘除 export 审计→审计测试红;④CSV 加 user_id 列→去标识测试红;⑤eval-data 放开给家长→权限测试红),revert 后基线复绿;E2E 84 passed / 4 skipped / 0 failed(重启 18118 加载新域,迁移 0009 已对 minna_test 与 minna_e2e 执行);`npm run type-check` 0 错;前后截图 5 张(见下)。 |
| 提交号 | feat:`32cb072`(代码与截图);docs:`待回填`(本文件与总表/plan 一起提交后即为该提交) |
| 没做的已知问题 | ①问卷链接仍是占位配置(e2e 库演示值 example.com),真实问卷链接到位后由运营改 schools 两列即可,前端不改;②参与码「与账号对应关系加密保存」以 SHA-256 单向哈希落库实现——验证参与码时用同一哈希比对,反推不可行,但未做加密存储(可逆),Q-4 材料到位如要求可逆映射需再改;③window 检查与 pilot 门是两处独立 SQL,未抽公共函数(口径一致,已在两边测试锁定);④评估数据页没有分页/时间过滤,当前 2 所学校直出全量,学校多了要再加;⑤E2E 截图前后两 phase 各自注册了新随机家长(手机号不同),页面状态等价(全新账号、两张卡)。 |

## 前后截图

截图均在同一 E2E 后端(18118,minna_e2e 库)、同一视口(1280×720)、同数据契约(sz_pilot 试点窗 2026-12-01~2027-03-31、问卷链接为演示配置)下采集:

- `before/account-data-no-survey.png` — 改前家长「账号与数据」页:只有长期记忆、删除/导出两卡,无成长测评入口。
- `after/account-data-survey-card.png` — 改后新增第三卡「成长测评」:前测/后测两行、问卷链接(运营已配置时)、生成参与码按钮、一次性提示。
- `after/account-data-code-revealed.png` — 点击生成后:参与码明文(MJQYPY5EVMEC)+复制按钮、签发日期、按钮变「重新生成」。
- `before/eval-data-absent.png` — 改前 `/admin/eval-data` 路由不存在,页面空白(absent 证据)。
- `after/eval-data-table.png` — 改后后台「评估数据」页:侧边栏新导航项、各校汇总表(深圳试点 3437 家长/1312 会话/139200 计费秒/1 问卷参与——参与数与家长侧生成实时联动)、导出按钮。

## 测试入口

- 单元/接口:`cd minna-core && MINNA_DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:5432/minna_test' PYTHONPATH=. ../cv-engine/.venv/bin/pytest tests/domains/test_survey_eval.py -q`
- 全量:`cd minna-core && MINNA_DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:5432/minna_test' ./scripts/run_domain_tests.sh all`
- 迁移:`cd minna-core && MINNA_DATABASE_URL=... /Users/haizhao/project/minna/repo/cv-engine/.venv/bin/alembic upgrade head`(0009 已对 minna_test 与 minna_e2e 跑过)
- 前端:`cd cv-engine/frontend && npm run type-check`;E2E:`npx playwright test`

## 2026-12-25 追加：周五批（RF1 reviewer 放行 / RF2 窗口 +8 / RF5 频控与真实审计 / D-F25-1 CSV 转义 / 空导出钉 / 导出防连点）

| 栏 | 内容 |
| --- | --- |
| 一句话效果 | 评估数据面从「仅运营」放开为「运营+审核员」双角色（家长仍 403）；导出 CSV 每格过公式注入转义（`=HYPERLINK(...)` 校名落盘带 `'` 前缀）；问卷窗「今天」从裸 UTC 改为 UTC+8 校历日（UTC 深夜不再把窗内首日误关）；重生成参与码加 30 秒冷却（连点 429、首发豁免、跨 kind 独立）且审计如实区分首发/重生成；两种「空导出」可区分的行为补了测试钉；前端导出按钮加 in-flight 防连点。 |
| 改前 | reviewer 读评估数据被 403 挡住（与全库后台双角色惯例不一致）；校名带表格公式原样落盘（Excel 打开即执行）；survey 门与试点门用不同「今天」锚点（KI-23：UTC 16-24 点窗口错一天、套件抖动）；连点两次「生成参与码」秒出新码且审计把重生成谎报成首发（`regenerated` 恒 False）；空 schools 表的导出行为无测试钉；EvalDataPage 导出可连点重复触发下载。 |
| 改后 | `require_roles(OPS, REVIEWER)`（两端点）；`export_eval_csv` 逐格 `escape_csv_cell`（表头/7 列不变）；`survey_window` 默认 `today=_survey_today()`（UTC+8，与试点门同锚、独立实现不耦合）；四日边界经 `today=` 注入缝锚点无关钉死；迁移 `0016_survey_updated_at` + UPSERT 写 `updated_at` 作冷却钟 + `RETURNING (xmax = 0)` 判插入/更新（审计 `regenerated` 真实值，429 不写审计行、明文永不入审计）；`test_export_empty_school_list`（replica 会话 in-body DELETE FROM schools）；`EvalDataPage.vue` exporting ref + finally 清守卫。 |
| 怎么验证的 | 本文件六栏之外全量套件 955 passed / 5 skipped（minna_test_a，×2 遍防 UTC 抖动）；新增测试逐条钉死（reviewer 三角色矩阵、`=HYPERLINK`/`-` 转义格值、空导出两态+审计 0、today= 四边界+冻结 17:00 UTC 签发、5s→429/31s→200+审计序列 [False,False,True]、上限常量）；7 键改前改后证据卡真实运行（见下）；openapi.json 已重刷且 `--check` 过（「仅运营」→「运营/审核员」）。 |
| 提交号 | feat：be6a0c2（分支 feat/m1-day5-a，并入 feat/m1-day5-ops-eval=9ffbb8a）；前端防连点在 ee022af（feat/m1-day5-b）；文档/证据：`待回填`（本追加节与总表一起提交） |
| 没做的已知问题 | ①首发并发双击竞态（FOR UPDATE 锁不到不存在的行 → UNIQUE 冲突 500）登记 KI-42 不修；②评估导出审计 school_id=None 被兜底成 sz_pilot 登记 KI-43；③`/survey/*` 员工令牌不设防（require_consented_parent 只拦家长分支）登记 KI-44；④`eval_summary(school_id=…)` 死参数登记 KI-46；⑤前后测明文一次性展示与导出防连点的真机复验登记 ACC-M1-12 / ACC-M13-02（docs/07 v19）待验。 |

**证据**：`docs/reports/milestone-1/features/_day5-evidence/`（capture.py 默认拒守卫；`D-F25-1`/`reviewer`/`empty-export`/`D-PRE-1`/`D-PRE-3` 五键 × 改前 6440dfb@minna_base5_evidence(0015) / 改后 9ffbb8a@minna_evidence(0016)，改后观测值与测试断言逐条核对后再渲染；D-PRE-3/D-F26-4 两卡 psql 抽验一致）。规格半边：`specs/survey-eval/`（新建，AC-SE-01..07）。
