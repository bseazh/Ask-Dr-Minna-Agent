---
name: minna-cloud-ops
description: Cloud-resident operations, self-diagnosis, OpenViking knowledge patrol, ledger reconciliation, and safe hotfix skill for the 4C4G Tencent Cloud production server (134.175.154.244). Always enforce 4C4G memory guardrails when operating on the cloud host.
---

# Ask Dr Minna · 腾讯云 4C4G 驻场蜂群运维 Skill（`minna-cloud-ops`）

本 Skill 专供运行在腾讯云 `134.175.154.244`（4C4G，Ubuntu，`tmux` 会话 `minna-swarm`）上的驻场 `cc-d` Agent 使用。

## 一、4C4G 内存与安全死律（严禁突破）

1. **禁止高内存构建**：
   - 严禁在云端直接执行 `npm run build` 或多浏览器并发 `npx playwright test`（前端产物统一由 `haizhao` 构建后同步至 `/srv/minna-test`）。
   - 如确需在云端编译 Go 引擎，**必须加 `-p 1`**（`go build -p 1 -tags livekit ...`），防止 4 核机负载飙高失联。
   - 保持开发态 `minna-tencent@frontend.service`（`vite`）处于 `disabled / inactive` 状态，静态页面由 Caddy 直接托管 `/srv/minna-test`。
2. **多租户共存保护**：
   - 本机 `Caddyfile` 同时承载 `hehaizhao.site`、`phone.hehaizhao.site` 等其他线上业务，仅允许修改 `call-minna.hehaizhao.site` 块，每次 `reload` 前必须执行 `sudo caddy validate --config /etc/caddy/Caddyfile`。
3. **凭据与隐私零泄露**：
   - 严禁打印 `/home/ubuntu/Project/Ask-Dr-Minna-Agent-private/*` 或 `/etc/minna/env` 中的密钥明文；日志巡检严禁落盘用户对话原文。

## 二、标准云端自检与排障动作

```bash
# 1. 全栈 12 项健康探活（含端口、DB、零原文审计、自建 OpenViking :1933、OV 网关 ov-gateway）
cd /home/ubuntu/Project/Ask-Dr-Minna-Agent-code && ./deploy/health_watchdog.sh --json

# 2. 核查主机内存与磁盘余量（确保 available > 900Mi）
free -h && df -h /

# 3. 核查自建 OpenViking 与知识库（多租户 Phase 1 起不再匿名直连 :1933——
#    可信模式下匿名检索会被 401 拒绝，书库与检索一律走业务 API 网关内部路由）
curl -s http://127.0.0.1:1933/health   # 只读：版本与 auth_mode（dev / api_key 两种模式都放行）
curl -s -H "X-Internal-Token: $MINNA_CORE_INTERNAL_TOKEN" \
     "http://127.0.0.1:18110/api/v1/internal/ov/knowledge/shelf?uri=viking://resources/parenting-books/"
curl -s -X POST -H "X-Internal-Token: $MINNA_CORE_INTERNAL_TOKEN" -H "Content-Type: application/json" \
     -d '{"query":"孩子发脾气","limit":3}' \
     "http://127.0.0.1:18110/api/v1/internal/ov/knowledge/search"

# 4. 每日分钟账本只读对账
./deploy/daily_reconcile.sh

# 5. 一键安全回滚至上一稳定版本
./deploy/deploy_tencent_full.sh --rollback
```
