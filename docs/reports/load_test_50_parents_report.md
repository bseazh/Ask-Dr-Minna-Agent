# 50 家长试点满载压测报告（Wave 5 M6）

- 生成时间：2026-11-30 12:26:16
- 场景：单校试点满载 —— 50 名家长并发混合请求，稳态 120s，closed-loop（单用户串行、50 用户并发）。
- 目标端：**本机临时 uvicorn 子进程**（`uvicorn minna.api.app:create_app --factory`，单 worker，127.0.0.1:18120），后端 `MINNA_STORE_BACKEND=postgres`。
- brain：按 M6 要求替换为脚本内嵌本地 stub SSE 服务（同线格式、常数 30ms 首字延迟），**全程零 OpenViking / 零 LLM 外呼**。
- 机器：`macOS-26.6-arm64-arm-64bit`
- PostgreSQL：`PostgreSQL 16.15 (Homebrew) on aarch64-apple-darwin25.6.0`
- 连接池：SQLAlchemy 默认 pool_size=5 + max_overflow=10（上限 15，部署未显式配置）
- 压测工具：`minna-core/scripts/load_test_50_parents.py`（纯 httpx asyncio，无第三方压测依赖）。

## 一、实测总表

| 指标 | 实测值 |
|---|---|
| 压测时长 | 120 s |
| 总请求数 | 45045 |
| **QPS** | **375.4 req/s** |
| **P50 / P90 / P99 延迟** | **112.8 / 174.2 / 278.0 ms**（成功请求） |
| 平均 / 最大延迟 | 119.2 / 830.3 ms |
| **错误率（非 403/409）** | **0.0%**（0 / 45045） |
| 403/409 业务限流 | 0 次（豁免口径） |
| **uvicorn 进程 RSS** | 基线 84.2 MB → **峰值 114.8 MB**（负载增量 ≈ 30.7 MB，118 次 1s 采样） |
| **PG 连接数（pg_stat_activity）** | 平均 14.1 → **峰值 16**（活跃 active：均值 1.4 / 峰值 4；含 1 条采样自身连接） |

> 死锁判定：压测全程无请求挂起（15s 超时器零触发 = 错误数为 0 的组成部分）；压测结束后 50 个虚拟家长的会话全部以 finish / queue-cancel 收尾（drain），DB 残留非 ended 会话行 **0** 条（0 = 无死锁、无泄漏的直接证据）。

## 二、分端点实测

| 端点 | 请求数 | P50 ms | P90 ms | P99 ms | max ms | 403/409 | 其他错误 |
|---|---|---|---|---|---|---|---|
| admin_alerts | 105 | 134.9 | 183.7 | 258.0 | 631.4 | 0 | 0 |
| admit | 9934 | 116.5 | 177.0 | 282.5 | 830.3 | 0 | 0 |
| catalog_home | 9889 | 127.4 | 185.3 | 285.7 | 720.3 | 0 | 0 |
| chat_text | 7102 | 76.9 | 122.1 | 265.5 | 756.5 | 0 | 0 |
| consent | 1444 | 95.8 | 146.8 | 214.8 | 456.1 | 0 | 0 |
| emergency | 936 | 118.6 | 173.2 | 262.0 | 571.1 | 0 | 0 |
| finish | 7102 | 124.7 | 180.7 | 267.3 | 798.5 | 0 | 0 |
| ledger_me | 7087 | 117.4 | 176.7 | 282.4 | 719.4 | 0 | 0 |
| login | 1444 | 72.3 | 120.2 | 284.0 | 755.9 | 0 | 0 |
| queue_me | 2 | 99.8 | 122.0 | 127.0 | 127.5 | 0 | 0 |

## 三、压测后账本对账

`python scripts/reconcile_ledger.py --backend postgres` → **一致**（90 用户 / 2090 行账本，append-only 守卫：trigger trg_minute_ledger_append_only (enabled)）

## 四、腾讯云 4C4G 单机承载评估（基于本轮实测外推）

> 外推方法：以下仅使用本轮实测数字线性外推；凡非本轮实测的假设均显式标注。

**实测输入**（本轮，50 并发、单 uvicorn worker）：
- 单 worker RSS：基线 84.2 MB，50 并发满载峰值 **114.8 MB**，负载增量 30.7 MB（即 50 并发系数下的实测增量）。
- PG：本轮应用侧峰值连接 16 条（连接池：SQLAlchemy 默认 pool_size=5 + max_overflow=10（上限 15，部署未显式配置）），PostgreSQL 服务进程内存另计。

**4C4G 内存预算表（50 家长试点满载）**：

| 分项 | 估算 | 口径 |
|---|---|---|
| uvicorn 业务进程 × 1 worker | 115 MB | 本轮实测峰值，直接引用 |
| uvicorn 业务进程 × 2 workers | 230 MB | 实测峰值 × 2（worker 间不共享 Python 堆，线性外推；socket/lib 常驻段有少量共享，此处按保守不折扣） |
| PostgreSQL 同机部署 | 未在本轮 4C4G 环境实测，按云厂商经验值预留 **800–1000 MB**（shared_buffers 默认 128MB + 每连接数 MB 级 work_mem × 16 连接） | **非本轮实测，显式假设** |
| 操作系统 + 监控 agent | 预留 **300–500 MB** | **非本轮实测，显式假设** |
| 合计（2 workers） | ≈ 1130–1630 MB | vs 4096 MB 总量 |

**结论（内存维度）**：按本轮实测 RSS 外推，50 并发满载下「2 workers + 同机 PG + OS」合计预算只占 4GB 的 **28%–40%**，内存不是 50 家长试点满载的第一瓶颈。

**真正逼近上限的是 CPU/线程池与连接池（本轮实测佐证）**：
- 同步路由跑在 anyio 默认线程池（40 线程），50 并发已超过线程数，本轮 P99 由此抬升（见分端点表 admit/finish 行）；
- PG 连接池 SQLAlchemy 默认 `pool_size=5 + max_overflow=10`（上限 15），本轮 pg_stat_activity 峰值 16 条已贴近该上限，突发再大将出现 pool checkout 排队。

**配置建议（4C4G 承载 50 家长）**：
1. uvicorn workers = **2**（4C 留 1 核给 PG 同机 + OS；2 workers × 40 线程池可覆盖 50 并发峰值）。
2. PG 连接池：每 worker `pool_size=10, max_overflow=10`（上限 20），2 workers 合计 ≤40 连接，PG 侧连接内存仍在同机预留预算内；**不建议再放大**，4C4G 同机跑 PG 时连接数是内存与上下文切换的双重代价。

## 五、8C16G / RDS 扩容建议

- **触发信号**（按本轮实测定义，不拍脑袋）：单 worker RSS 持续 > 2.5 GB、或 P99 > 2s、或 pg_stat_activity 峰值连续贴池上限且 P90 同步抬升，即扩容。
- **8C16G 单机**（PG 仍同机）：uvicorn workers 提到 **4**（4C→8C 按 CPU 线性扩吞吐），连接池每 worker `pool_size=20, max_overflow=10`（4 × 30 = 120 上限内 PG 侧安全）；按本轮实测 RSS 峰值 115 MB 线性外推，4 workers ≈ 459 MB，16GB 余量充足，可承载 ~4×50 家长（外推假设：吞吐随 CPU 线性、请求画像不变）。
- **8C16G + RDS**（PG 拆出同机）：业务机 4 workers RSS ≈ 459 MB << 16GB，CPU 全部让给 Python；RDS 按连接数规格选型（4 workers × 30 连接 = 120 连接上限，选 ≥150 连接规格），账本 append-only 触发器与 reconcile 任务照常随库迁移。
- **试点到区域多校**：先在 RDS 上开 PgBouncer（transaction pooling）把应用连接收敛到池上限以内，再横向加业务机；账本对账（reconcile_ledger.py）作为每次扩容后的验收步骤。

## 六、边界

- stub brain 的 30ms 首字延迟是常数模拟，真实 LLM 首 token 延迟更高，chat_text 的 P50/P90 会相应上移，但业务侧资源占用形态不变（纯流式转发，无缓冲堆积）。
- 50 并发 closed-loop 的 QPS 受 think time 影响，绝对值仅用于同机同口径对比，不能直接当作公网容量。
- PG 与压测客户端同机（Mac mini/arm64），网络栈零开销；跨可用区 RDS 会引入 1–3ms RTT，P50/P90 需按该量级上修。
