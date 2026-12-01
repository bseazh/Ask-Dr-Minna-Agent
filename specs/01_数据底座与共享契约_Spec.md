# Spec 01：数据底座、共享契约与 Brain 护栏（Track A）

> 归属赛道：**Track A（底座与契约）** ｜ 对应波次：**Wave 0–1（全量前置）** ｜ 状态：**骨架与脱敏已完成，待切真实 PostgreSQL**

---

## 一、定位与修改边界

- **做什么**：搭建 PostgreSQL 18 核心业务表（16 表 + `job_queue`）、统一共享契约（`minna/shared/`）、双模 Adapter 接口（Local/Cloud 切换）、Caddy 双路由隔离、以及 `brain` 的安全与隐私脱敏护栏。
- **不做什么**：不写具体业务路由逻辑（归 Spec 02–07）。
- **独占修改目录**：`minna-core/alembic/`、`minna-core/minna/db/`、`minna-core/minna/shared/`、`minna-core/minna/api/app.py`、`minna-core/minna/brain/`、`deploy/call-minna.caddy`。
- **禁止修改目录**：`cv-engine/inference/`、`minna-core/minna/domains/*`（除非波次前统一更新契约）。

---

## 二、业务规则与不可违背红线

1. **全表租户预留**：除全局公共表外，所有业务表必须包含 `school_id` 字段（默认 `sz_pilot` / `mo_pilot`），为后续两校数据库层隔离预留。
2. **Brain 日志零隐私**：`ov_knowledge_latency.log` 与任何应用日志严禁落盘用户问句原文、音频或 Token，仅允许记录 `query_sha256`（前 16 位）与 `query_len`。
3. **账本只增不改**：`minute_ledger` 禁止任何 `UPDATE` / `DELETE` 操作，必须通过 `idempotency_key UNIQUE` 约束防重。
4. **双模 Adapter 零阻塞**：`STORAGE_BACKEND=local|cos`、`SMS_BACKEND=dev|tencent`、`KB_FALLBACK_MODE=local|selfhosted|strict`、`WECHAT_BACKEND=mock|oauth`，切换环境零改代码。
5. **免额外 Redis**：异步任务队列直接使用 PostgreSQL `job_queue` + `SELECT ... FOR UPDATE SKIP LOCKED`。

---

## 三、核心数据表清单（16 业务表 + 1 队列表）

| 域 | 表名 | 关键约束 |
| --- | --- | --- |
| 身份合规 | `schools`, `users`, `user_identities`, `consent_records`, `deletion_requests` | `users.phone_e164 UNIQUE`；`consent_records` 只增不改 |
| 知识内容 | `knowledge_assets`, `knowledge_versions`, `knowledge_reviews`, `media_catalog_items` | `license_source NOT NULL`；`reviewer_id != uploader_id` |
| 通话记忆 | `chat_sessions`, `chat_messages`, `action_plans`, `session_reports` | `chat_sessions` 区分 `created_at` 与 `first_utterance_at` |
| 账本安全 | `minute_ledger`, `payment_proofs`, `safety_alerts`, `audit_logs`, `job_queue` | `minute_ledger.idempotency_key UNIQUE` |

---

## 四、按部就班执行步骤

- [x] **Step 1（Wave 0）**：修复 `brain/app.py` 延迟日志脱敏（改 `query_sha256`）并建立 `minna/shared/{contracts,store,deps}.py`。
- [ ] **Step 2（Wave 1）**：在本机 PostgreSQL (`:5432`) 创建 `minna_dev` 库，初始化 `alembic/` 并编写首版 17 表迁移脚本。
- [ ] **Step 3（Wave 1）**：实现 `minna/db/session.py`（SQLAlchemy AsyncSession）与双模 Adapter 基类（`LocalFileStorage`、`DevOtpProvider`、`LocalKBFallback`）。
- [ ] **Step 4（Wave 1）**：将 `minna-core/minna/api/app.py` 在本地 `:18110` 持久化拉起，并验证 `deploy/call-minna.caddy` 双路由（`/api/v1/*` → `18110`，`/rt/*` → `18080`）。

---

## 五、强制自检测试（Test Plan）

| 用例编号 | 测试场景 | 预期结果 | 执行命令 |
| --- | --- | --- | --- |
| `T-01-01` | Brain 高危词短路拦截 | 输入「想死/自伤」秒级返回定稿紧急话术，不调外部 LLM | `./scripts/run_domain_tests.sh brain` |
| `T-01-02` | Brain 延迟日志零原文审计 | 触发一次检索后读取日志文件，不含 `query` 字段及任何原文，仅含 `query_sha256` 与 `query_len` | `./scripts/run_domain_tests.sh brain` |
| `T-01-03` | PG 迁移幂等性（Wave 1） | 连续执行 `alembic upgrade head`、`downgrade -1`、`upgrade head` 均成功且 17 表齐全 | `alembic upgrade head` |
| `T-01-04` | 服务探活与健康接口 | `GET http://127.0.0.1:18110/api/v1/health` 返回 200 且列出 6 大业务域 | `./scripts/verify_stage.sh wave1` |

---

## 六、阶段验收标准（Stage Gate）

- `./scripts/run_domain_tests.sh brain` **100% PASSED**；
- `verify_stage.sh` 中「Brain 日志零原文静态审计」为 **PASS**；
- Wave 1 结束时，本机 PostgreSQL `:5432` 17 张表全部就绪且 `:18110` 常驻监听正常。
