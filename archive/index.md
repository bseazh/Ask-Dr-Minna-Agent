# 归档说明（archive/）

2026-11-18 项目定版（数字人 = 百度曦灵，TTS = MiniMax 克隆音色）时，把历史调研/调试用的测试页与脚本移到这里**原样保留**——它们不再参与编译与生产部署，但记录了每条厂商链路是怎么跑通的。定版依据见 `docs/01`~`docs/07`；仍在使用的核心链路全部在 `cv-engine/` 原位。

2026-12-22 全库清理（Phase 2）又归档了一批退役文档：过时的 Wave 施工 Spec、Leader 实施包、cv-engine 上游文档与多语言 README、前端重构规格（见第五~九节）。退役的**代码**不在 archive/，用 git 标签 `pre-cleanup-20261222` 找回。

> 归档文件已脱离各自的编译上下文（前端 tsconfig、Go module），**不可直接运行**；如需复活某条链路，把对应文件移回原位（index 内已标注原始路径）即可。

---

## 一、frontend-test-pages/ —— 已移出定版的厂商测试页

原始位置：`cv-engine/frontend/src/`。路由已在 `router/index.ts` 中移除；各厂商 Player 组件**仍留在** `src/components/`（正式通话页 SessionPage 按角色 backend 动态选择，删除会破坏多厂商切换架构）。

| 文件 | 原路由 | 曾经的作用 |
| --- | --- | --- |
| `pages/AliyunAvatarTestPage.vue` | `/minna/aliyun` | 阿里云虚拟数字人测试页。调研时验证停售状态（2026-10-11 停止新购），最终判定不建议 |
| `pages/TencentAvatarTestPage.vue` | `/minna/tencent` | 腾讯云智能交互数字人测试页。3,500元/路/月起，评估后暂缓 |
| `pages/VolcengineAvatarTestPage.vue` | `/minna/volcengine` | 火山引擎 FlowAct-R1 测试页。链路曾打通（30,000元/并发/月成本过高，移出定版） |
| `embed/xunfei/XunfeiTestPage.vue` | `/minna/xunfei` | 讯飞交互式虚拟人测试页。曾全链路跑通（首帧≈6.7s，活动价 3,500/月，试用 200 分钟至 2026-12-13），定版时让位百度 |
| `embed/vidu/ViduS2TestPage.vue` | `/minna/vidu` | Vidu S2-Avatar 组件版测试页。曾全链路上生产验证（就绪 2.07s、口型同步、打断、56 积分计费口径=连接时长），按量计费未包月，移出定版 |
| `embed/vidu/probe.ts` | — | Vidu 提流调试探针（aliyun-rtc-sdk 通道参数试验），Vidu 握手竞态修复时的排查工具 |
| `embed/duix/DuixTestPage.vue` | `/minna/duix` | 硅基智能 DUIX H5 SDK 测试页。接入完成（Free 档每天 5 分钟），等每日时长发放验证时被定版决策暂停 |
| `embed/volcengine/pcm-worklet.js` | — | 火山链路的浏览器 PCM 采集 AudioWorklet，配合火山测试页使用 |

**保留未动的相关文件**（供对照）：`src/components/` 下的 AliyunPlayer / ViduS1Player / ViduS2AvatarPlayer / FlowactPlayer / XunfeiAvatarPlayer / DuixAvatarPlayer / BaiduXilingPlayer；`src/embed/aliyun/`（AliyunPlayer 的依赖）；`src/embed/baidu/`（定版测试页，路由 `/minna/baidu` 保留）。

## 二、go-smoke/ —— 已移出定版的厂商 smoke 命令

原始位置：`cv-engine/server/cmd/`。`baidu_xiling_smoke` 与 `livekit_silence_user` 已随 2026-12-22 清理**删除**（tag `pre-cleanup-20261222` 可找回）；语音链路验收改走 `cv-engine/scripts/e2e_livekit_voice_verify.py`。

| 文件 | 曾经的作用 |
| --- | --- |
| `vidu_s2_smoke/` | Vidu S2 组件版命令行验证：Start→Connect(conn_init 重试)→SendPCMStream 24kHz→Interrupt→BaselineReset→Stop；2026-11-15 全链路通过（56 积分） |
| `xunfei-avatar-smoke/` | 讯飞交互式虚拟人连通性验证：握手→首帧→打断 |
| `kasamila_smoke/` | 中科深智 Kasamila REST smoke（catalog→session→end，KASAMILA_API_KEY 环境变量）。**从未执行**——注册送 1 小时需注册拿 Key，2026-11-18 决定不注册，移出定版 |

## 三、probe-scripts/ —— 历史调试与厂商探测脚本

原始位置：`cv-engine/scripts/`。这些是一次性调试/验证脚本，配合当时的接入排障产生。

| 文件 | 曾经的作用 |
| --- | --- |
| `minna_aliyun_probe.py` / `minna_aliyun_channel_probe.py` | 阿里云虚拟数字人 API/频道探测（验证停售与通道状态） |
| `minna_flowact_probe.py` / `minna_flowact_sdk_probe.py` | 火山 FlowAct SDK 连通探测 |
| `minna_flowact_standard.py` / `minna_flowact_standard_probe.py` / `test_minna_flowact_standard.py` | 火山 FlowAct 标准版链路验证与回归 |
| `minna_volcengine_bridge.py` / `minna_volcengine_browser_probe.py` / `test_minna_volcengine_bridge.py` | 火山 RTC 桥接与浏览器端探测（30,000/月方案排查） |
| `minna_xunfei_probe.py` | 讯飞签名/握手/首帧探测 |
| `minna_vidu_probe.py` | Vidu 会话/积分/计费口径探测 |
| `minna_probe.py` | 最早的 cv-engine 标准链路（ASR→brain→TTS）端到端探针 |
| `minna_tencent_probe.py` | 腾讯云部署环境探测（服务/端口/Caddy） |
| `minna_browser_probe.py` / `minna_loading_probe.py` | 前端页面加载/资源探测（首帧与加载耗时排查） |
| `minna_latency.py` / `test_minna_latency.py` | 首帧时延测量（目标 ≤3s，实测分布输出） |
| `minna_pacing.py` / `test_minna_pacing.py` | 音频播放节奏（AudioRechunker 分块 pacing）调试 |
| `minna_test_record.py` | 测试录音生成（供 ASR 链路回放） |

**保留未动**：`minna_run.py`（生产启动器）、`minna_log.py` + `test_minna_log.py`（脱敏日志监督器，**生产组件**——minna_run.py 以 supervisor 方式随服务启动，红线「日志无对话正文」靠它把关）及上游自带脚本。`chain_connectivity_quick_test.py`、`voice_chain_connectivity_quick.py`、`voice_chain_connectivity_silence_sim.py` 三个连通性脚本已随 2026-12-22 清理删除。

## 四、vendors/ —— 已移出定版的厂商客户端

| 文件 | 原始位置 | 曾经的作用 |
| --- | --- | --- |
| `flowact.py` | `minna-core/minna/vendors/flowact.py` | 火山 FlowAct-R1 服务端客户端（minna-core 侧） |
| `test_flowact.py` | `minna-core/minna/vendors/test_flowact.py` | 上述客户端的单元测试 |

`minna-core/minna/brain/app.py` 不依赖这些文件，移出安全。

## 五、specs/ —— 已过时的 Wave 施工记录（2026-12-22 归档）

原始位置：`specs/`（10–16 共七份，Wave5–Wave10）。内容描述的代码已随历次清理退役，行为规格以 `specs/01–09` 与 `docs/diagrams/arch-20261209/` 为准。

## 六、devpack/ —— 给 Leader 的历史实施包（2026-12-22 归档）

原始位置：仓库根 `devpack/`。现状描述停在 2026-11-19；踩坑与术语表仍可参考，现状以 `docs/00` 为准。

## 七、cv-engine-docs/ —— cv-engine 上游文档（2026-12-22 归档）

原始位置：`cv-engine/docs/`（en/ja/ko/zh-CN 四语言上游文档与 assets）。描述的是上游通用功能，与本仓库裁剪后的引擎不一致。

## 八、cv-engine-readmes/ —— cv-engine 上游 README（2026-12-22 归档）

原始位置：`cv-engine/`（README.md、README.zh-CN.md、README.ja.md、README.ko.md）。同上，是上游四语言 README；本仓库入口用根 `README.md` 与 `cv-engine/AGENTS.md`。

## 九、docs/ —— 前端重构规格与计划（2026-12-22 归档）

原始位置：`docs/`（refactor-plan.md、refactor-spec.md）。Wave10 前端重塑期间使用，重塑完成后退役。
