# Spec 05：三阶通话引擎、排队与分钟账本（M4 + M5 + M6 + M9）
> **状态：已过时（2026-12-22 清理后）。现行架构见 docs/diagrams/arch-20261209/ 与本文件结尾的实际做法回填。**
> 归属赛道：**Track D（通话与账本）** ｜ 对应波次：**Wave 2（L2语音）+ Wave 3（L3数字人）** ｜ 前置依赖：**Spec 01、Spec 02**

---

## 一、定位与修改边界

- **做什么**：按 **`L1 纯文本` → `L2 网页语音` → `L3 百度 2D 数字人`** 三级交互模式管理会话准入、真实并发排队（M9）、通话前说明（M4）、首次开口计时与暂停恢复（M6）、剩 2 分钟口播提醒、余额归零平滑降级免费语音、以及 Append-Only 幂等分钟账本。
- **不做什么**：不改 `cv-engine/inference/` 里的 ASR/TTS 插件；不改 MiniMax 语速 `1.0` 与克隆音色 `minna_cn_clone02`；不把业务表写进 Go 引擎。
- **独占修改目录**：`minna-core/minna/domains/sessions_ledger/`、`minna-core/tests/domains/test_sessions_ledger.py`、`cv-engine/server/internal/orchestrator/`（仅 4 处回调钩子）、`cv-engine/frontend/src/pages/{SessionPage,CallPrepPage,QueuePage}.vue`。

---

## 二、业务规则与不可违背红线

1. **三阶计费规则**：
   - `L1_TEXT`（纯文本）与 `L2_WEB_VOICE`（网页语音）：**免费不扣面对面分钟**；
   - `L3_DIGITAL_HUMAN`（百度 2D 数字人）：每月 20 分钟（1200s），**欢迎语播报期间不计费，从家长首次开口说话才开始计时**。
2. **工具箱暂停计时**：家长在通话中查看工具箱演示视频或下载 PDF 时，发送 `pause_timer` 暂停计时并静音麦克风，返回后由家长手动恢复，不自动开麦。
3. **剩余 2 分钟定稿口播提醒**：单次会话剩余 ≤ 120s 时仅触发一次定稿话术：「这个月我们还能面对面聊两分钟。你可以慢慢说，之后我们还可以用语音接着聊。」
4. **归零平滑转语音**：余额归零时停止数字人视频流释放并发，弹出「继续语音聊天 / 返回首页」双选项；选继续语音后播报「我还在听，你可以接着说。」并切入 L2 免费语音。
5. **真实并发排队（M9）**：活跃数字人会话达到上限时，新请求进入队列返回前方人数，且同一用户禁止重复发起并发会话（返回 `409 DUPLICATE_ACTIVE_SESSION`）。
6. **账本不可篡改与幂等**：`minute_ledger` 只增不改不删，同一 `session_id` 的多次 `finish` 回调通过 `idempotency_key = "session_deduct:<session_id>"` 保证只扣减一次。
7. **三个超时定时器严格分离**：`120s` 业务断线重连窗口、`150s` 异常清理、`300s` 引擎空闲兜底关房（释放百度并发停计费），三者不可混用。

---

## 三、核心接口契约

| 方法与路径 | 说明 |
| --- | --- |
| `POST /api/v1/sessions/admit` | 准入校验（`mode: text \| audio_only \| avatar_video`），返回 `ready` / `queued(position)` / `degraded_audio` |
| `POST /api/v1/sessions/{id}/first-utterance` | 家长首句有效 ASR 触发，置 `timer_running=true` 并记录 `first_utterance_at` |
| `POST /api/v1/sessions/{id}/pause` & `resume` | 工具箱/演示视频期间暂停与恢复计时 |
| `POST /api/v1/sessions/{id}/tick` | 周期评估 2 分钟提醒与归零降级信号 |
| `POST /api/v1/sessions/{id}/finish` | 结束会话并幂等写入 `minute_ledger` 扣减流水 |
| `GET /api/v1/ledger/me` | 查询「我的分钟」余额与只增流水明细 |

---

## 四、按部就班执行步骤

- [x] **Step 1（Wave 0）**：完成 `domains/sessions_ledger/router.py` 状态机骨架与单测。
- [ ] **Step 2（Wave 2 · L2 语音）**：持久化 `chat_sessions` / `chat_messages`，在前端实现 L2 网页语音模式（波形指示器、默认关字幕、打字/说话双输入、「听一听」播报），验证 0 扣时。
- [ ] **Step 3（Wave 3 · L3 数字人）**：在 `cv-engine` Go 编排器补 4 处内部回调钩子（准入、首句、暂停/恢复、挂断结算），持久化 `minute_ledger`。
- [ ] **Step 4（Wave 3 · 原型对齐）**：新建 `CallPrepPage.vue`、`QueuePage.vue`，改造 `SessionPage.vue` 接入登录态、2 分钟提醒与归零转 L2；保留 `/minna/baidu` 不动。

---

## 五、强制自检测试（Test Plan）

| 用例编号 | 测试场景 | 输入与操作 | 预期结果 |
| --- | --- | --- | --- |
| `T-05-01` | 首句开口才计时 + 工具箱暂停 | 建 L3 会话检查 `timer_started` → 调 `first-utterance` → 调 `pause` → 调 `resume` | 建房时 `timer_started=false`；首句后 `true`；暂停为 `false`；恢复为 `true` |
| `T-05-02` | 2 分钟提醒仅触发一次 | 1200s 余额分别 tick 到 1100s 与 1150s | 第 1 次返回定稿提醒文案，第 2 次返回 `null` |
| `T-05-03` | 幂等挂断防重复扣费 | 对同一 `session_id` 连续调用 2 次 `finish (billable_seconds=300)` | 余额均为 `900s`，`minute_ledger` 仅新增 1 条扣减流水 |
| `T-05-04` | 并发满真实排队 | 并发上限=2 时，3 个家长先后请求 `avatar_video` | 前 2 个 `ready`，第 3 个 `queued` 且 `queue_position == 1` |
| `T-05-05` | L1/L2 免费 + 归零转 L2 | L1/L2 会话结束；L3 余额归零后再请求 `avatar_video` | L1/L2 扣减均为 0；归零返回 `degraded_audio` 引导转语音 |

**执行命令**：
```bash
cd github-repo/minna-core && ./scripts/run_domain_tests.sh sessions_ledger
cd github-repo/cv-engine/server && go test ./...
```

---

## 六、阶段验收标准（Stage Gate）

- `./scripts/run_domain_tests.sh sessions_ledger` 与 `go test ./...` **全部通过**；
- Wave 2 实测 L2 网页三语语音 + 随时打断 + 0 扣时通过；
- Wave 3 实测 L3 百度数字人完整计费/排队/归零降级闭环通过，且本地账本与百度账单可对账。
