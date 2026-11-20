# 开发入口

先读 docs/01_产品与整体架构.md、docs/02_开发与接口规范.md、docs/03_实施计划与验收.md，并遵守02中的红线、编码规范及完成标准。

**数字人/语音栈开发：先看 [cv-engine/AGENTS.md](cv-engine/AGENTS.md) 的「数字人接入文件索引」**——百度曦灵通道的服务端协议、前端播放器、测试页、冒烟工具、配置位置的完整文件地图，以及历史踩坑高发区。cv-engine/claude.md 同步维护同一份索引。

当前状态（2026-11-20）：技术栈已收敛——数字人=百度曦灵（怡宁形象 + MiniMax 克隆音色）；语音链路=百炼 ASR（VAD 2500ms）→ Minna brain（qwen-flash，通用问答+医疗安全栏）→ MiniMax TTS（克隆音色，三语 pin/自动检测）；知识库=OpenViking（接入总纲见 docs/15）。讯飞/Vidu/DUIX/阿里/火山代码已移除（git tag `pre-cleanup-20261120` 可找回）。所有数字人必须经 standard 级联与 brain 安全检查，不得绕过。

业务代码在本仓库；按用户最新决定，CyberVerse源码直接维护于本仓库cv-engine/，不使用子模块，原始资料不改不整体入库。正式文档只有docs内三份；项目上层交付包通过链接指向相同正文，不再双份同步或新增差距/问题Markdown。历史踩坑问题登记在 GitHub Issues（closed 状态含修复 commit）。
