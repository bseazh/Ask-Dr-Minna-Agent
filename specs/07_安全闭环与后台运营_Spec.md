# Spec 07：紧急安全闭环、付费核实与学校汇总（M10 + M12 + M13 + M14）

> 归属赛道：**Track F（安全与后台运营）** ｜ 对应波次：**Wave 3** ｜ 前置依赖：**Spec 01、Spec 05**

---

## 一、定位与修改边界

- **做什么**：实现家长端紧急求助资源面板与触发上报（M10）、后台实时安全告警与认领处置闭环（M14）、一期人工付费凭证上传与后台核实入账（M12）、以及试点学校维度的脱敏聚合汇总（M13）。
- **不做什么**：一期不接入微信/支付宝自动支付回调；学校汇总报告**严禁包含任何单个家长或孩子的个人明细（PII）**。
- **独占修改目录**：`minna-core/minna/domains/safety_admin/`、`minna-core/minna/worker/data_purge.py`、`minna-core/tests/domains/test_safety_admin.py`、`cv-engine/frontend/src/pages/parent/EmergencyPage.vue`、`cv-engine/frontend/src/pages/admin/{Billing,Alerts,Schools}*.vue`。

---

## 二、业务规则与不可违背红线

1. **紧急提示真实性红线（M10/M14）**：高危事件触发后，前端立即展示定稿紧急话术与当地求助热线（CN 120/110、MO 999），同时写入 `safety_alerts (status=open, delivery_confirmed=false)`。**在后台值班人员真实认领前，前端返回 `show_notified_badge: false`，绝不允许显示「已通知」或「已报警」**。
2. **人工付费核实原子入账（M12）**：家长上传转账凭证截图（双模 COS/Local）→ 后台 `ops` 审核批准 → **同事务**将凭证置为 `approved` 并向 `minute_ledger` 写入一条 `event_type='manual_topup'`、`idempotency_key='manual_topup:<proof_id>'` 的入账流水；已处理凭证重复审核返回 `409`。
3. **学校报告仅聚合汇总（M13）**：按 `school_id` 仅统计 `parent_count`、`session_count`、`billable_seconds` 等汇总指标，绝不返回手机号、消息原文或行动计划内容。

---

## 三、核心接口契约

| 方法与路径 | 权限 | 说明 |
| --- | --- | --- |
| `GET /api/v1/emergency/resources` | 公开/已登录 | 返回定稿紧急话术与当地求助热线目录 |
| `POST /api/v1/emergency/trigger` | 家长 | 上报紧急安全事件，返回 `show_notified_badge: false` |
| `GET /api/v1/admin/alerts` & `PATCH /api/v1/admin/alerts/{id}` | `ops` / `reviewer` | 实时告警列表与认领（`acknowledged`）/ 归档（`resolved`） |
| `POST /api/v1/billing/proofs` | 家长 | 上传转账凭证截图与申请分钟数 |
| `POST /api/v1/admin/billing/proofs/{id}/verify` | `ops` | 人工核实批准（原子入账）或驳回 |
| `GET /api/v1/admin/schools/summary` | `ops` / `reviewer` | 按 `school_id` 聚合统计（无个人 PII） |

---

## 四、按部就班执行步骤

- [x] **Step 1（Wave 0）**：完成 `domains/safety_admin/router.py` 骨架与单测。
- [ ] **Step 2（Wave 3）**：接入 PostgreSQL `safety_alerts` / `payment_proofs` / `audit_logs`，联动 Brain 高危拦截自动创建告警。
- [ ] **Step 3（Wave 3）**：完善 `worker/data_purge.py` 承接 M2 撤回同意的异步物理清理任务。
- [ ] **Step 4（Wave 3）**：新建家长端 `EmergencyPage.vue`、`MyBillingPage.vue` 与后台 `/admin/alerts`（SSE/轮询弹窗）、`/admin/billing`、`/admin/schools`。

---

## 五、强制自检测试（Test Plan）

| 用例编号 | 测试场景 | 输入与操作 | 预期结果 |
| --- | --- | --- | --- |
| `T-07-01` | 紧急告警不虚标已通知 | 家长触发 `/emergency/trigger` → `ops` 查 `/admin/alerts` → 认领更新为 `acknowledged` | 触发响应 `show_notified_badge == false`；后台可见该告警；认领后 `delivery_confirmed == true` |
| `T-07-02` | 付费核实原子入账与防重 | 家长提交 30 分钟凭证 → `ops` 批准 → 再次批准同一凭证 | 第 1 次余额 `+1800s`；第 2 次返回 `409 PROOF_ALREADY_PROCESSED` 不重复入账 |
| `T-07-03` | 学校聚合汇总零 PII | `ops` 请求 `GET /api/v1/admin/schools/summary` | 仅含各 `school_id` 的汇总数字，响应体不含任何手机号或个人内容 |

**执行命令**：
```bash
cd github-repo/minna-core && ./scripts/run_domain_tests.sh safety_admin
```

---

## 六、阶段验收标准（Stage Gate）

- `./scripts/run_domain_tests.sh safety_admin` **全部通过**；
- 管理后台告警/付费/汇总三页 `npm run build` 0 报错；
- 实测一次通话触发高危词 → 前端弹出求助面板（无「已通知」字样）→ 后台 M14 实时收到并认领归档。
