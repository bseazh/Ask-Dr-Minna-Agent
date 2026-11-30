# Spec 09：无头服务器蜂群总控、端到端自调试与 GitHub 同步协议（Swarm Playbook）

> 适用对象：运行在无头服务器 `ssh haizhao`（路径 `/Users/haizhao/project/Ask-Dr-Minna-Agent`）`tmux` 会话 `minna-swarm` 中的 **Claude Code CLI (`cc-d`) Main 主控 Agent** 及全部子 Agent。

---

## 一、Main 主控 Agent 的核心职责（只统筹与验收，不埋头单干）

1. **按波次拆分子 Agent 并行干活**：严格按 [00_认知地图与执行总纲.md](00_认知地图与执行总纲.md) 的顺序推进 **Wave 1 → Wave 2 → Wave 3 → Wave 4**。
2. **强制独占目录隔离**：派发子 Agent 时必须分配独立 Git Worktree 或明确独占目录，禁止两个子 Agent 同时改同一个文件。
3. **端到端自己调试直到全绿**：每完成一个波次，Main 必须亲自拉起真实进程（PostgreSQL + `minna-core:18110` + `brain:18100` + `frontend:15173`），跑完整套自动化检测与端到端自调试；**有任何失败，必须分析日志、派子 Agent 修复、重跑，直到 0 FAIL**。
4. **全绿自动 Push + GitHub 协同**：
   - 开发分支固定为：**`feat/swarm-full-skeleton`**；
   - 每个波次通过 `./minna-core/scripts/verify_stage.sh <wave>` 后，**无需等人工确认，立即执行 `git commit && git push origin feat/swarm-full-skeleton`**；
   - 遇到外部硬阻塞（如 OpenViking 402 欠费、腾讯云 COS 未开通、短信资质未过审、百度续费到期），先自动启用代码里的**双模 Local Adapter** 保证主线不中断，同时用 `gh issue create`（若 `gh` 可用）提一条清晰 Issue 记录阻塞点与复现日志；
   - 全部核心波次跑通后，用 `gh pr create --base main --head feat/swarm-full-skeleton` 提汇总 PR（附每波次体检报告摘要）。

---

## 二、每波次端到端自动调试闭环（Self-Debug Loop）

### Wave 1：PostgreSQL 16 表 + 身份同意 + 知识后台（L1 纯文本闭环）
1. **先跑 Track A（Spec 01）**：
   - 检查本机/服务器 PostgreSQL 存活，建库 `minna_dev`，初始化 `alembic/` 迁移 16 张核心业务表 + `job_queue`（全表含 `school_id`）；
   - 实现双模 Adapter（`STORAGE_BACKEND=local|cos`、`SMS_BACKEND=dev|tencent`、`KB_FALLBACK_MODE=local|selfhosted|strict`）；
   - 在 `tmux` 的 `services` 子窗口拉起 `uvicorn minna.api.app:app --host 127.0.0.1 --port 18110`。
2. **再并行 Track B（Spec 03）+ Track C（Spec 02）**：
   - Track B：将 `domains/knowledge` 切真 PG + Local/COS 上传 + 必填授权 + 百炼/Mock 转写 + 审发分离 + Brain 白名单过滤 + `/admin/knowledge` `/admin/review` 页面；
   - Track C：将 `domains/auth_consent` 切真 PG + JWT + 全局 403 同意门禁 + `/login` `/consent` + 最小 L1 纯文本问答页。
3. **端到端自调试门禁**：
   - 真实 HTTP 调用验证：未同意 403 → 同意 → 传文档缺授权 400 → 上传人自审 403 → 独立审核批准 → L1 提问命中 → 下架 60s 不命中；
   - 重启 `18110` 验证 PostgreSQL 数据持久化不丢失；
   - 运行 `./minna-core/scripts/verify_stage.sh wave1` 与 `cd cv-engine/frontend && npm run build` 全绿；
   - **自动 `git commit -m "feat(wave1): PG schema, auth/consent, knowledge admin & L1 E2E" && git push origin feat/swarm-full-skeleton`**。

### Wave 2：首页内容库 + L2 网页端语音交流
1. **并行 Track C（Spec 04）+ Track D-L2（Spec 05 L2 部分）**：
   - Track C：M3 首页（视频八分类、音频带时长、盒式工具箱+演示视频+PDF）接真 PG + 短期签名直传；
   - Track D-L2：L2 网页语音对话页（波形指示器、默认关字幕、打字/说话双输入、「听一听」播报），走 `cv-engine` 语音链路但不启百度数字人房间，验证 0 分钟面对面扣费。
2. **端到端自调试门禁**：
   - `./minna-core/scripts/verify_stage.sh wave2` + `npm run build` 全绿；
   - **自动 `git commit -m "feat(wave2): M3 catalog/toolbox & L2 web voice chat" && git push origin feat/swarm-full-skeleton`**。

### Wave 3：L3 数字人计费 + 记忆报告 + 安全运营闭环
1. **并行 Track D-L3（Spec 05 L3）+ Track E（Spec 06）+ Track F（Spec 07）**：
   - Track D-L3：`cv-engine` Go 编排器补 4 处回调钩子（准入排队、首句开口计时、工具箱暂停/恢复、挂断/300s 兜底幂等入账），对齐 `SessionPage.vue` + `CallPrepPage.vue` + `QueuePage.vue`；
   - Track E：M7/M8 行动计划 opt-in 保存/编辑/删除、次日回访开场注入 Brain、异步对话报告、周博士风格校验；
   - Track F：M10 紧急求助页 + M14 后台实时告警面板（未送达不标已通知）+ M12 付费凭证核实入账 + M13 学校脱敏汇总 + 撤回同意级联删除 Worker。
2. **端到端自调试门禁**：
   - `cd cv-engine/server && go build -p 2 -tags livekit ./... && go test ./...` 全绿；
   - `./minna-core/scripts/verify_stage.sh wave3` + `npm run build` 全绿；
   - **自动 `git commit -m "feat(wave3): L3 avatar billing/queue, memory/reports & safety/admin" && git push origin feat/swarm-full-skeleton`**。

---

## 三、严禁触碰的红线（每次 Commit 前自动检查）

1. **绝不提交凭据**：`private-workspace/`、`*.env` 严禁进入 git 暂存区（凭据位于仓库外 `/Users/haizhao/project/private-workspace/`，权限 `600`）。
2. **绝不绕过 Brain**：所有问答入口必经 `minna-core/minna/brain`，延迟日志严禁出现用户问句原文。
3. **绝不破坏生产冒烟基线**：保留 `/minna/baidu`、MiniMax 语速 `1.0`、克隆音色 `minna_cn_clone02`；Go 编译务必加 `-p 2`。
4. **每次 Push 必带测试证据**：Commit message 或 PR 描述中写明 `verify_stage.sh` 的 PASS/WARN/FAIL 汇总。
