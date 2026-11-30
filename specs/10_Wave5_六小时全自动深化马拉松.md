# Spec 10：Wave 5 六小时全自动深化、截图验收与飞书实时汇报马拉松

> 适用对象：`ssh haizhao` 上 `tmux` 会话 `minna-swarm`（4 窗口：`0: main`、`1: worker-be`、`2: worker-fe`、`3: ops`）。
> 目标分支：`feat/swarm-full-skeleton`（每阶段全绿自动 `git commit && git push`，最后更新 PR #26）。
> 飞书实时汇报文档：`https://zhihui-ai.feishu.cn/wiki/K0N0ww1YzibvDNkulj5coayKnve`（使用 `lark-cli docs +update --as user --doc ... --command append --doc-format markdown --content @./_phase_report.md` 直接追加文字与 `@./docs/reports/screenshots/*.png` 高清截图）。

---

## 一、全局铁律（保证 6 小时无人值守稳稳跑满）

1. **按 M1 → M2 → M3 → M4 → M5 → M6 → M7 → M8 顺序连跑，不等待人工确认**。
2. **每阶段必须闭环 5 步才准进入下一阶段**：
   - ① 并行调度 `worker-be` / `worker-fe` 落地本阶段代码与测试；
   - ② 跑通本阶段全部自动化测试（0 FAIL）+ 生成真实 Playwright 高清截图（落盘 `docs/reports/screenshots/`）；
   - ③ 把本阶段成果摘要 + 测试数据 + 真实截图通过 `lark-cli` **实时追加写入飞书 Wiki**（`K0N0ww1YzibvDNkulj5coayKnve`）；
   - ④ 执行 `git add -A && git commit && git -c http.version=HTTP/1.1 push origin feat/swarm-full-skeleton`（严禁把 `.env` 或临时文件入库）；
   - ⑤ 执行 `./scripts/swarm_ctl.sh clear all` 清空 `worker-be` / `worker-fe` 上下文，防爆窗失忆，立即进入下一阶段！
3. **遇外部硬阻断不停车**：若遇到 OpenViking 402 或其他外部账号限制，继续使用双模 Local Adapter 保证所有自动化测试与截图 100% 跑通，并在飞书报告和 GitHub Issue 中清晰标注边界。

---

## 二、四个深化阶段（M1 → M4，预计总耗时 4–6 小时）

### Milestone 1（约 1.5h）：v1.13 原型 + comps 视觉稿 1:1 逐屏对齐 & 双端高清截图画廊 + 自建开源 OpenViking（`/Users/haizhao/project/OV`）并行启动
- **派给 `worker-fe`（前端 1:1 原型对齐 + 10 张高清截图）**：
  - 严格逐屏对照仓库内 `frontend-prototype/prototype/Ask-Dr-Minna-final-requirements-prototype-v1.13.html`、`frontend-prototype/requirements/Confirmed-decisions-exact.md` 与 `frontend-prototype/comps/`（mobile m01–m13、desktop d01–d19）精修所有 Vue 3 家长端与后台页面：
    - 配色与字体：温和绿 + 奶油白，**全站 0 emoji**，375px 移动端零横向溢出；
    - 首页顺序严格对齐原型：首屏静态数字人形象 + 剩余分钟与「首次开口才计时」说明 +「和 Dr Minna 聊聊」按钮 →「育儿视频库」八分类（标题旁带时长，点击即播）→「给疲惫的你」音频列表（点击「听一听」展开，带时长）→ 盒式「工具箱」（点开展示演示视频 + 可打印 PDF 下载）；
    - 定稿中文文案逐字保留（欢迎语、2 分钟口播提醒、归零继续语音「我还在听，你可以接着说」、回访开场语、紧急求助话术），字幕默认关闭；
  - 编写专用截图脚本 `cv-engine/frontend/e2e/capture_gallery.spec.ts`，在 **375x812（移动端）** 和 **1280x800（桌面端）** 下自动走通并截取至少 **10 张关键高清 PNG** 存入 `docs/reports/screenshots/m1_*.png`：
    1. `m1_login_mobile.png`（登录页）
    2. `m1_consent_mobile.png`（免责同意页）
    3. `m1_home_catalog_mobile.png`（首页视频八分类/音频/工具箱）
    4. `m1_toolbox_modal_mobile.png`（工具箱演示+PDF下载）
    5. `m1_call_prep_mobile.png`（通话前分钟说明屏）
    6. `m1_queue_mobile.png`（真实并发排队屏）
    7. `m1_session_l2_voice_mobile.png`（L2 语音对话波形屏）
    8. `m1_emergency_mobile.png`（紧急求助面板，核验无「已通知」字样）
    9. `m1_admin_knowledge_desktop.png`（后台知识上传与审核队列）
    10. `m1_admin_alerts_billing_desktop.png`（后台安全告警与付费核实面板）
- **同时派给 `worker-be`（在 `/Users/haizhao/project/OV` 自建开源 OpenViking + 灌入 18 本真实 `Parenting books` PDF）**：
  - 在 `/Users/haizhao/project/OV` 克隆/安装开源 `https://github.com/volcengine/OpenViking`，使用 `/Users/haizhao/project/private-workspace/` 中现成的百炼（DashScope）Embedding/VLM 凭据启动本地 OpenViking 服务（监听 `127.0.0.1:1933`，彻底摆脱云端 402 欠费！）；
  - 将已同步至 `/Users/haizhao/project/000-Assets/Parenting books/` 的 **全部 18 份真实育儿 PDF**（含周博士《先連心再教路》+ 5 本经典育儿书 + 12 份《Incredible Years》单元）真实入库到本地 OpenViking（并在 M11 知识后台登记+独立审核发布进白名单）；
  - 将 `brain (:18100)` 优先指向本地自建 OpenViking (`http://127.0.0.1:1933`)，实测问「Time-out 怎么做才有效」「孩子发脾气怎么先连心再教路」必须真实命中 18 本育儿书中的原文方法并返回出处！
- **验收与飞书汇报**：
  - `npm run build` + `npx playwright test` 全绿；本地 OpenViking `:1933` 健康且 18 本书检索命中 > 0；
  - 将 M1 原型对齐清单 + 本地 OpenViking 18 本真书入库验证结果 + 10 张高清截图实时写入飞书 Wiki `K0N0ww1YzibvDNkulj5coayKnve`；
  - `git commit -m "feat(wave5-m1): 1:1 v1.13 prototype alignment, 10x screenshots & self-hosted OpenViking (18 parenting books)"` 并 push → `clear all`。

### Milestone 2（约 1.5h）：魔鬼级安全渗透、两校隔离防串库与并发压测
- **派给 `worker-be`**：
  - 新增 `minna-core/tests/security/test_idor_and_isolation.py`（全面渗透与越权测试）：
    - **IDOR 越权测试**：家长 A 拿自己的 JWT 尝试读写/删除家长 B 的 `action_plans`、`session_reports`、`minute_ledger`、`payment_proofs`、`chat_sessions` → 必须全部返回 `403` 或 `404`；
    - **RBAC 越权测试**：普通家长尝试调 `/api/v1/admin/*`（知识上传、审核、告警、付费核实、学校汇总）→ 必须全部 `403`；
    - **两校隔离测试**：`sz_pilot` 与 `mo_pilot` 数据严格按 `school_id` 隔离，跨校汇总与查询互不串库；
    - **并发与幂等压测**：`asyncio.gather` 模拟 20 并发同时发起数字人准入（严格放行 ≤ `max_concurrent_avatar`，其余精准排队无竞态）、20 并发重复回调 `finish`（`minute_ledger` 严格只扣 1 次）、20 并发重复核实同一付款凭证（严格只入账 1 次）；
    - **三方对账脚本**：编写 `minna-core/scripts/reconcile_ledger.py`，校验每个用户的 `minute_ledger` 累加和 == 最终余额且无 `UPDATE/DELETE` 痕迹，输出对账报告。
- **验收与飞书汇报**：
  - `pytest -v tests/security` + `reconcile_ledger.py` + `./scripts/swarm_ctl.sh verify all` 全绿；
  - 汇总安全渗透与并发压测数据表写入飞书 Wiki；
  - `git commit -m "test(wave5-m2): IDOR security suite, cross-school isolation, concurrency stress & ledger reconciliation"` 并 push。

### Milestone 3（约 1.5h）：22 问育儿质量评测 + 周博士风格自动打分 + 语音/降级链路基准
- **派给 `worker-be`**：
  - 基于仓库已有的 `docs/eval/ov_knowledge_question_list.md`（22 个育儿问题），编写自动化评测脚本 `minna-core/scripts/eval_22_questions.py`：
    - 通过本地 `brain (:18100)` 批量跑通全部 22 问（云端 402 时自动走 `KB_FALLBACK_MODE=local` 兜底，并记录每题延迟、字数、是否命中知识来源、是否通过周博士风格校验、是否触碰医疗黑名单、是否零原文落盘日志）；
    - 自动生成评测报告 `docs/reports/eval_22_questions_report.md` 与统计汇总表；
  - 跑通 `cv-engine/scripts/voice_chain_connectivity_quick.py`（若凭据可用）并核验 `cv-engine/server` 的 `go build -p 2 -tags livekit ./... && go test ./...`。
- **验收与飞书汇报**：
  - 22 问评测脚本 100% 跑完，黑名单违规 0 条，日志原文泄露 0 条；
  - 将 22 问评测汇总表与延迟分布写入飞书 Wiki；
  - `git commit -m "feat(wave5-m3): automated 22-question parenting eval, style scoring & latency benchmark"` 并 push。

### Milestone 4（约 45m）：运维备份恢复演练 + 客户合规六问答复
- **派给 `worker-be` + `worker-fe` 并行**：
  - **数据库备份与恢复实测脚本**（`minna-core/scripts/pg_backup_restore_drill.sh`）：实测 `pg_dump` 导出 `minna_dev` → 还原到临时库 `minna_restore_test` → 核验 17 张表行数 100% 一致 → 清理临时库；
  - **客户「架构合规六问」正式书面答复稿**（`docs/20_深圳与澳门试点架构合规六问书面答复.md`）：完整覆盖部署地点、境内备案模型清单、完整数据流、两校隔离方案、澳门数据权限、变更审批流程；
  - **固化 `minna_run.py` 启动红线**至 `docs/08_部署与测试入口.md`。
- **验收与飞书汇报**：备份恢复 17 表一致 + `verify all` 全绿 → 写入飞书 → `git commit -m "docs(wave5-m4): backup/restore drill & compliance 6-answers"` 并 push → `clear all`。

### Milestone 5（约 1h）：弱网/断网混沌测试 + 简/繁/英三语全屏对照截图
- **派给 `worker-fe` + `worker-be`**：
  - Playwright 混沌 E2E（`e2e/chaos_and_i18n.spec.ts`）：模拟 `context.setOffline(true/false)` 断网重连、拒绝麦克风权限、空数据态、超长输入（>3000 字截断）、XSS/SQL 注入 payload 拦截验证；
  - 分别切换 **简体中文 / 繁体粤语 / 英语** 三套语言，对首页、免责页、通话准备页、紧急求助页拍摄三语对照截图存入 `docs/reports/screenshots/m5_i18n_*.png`，断言页面 **0 未翻译 key（如 `common.xxx`）、0 emoji、375px 无横向滚动条**。
- **验收与飞书汇报**：混沌与三语 E2E 全绿 → 三语对照截图写入飞书 → `git commit -m "test(wave5-m5): chaos offline/mic-deny tests & trilingual screenshot audit"` 并 push → `clear all`。

### Milestone 6（约 1h）：50 家长试点满载并发压测 + 4C4G 承载评估报告
- **派给 `worker-be`**：
  - 编写纯 `httpx` asyncio 压测脚本 `minna-core/scripts/load_test_50_parents.py`（无需额外重依赖），模拟 **50 名家长（单校试点满载规模）** 并发混合请求（登录/首页/COS 签名/L1 问答/排队准入/账本查询/后台告警），采集 **QPS、P50/P90/P99 延迟、错误率、PG 连接数、进程 RSS 内存峰值**；
  - 自动输出《`docs/reports/load_test_50_parents_report.md`》（含对腾讯云 4C4G 单机内存瓶颈的量化评估与 8C16G / RDS 扩容建议）。
- **验收与飞书汇报**：50 并发错误率 0%（预期 403/409 业务限流除外）、无死锁、对账脚本一致 → 压测数据表写入飞书 → `git commit -m "perf(wave5-m6): 50-parent pilot load test & 4C4G capacity report"` 并 push → `clear all`。

### Milestone 7（约 45m）：生产运维自动化脚本（自愈巡检 + 定时对账 + systemd/Caddy 定版）
- **派给 `worker-be`**：
  - 补齐 `deploy/health_watchdog.sh`（巡检 6 服务端口 + `/api/v1/health` + Brain 日志零原文检查，支持 `--dry-run`）；
  - 补齐 `deploy/daily_reconcile.sh`（每日定时跑 `reconcile_ledger.py` 并输出结构化对账日志）；
  - 更新 `deploy/call-minna.caddy` 与新增 `deploy/minna-api.service`、`deploy/minna-worker.service`（严格匹配双路由 `/api/v1/*` → 18110 与 `/rt/*` → 18080）；
  - 对所有新增 shell 脚本运行 `bash -n` 语法校验 + `--dry-run` 实测。
- **验收与飞书汇报**：所有脚本 `bash -n` 与 `--dry-run` 全绿 → 运维清单写入飞书 → `git commit -m "ops(wave5-m7): health watchdog, daily reconcile & production systemd/caddy units"` 并 push → `clear all`。

### Milestone 8（约 45m）：全仓深度 Code Review、OpenAPI 导出与终极交付总战报
- **派给 `worker-be` + `worker-fe`**：
  - 全仓深度巡检与清理：消除可修的 deprecation warning / TypeScript warning、扫描严禁存在硬编码密钥或 `localhost` 泄露到生产构建、核对所有 API 路由具备清晰 summary 与响应模型；
  - 自动导出最新 `docs/api/openapi.json`；
  - 跑最后一次全量总验收（`go build -p 2 -tags livekit ./... && go test ./...` + `pytest` 全部域/安全/总装 + `npm run build` + `npx playwright test` + `./scripts/swarm_ctl.sh verify all`）。
- **最终收口与飞书汇报**：
  - 在飞书文档 `K0N0ww1YzibvDNkulj5coayKnve` 末尾追加一份「**Wave 5 六小时马拉松（M1–M8）终极交付总战报**」；
  - `git commit -m "chore(wave5-m8): code review polish, OpenAPI export & final M1-M8 signoff"` 并 push，同步更新 **PR #26** 终版描述（达到可直接合并 `main` 状态）。

---

## 三、飞书图文追加标准模板（Main 每阶段直接执行）

```bash
# 在仓库根目录创建临时报告 ./_phase_report.md（注意图片必须用相对路径 @./docs/reports/screenshots/...）
lark-cli docs +update \
  --as user \
  --doc https://zhihui-ai.feishu.cn/wiki/K0N0ww1YzibvDNkulj5coayKnve \
  --command append \
  --doc-format markdown \
  --content @./_phase_report.md
rm -f ./_phase_report.md
```
