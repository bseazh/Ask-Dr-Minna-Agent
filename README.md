# Ask Dr Minna Agent

当前阶段：本地 CyberVerse 百炼 ASR → brain → TTS → 火山数字人原型已跑通；生产鉴权、长通话与正式业务 UI 尚未验收。

唯一正式文档：

1. docs/01_产品与整体架构.md：先读整体图、家长/管理UI、模块和需求。
2. docs/02_开发与接口规范.md：前后端目录、技术栈、数据/接口、编码红线。
3. docs/03_实施计划与验收.md：数字人优先顺序、任务、验收与统一问题表。

后续直接更新这三份，不新增平行版本。下一步按03的M0开始；真实语音是中间检查，目标是在家长UI中跑通数字人。管理UI只预留简洁的上传、预览、审核和发布框架，完整业务后接。

原始客户文件、媒体、密钥和备份保存在仓库外。项目上层交付包是docs的本机快捷入口；GitHub跟踪docs内真实正文。cv-engine独立维护GPL边界，不将引擎代码复制进业务服务。

## 代码获取与运行边界

业务仓库：bseazh/Ask-Dr-Minna-Agent；GPL 引擎独立仓库：bseazh/Ask-Dr-Minna-CyberVerse，cv-engine 子模块固定引擎版本。两个仓库均为私有。使用 git clone --recurse-submodules 获取源码。当前本地启动器依赖原工作区的并列 github-repo / cv-engine-work / private-workspace 布局；仅拉取仓库不能直接运行，尚需私有配置及官方签名、Token 辅助文件和测试形象，详见 docs/02、03。腾讯云同步是源码备份，不表示已上线。
