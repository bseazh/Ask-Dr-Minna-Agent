---
name: minna
description: Unified Ask Dr Minna 4-Agent Swarm & Cloud Ops Skill. Orchestrates the 4 independent cc-d Agents on haizhao (0:main pure coordinator, 1:worker-be backend/OpenViking, 2:worker-fe frontend/E2E, 3:ops deploy/watchdog/Feishu) and the 2-window 4C4G cloud-lite Swarm on Tencent Cloud (134.175.154.244). Enforces strict role separation so main never writes code or runs deploys directly.
---

# Ask Dr Minna · 统一蜂群调度 Skill（`minna`）

本 Skill 替代旧的 `minna-swarm-dispatch`，是 **无头研发蜂群（`haizhao` · 真 4-Agent）** 与 **腾讯云 4C4G 驻场蜂群（`134.175.154.244` · `cloud-lite`）** 的唯一调度规范。

---

## 一、真 4-Agent 角色分工与铁律（彻底解放 `main`，让 `ops` 真干活！）

### 1. 无头机 `haizhao`（`SWARM_MODE=full` · 4 个独立 `cc-d` Agent）

| 窗口 | 代号 | 独占职责与目录 | 严禁越界红线 |
| --- | --- | --- | --- |
| **`0: main`** | `main` | **纯指挥官（Lightweight Coordinator）**：读 Spec、拆任务、并行 `dispatch be/fe`、收口合并分支、`dispatch ops` 发版与汇报、控制 `/clear` 防上下文膨胀 | **严禁亲手修改业务代码、严禁亲手跑 `npm run build` / Playwright / `deploy_tencent_full.sh` / 写飞书长报告！** 所有重活一律派给 `be` / `fe` / `ops`！ |
| **`1: worker-be`** | `be` | **后端 / 语音 / OpenViking 专家**：独占 `minna-core/`、`cv-engine/server/`、`cv-engine/inference/`，负责 API、DB、ASR/TTS/转写与 OpenViking 入库，完工跑通 `pytest` 并回报 commit SHA | 不改 `cv-engine/frontend/` 与生产部署流程 |
| **`2: worker-fe`** | `fe` | **前端 / UI / Playwright E2E 专家**：独占 `cv-engine/frontend/` 与 `docs/reports/screenshots/`，负责页面重构、三语、构建 `npm run build`、Playwright E2E 回归与高清截图，完工回报 commit SHA | 不改后端 Python/Go 代码与线上服务器配置 |
| **`3: ops`** | `ops` | **独立运维验收 Agent（`cc-d`）**：独占 `deploy/` 与线上运维，负责合并后跑 `./scripts/swarm_ctl.sh verify all`、`deploy_tencent_full.sh --yes` 上线腾讯云、远端 `health_watchdog.sh --json` 探活、4C4G 云端蜂群巡检、`lark-cli` 飞书图文汇报与进程/临时文件清理 | 不改业务前后端源码（若发版/探活发现业务 Bug，退回 `main` 派 `be`/`fe` 修） |

### 2. 腾讯云 `134.175.154.244`（`SWARM_MODE=cloud-lite` · 4C4G 轻量驻场蜂群）
- `0: main`（单常驻 `cc-d`，`NODE_OPTIONS=--max-old-space-size=384`）+ `1: ops`（零内存 Shell），配合 `minna-cloud-ops` Skill 执行线上只读巡检、热修与账本对账。

---

## 二、标准 4 步指挥循环（`0: main` 必须严格照此执行）

1. **新波次前先清上下文**：`./scripts/swarm_ctl.sh clear all`（同时清空 `be`、`fe`、`ops` 旧上下文，防止 auto-compact 退化）。
2. **并行派发研发轨**：
   ```bash
   ./scripts/swarm_ctl.sh dispatch be "按 specs/XX 完成轨 1 后端任务，跑通 pytest 后提交并回报 commit SHA"
   ./scripts/swarm_ctl.sh dispatch fe "按 specs/XX 完成轨 2 前端与 E2E 任务，跑通 npm run build + Playwright 并回报 commit SHA"
   ```
3. **合并后派发 `ops` 轨发版与飞书汇报**：
   - `main` 仅做 `git merge` 对齐 `main` 分支后，立即派活给 `3: ops`：
   ```bash
   ./scripts/swarm_ctl.sh dispatch ops "请执行四层体检、deploy_tencent_full.sh --yes 正式部署腾讯云、验证 health_watchdog 12/12 与线上 API 探活、并将截图与成果写入飞书文档，最后清理临时进程"
   ```
4. **巡检与云端穿透命令**：
   ```bash
   ./scripts/swarm_ctl.sh status                         # 巡检 4-Agent 状态
   ./scripts/swarm_ctl.sh bootstrap --recreate           # 彻底重启 4 个全新 cc-d 窗口
   ./scripts/swarm_ctl.sh --cloud status                 # 穿透查看腾讯云 4C4G 蜂群状态
   ./scripts/swarm_ctl.sh --cloud dispatch main "<指令>" # 穿透派活给腾讯云 4C4G 蜂群
   ```
