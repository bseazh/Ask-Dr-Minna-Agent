# Spec 06：结束记忆确认、回访接续与报告风格校验（M7 + M8）

> 归属赛道：**Track E（记忆与风格）** ｜ 对应波次：**Wave 3** ｜ 前置依赖：**Spec 01、Spec 05**

---

## 一、定位与修改边界

- **做什么**：实现通话结束页、家长显式 opt-in 保存行动计划（可编辑/删除）、下次回访开场自动接续、异步生成对话后结构化报告、以及 Brain 输出的周博士表达风格校验。
- **不做什么**：未经家长显式勾选确认，**绝不自动保存任何行动计划**；报告生成绝不阻塞挂断响应。
- **独占修改目录**：`minna-core/minna/domains/plans_reports/`、`minna-core/minna/worker/report_gen.py`、`minna-core/minna/brain/prompts.py`、`minna-core/tests/domains/test_plans_reports.py`、`cv-engine/frontend/src/pages/parent/{CallSummaryPage,MyPlanPage}.vue`。

---

## 二、业务规则与不可违背红线

1. **显式 Opt-In 记忆（M7 P0）**：仅当 `opt_in_confirmed == true` 时才写入 `action_plans` 表；若家长拒绝保存，返回 `{saved: false}` 且数据库零写入。家长可随时在「我的记录/我的计划」编辑或删除。
2. **定稿回访开场接续（M8）**：存在有效行动计划时，下次开场自动拼装定稿接续语：「今天你想接着聊上次的{plan_title}，还是有别的事更想先聊？」。
3. **异步报告生成**：挂断后入队 `job_queue` 由 `worker/report_gen.py` 异步产出脱敏后的结构化会话摘要（核心困扰、共情肯定、下一步尝试），不影响挂断速度。
4. **周博士风格校验**：Brain 输出除现有黑名单正则（禁「已报警/保证治/服用毫克/我是周博士」）外，增加风格校验（先共情肯定再提一个具体问题、口语 ≤ 150–200 字、不贴标签、不给医疗诊断）。

---

## 三、核心接口契约

| 方法与路径 | 说明 |
| --- | --- |
| `POST /api/v1/plans` | 仅在 `opt_in_confirmed=true` 时保存行动计划 |
| `GET /api/v1/plans` / `PATCH /api/v1/plans/{id}` / `DELETE /api/v1/plans/{id}` | 我的行动计划查看、编辑与删除 |
| `GET /api/v1/plans/return-greeting` | 读取最新有效计划，生成下次回访定稿开场接续语 |
| `POST /api/v1/sessions/{id}/report` & `GET /api/v1/sessions/{id}/report` | 触发/查询对话后结构化报告与风格校验结果 |

---

## 四、按部就班执行步骤

- [x] **Step 1（Wave 0）**：完成 `domains/plans_reports/router.py` 骨架与单测。
- [ ] **Step 2（Wave 3）**：接入 PostgreSQL `action_plans` / `session_reports` 表与异步 `worker/report_gen.py`。
- [ ] **Step 3（Wave 3）**：在 `brain/prompts.py` 接入回访开场上下文注入与周博士输出风格校验规则。
- [ ] **Step 4（Wave 3）**：新建 `CallSummaryPage.vue`（展示时长、剩余分钟、行动计划保存开关）与 `MyPlanPage.vue`（查看/编辑/删除计划与历史报告）。

---

## 五、强制自检测试（Test Plan）

| 用例编号 | 测试场景 | 输入与操作 | 预期结果 |
| --- | --- | --- | --- |
| `T-06-01` | 拒绝 Opt-In 不落库 | 调用 `POST /api/v1/plans` 传 `opt_in_confirmed=false` | 返回 `saved: false`，`GET /api/v1/plans` 为空 |
| `T-06-02` | 确认 Opt-In 驱动回访语 | 保存「起床小游戏」后调用 `GET /api/v1/plans/return-greeting` | `has_saved_plan=true` 且 `greeting_zh` 含「起床小游戏」 |
| `T-06-03` | 编辑与删除计划 | `PATCH` 修改计划标题 → `DELETE` 删除 → 再查 `return-greeting` | 删除后 `has_saved_plan=false` |
| `T-06-04` | 对话后报告与风格校验 | 调用 `/sessions/{id}/report` | 返回结构化摘要且 `style_check_passed=true` |

**执行命令**：
```bash
cd github-repo/minna-core && ./scripts/run_domain_tests.sh plans_reports
```

---

## 六、阶段验收标准（Stage Gate）

- `./scripts/run_domain_tests.sh plans_reports` **全部通过**；
- 前端 `CallSummaryPage.vue` 与 `MyPlanPage.vue` `npm run build` 通过；
- 实测一次完整通话挂断 → 勾选保存计划 → 下次进通话自动说出回访接续语。
