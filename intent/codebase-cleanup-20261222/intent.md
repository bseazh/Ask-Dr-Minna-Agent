# Intent：全库清理 Phase 2（codebase-cleanup-20261222）

- 日期：2026-12-22
- 基线：main `8b92179`
- 来源：`ZCODE_全库清理与架构体检任务书.md`（Phase 1 只读审计已交付并获确认）+ 用户指示（2026-12-22）：按 spec-from-intent + plan-first 流程出文档，交由另一个会话（更便宜的模型）执行。
- 状态：intent 已确认（Phase 1 报告 + 本 intent 对应的清理范围已获用户「目前的话可以弄」）。

## 一句话

把线上唯一在用的「LiveKit + voice-agent + 百度曦灵 H5」语音主干之外的全部退役代码（omni 实时管道、Direct WebRTC、本地形象推理、RAG、任务队列、录制、上游演示资产与模板）分四批删干净，同步收敛配置模板与文档，四道闸（Go / Python / 前端 / 业务闸测试）全程把关，红线一行不碰。

## 要解决的（Phase 1 审计结论）

1. **死代码**：Go 引擎 37,345 行里约 24,000 行不可达（omni 管道、direct/mediapeer/recording/agenttask/rag 包、idle-video 生成、设置/启动配置 API）；Python 侧 models/（176 文件）+ 退役插件 + 上游脚本/模板；前端 useChat/api/types 里退役管道的分支。
2. **配置漂移**：deploy/tencent-voice.yaml 仍带 whisper/qwen/TURN/recording 等退役键；引擎配置结构体一半字段没人读。
3. **文档谎言**：15 处仍写已退役的怡宁形象 3546221（现行 4016640 Minna）；文件地图、架构文档、specs 大量指向已删目录；根 AGENTS.md「待清理清单」已全部清完。
4. **闸测试反向锁定**：`minna-core/tests/scripts/test_phase3_cleanup_baseline.py` 仍要求引擎保留已退役的 tasks 路由和 yaml 里的 whisper/qwen 默认值——不先改它，清理必挂闸。

## 明确不做（红线）

- `000-Assets/`、`private-workspace/` 只读。
- `/parent/*`、`/admin/*` 运行页面：只动被退役管道牵连的组合式函数/类型，不改页面结构与文案（welcome 文案三处 i18n 键随状态删除除外，见 spec C6）。
- `minna-core/` 业务域与 OpenViking 接入不碰（除两个闸测试文件的同步修改，见 spec C8）。
- 语音主干一行不动：`voice-agent/`、`minimax_tts.py`、`ws_bridge.py`（`send_baidu_xiling_audio` + 队列 1024 + `is_final:true`）、`agent_hub.go`（`EnqueueOrSend`/`pending`）、`ParentAvatarCallPage.vue` 三语显式选择 + 单房间复用、figure `4016640`、`/video/submit` 参数（`LMV_10578`/`dhParams`/`transparent`）。
- 不部署、不动线上 Caddy（`/rt/*` 差异另案）。

## 交付

`spec.md`（本目录，draft 待签核）+ `docs/plans/codebase-cleanup-20261222/plan.md`（分批执行）+ `handoff-prompt.md`（交给执行会话的一段话）+ `attachments/`（已验证的目标文件与删除清单）。
