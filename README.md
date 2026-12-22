# Ask Dr Minna Agent（周博士数字人）

面向港澳国际学校普通话家长的育儿陪伴产品：家长在网页上和「周博士」数字人语音/文字对话，回答以育儿资料为依据，视频通话有分钟额度，授权后跨次记住。辅导与支持定位，不替代医疗诊断。

定版（2026-12）：数字人 = 百度曦灵（Minna 形象 figure 4016640）；TTS = MiniMax 克隆音色（语速 1.0，`minna_cn_clone03` 不改）；ASR/LLM = 百炼 qwen（跑在 voice-agent 内）；知识库 = OpenViking；引擎 = cv-engine（Go，房间 + WS 中继）+ voice-agent（Python，语音回合）；业务层 = minna-core + PostgreSQL；前端 = Vue 3。

## 入口

- **现状与读什么**：[docs/00_项目现状与入口.md](docs/00_项目现状与入口.md)
- **命令、约定红线、常见错误**：[AGENTS.md](AGENTS.md)
- **里程碑一进度总表**（给不懂技术的人看）：[docs/reports/milestone-1/report.md](docs/reports/milestone-1/report.md)
- **docs 全目录索引**：[docs/README.md](docs/README.md)；数字人文件索引：[cv-engine/AGENTS.md](cv-engine/AGENTS.md)
- 已被取代的历史文档在 `docs/history/`（每份开头写明被谁取代）；退场厂商代码在 `archive/`，git 标签 `pre-cleanup-20261120` 可找回。

## 快速命令

```bash
cd cv-engine && make setup                      # 全新克隆后先跑
cv-engine/.venv/bin/python cv-engine/scripts/minna_run.py start   # 本地启动
cd cv-engine && make test                       # 引擎 + 推理测试
cd minna-core && ./scripts/run_domain_tests.sh all               # 业务 + 大脑测试
```
