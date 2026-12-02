---
name: minna-swarm-dispatch
description: Schedule, monitor, dispatch tasks, clear context, and run verification across the 4-window full Swarm on haizhao (0:main, 1:worker-be, 2:worker-fe, 3:ops) and the 2-window 4C4G cloud-lite Swarm on Tencent Cloud (134.175.154.244, 0:main, 1:ops).
---

# Ask Dr Minna · Swarm 蜂群调度 Skill（双端自适应版）

## 一、双端拓扑映射

### 1. 无头服务器 `haizhao`（`SWARM_MODE=full` · 4 窗口研发蜂群）
| 代号 | `tmux` 窗口 | 职责 |
| --- | --- | --- |
| `main` | `0: main` | 主控 `cc-d`：全局统筹、审查合 PR、跑验收、发版与飞书汇报 |
| `be` | `1: worker-be` | 后端/引擎子 Agent `cc-d`：`minna-core` + `deploy` + `cv-engine/server` |
| `fe` | `2: worker-fe` | 前端/E2E 子 Agent `cc-d`：Vue 3 家长端/管理后台 + 三语 + Playwright |
| `ops` | `3: ops` | 运维与验收 Shell：查看服务日志、执行 `swarm_ctl.sh status / verify` |

### 2. 腾讯云 `134.175.154.244`（`SWARM_MODE=cloud-lite` · 4C4G 2 窗口轻量蜂群）
| 代号 | `tmux` 窗口 | 职责 |
| --- | --- | --- |
| `main` | `0: main` | 云端常驻 `cc-d`（加载 `minna-cloud-ops` Skill，Node 内存上限 384MB）：线上巡检、热修、OpenViking/账本核查 |
| `ops` | `1: ops` | 零开销运维 Shell：运行 `health_watchdog.sh`、`daily_reconcile.sh` |

## 二、标准调度命令（`./scripts/swarm_ctl.sh`）

```bash
./scripts/swarm_ctl.sh status                       # 查看本机蜂群状态
./scripts/swarm_ctl.sh clear all                    # 清理子 Agent 旧上下文
./scripts/swarm_ctl.sh dispatch be "<指令>"         # 派活给后端轨（cloud-lite 自动转 main）
./scripts/swarm_ctl.sh dispatch fe "<指令>"         # 派活给前端轨（cloud-lite 自动转 main）
./scripts/swarm_ctl.sh verify all                   # 运行四层阶段体检
./scripts/swarm_ctl.sh --cloud status               # 穿透查看腾讯云 4C4G 蜂群状态
./scripts/swarm_ctl.sh --cloud dispatch main "<指令>" # 穿透派活给腾讯云 4C4G 蜂群
```
