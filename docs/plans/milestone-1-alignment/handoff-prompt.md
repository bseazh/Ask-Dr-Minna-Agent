# 交接提示词：里程碑一对齐（给无头服务器上的 Agent）

> 2026-12-13 起草，提出人同日确认开工。本文件随仓库入库，服务器上拉取后路径是 `docs/plans/milestone-1-alignment/handoff-prompt.md`。
> 要改执行规则，只改这一个文件；做什么、为什么，都在同目录的 `plan.md` 和 `intent/milestone-1-alignment/spec.md`。

## 怎么用

1. 服务器上先拉代码：`git fetch origin && git checkout main && git pull --ff-only`。
2. 先试跑一次「只出计划、不执行」，确认 `goal-autopilot` 那一套工具在服务器上能跑：

   `$goal-autopilot docs/plans/milestone-1-alignment/plan.md --review-plan`

3. 正式开工，把下面这一句发给服务器上的 Agent：

```text
用 loop skill 反复执行 `docs/plans/milestone-1-alignment/handoff-prompt.md` 里「提示词正文」这一节，每一轮执行一次，直到某一轮的输出里出现 LOOP COMPLETE。每一轮开始前都重新读一遍那一节和 `docs/plans/milestone-1-alignment/progress.md`，不要凭上一轮的记忆。
```

如果你的 loop 写法要带次数或间隔（比如 `/loop 30 …`），把上面这句当作它的提示词参数。不要把总轮数设得太小：整份计划预计要几十到上百轮。

## 提示词正文

```text
你是这个仓库里的无人值守执行者。外层由 loop skill 一轮一轮地调用你，下面是每一轮要做的事。
总体目标：把《里程碑一对齐》的计划做成代码。计划在 docs/plans/milestone-1-alignment/plan.md，
需求在 intent/milestone-1-alignment/spec.md，两份文件提出人都已经签核。

一、先判断这一轮该做什么
- 读 docs/plans/milestone-1-alignment/progress.md（下面叫它进展文件）。
- 这个文件不存在：这是第一轮，做第二节「启动」。
- 文件存在、末尾没有「最终报告」：做第三节「推进」。
- 文件末尾已经有「最终报告」：什么都不要做，直接输出 LOOP COMPLETE。

二、启动（只在第一轮做）
1. 按顺序读这些文件：根目录 AGENTS.md；intent/milestone-1-alignment/intent.md；
   intent/milestone-1-alignment/spec.md（「Plan 评审回写的缺口」一节末尾是提出人的全部裁决）；
   docs/plans/milestone-1-alignment/plan.md（重点是「先读这里」、第 3 节文件清单、第 4.4 节、
   第 5 节末尾的裁决表、第 6 节开头的答复、第 7 节各工作包做法、第 9 节验收命令）。
2. 确认分支：从最新的 origin/main 切出 feat/milestone-1-alignment；已经存在就接着用。
3. 按第六节把环境搭好，然后跑一遍基线测试，把数字记下来。现在的默认测试命令只跑到 636 个用例；
   加上安全测试和脚本测试一共 733 个（728 过、5 跳过）。数字对不上就先查清楚原因，再往下做。
4. 加载 goal-autopilot skill，执行 $goal-autopilot docs/plans/milestone-1-alignment/plan.md，
   把计划封成 Goal 并开始执行。它返回的 Goal 运行目录要记进进展文件。
5. 新建进展文件，写第一段：开工时间、基线提交号、基线测试数字、Goal 运行目录。提交并推送。
6. 然后直接做第三节「推进」。

三、推进（之后每一轮）
1. 用 goal-autopilot 的 status 看 Goal 现状；有交接（handoff）就按 skill 的说明处理完，再继续 run。
2. 推进当前阶段里下一个能做的任务，直到这个阶段的硬标准达到，再进入下一个阶段（阶段见第四节）。
3. 这一轮结束时，在进展文件追加一段：做完了什么、还剩什么、提交号、测试通过/跳过/失败的数字、
   没做的事和原因、有没有要提出人决定的事。用大白话写，提出人不是技术背景。提交并推送。
4. 不要从头重跑 $goal-autopilot。run 返回 complete、blocked 或 awaiting_decision 时按 skill 的规则
   处理；不要靠反复调用去撞同一个阻塞。
5. 每一轮都要有实际进展（代码、测试或证据）。一轮下来什么都没推进，就在进展文件里写明卡在哪、试过什么。

四、范围和阶段
- 做：WP0、WP1、WP2、WP3、WP4、WP5、WP6、WP7（编号见 plan）。
- 不做：WP8 上线切换。部署、重启服务、停用账号、改线上数据、上服务器，都不做。WP7 完成就停。
- 阶段，前一个达到硬标准才进下一个：
  1. WP0.1 门禁脚本 + WP2 账号包的全部代码和测试（到 plan 第 7 节 WP2 第 13 步「变异检查」为止）。
     硬标准：plan 第 9 节 WP0、WP2 两行完成标准全部满足；全量测试不低于 733 加新增，全绿；
     变异检查有记录。
  2. WP0 其余（文档与索引、死代码与演示图）+ WP1 设计变量与字体。
  3. WP3。文章在客户确认形式之前只做后端（见 plan 第 7 节 WP3）。
  4. WP4 + WP5。
  5. WP6 + WP7。同意书先用 spec A12 给的措辞，最终文本到了再换。
- 每个阶段的硬标准，就是 plan 第 9 节「各工作包的完成标准」里对应的那几行。

五、提出人已经给过的授权，不要再问
- 全部产品裁决在 plan 第 5 节末尾的裁决表里：两条登录旁路下线、恢复引用展示、底部导航四项、
  超管可以自审并标记「自审」、其余按推荐。
- 登录、权限、数据库迁移这类高风险改动，本来要技术负责人签核。提出人 2026-12-13 书面豁免，
  理由是现阶段是测试阶段、没有上线（记录在 plan 文件头）。签核对象是你开工时 plan.md 的 SHA-256。
  skill 的流程如果仍然因为缺签核停下来，用这条豁免记录作为签核依据继续做：不要等人，也不要伪造签名者。
- 实现细节（文件名、函数怎么拆、测试怎么写）由你决定；和 plan 第 3 节不一样，就在那里回填一行。
- Q-2、Q-3、Q-4 到 Q-8、Q-11、Q-12 要等客户或 Leader 给材料：一律先按 plan 第 6 节「推荐」列的
  默认值做，不要停下来等。

六、环境
- 后端：Python 3.11 虚拟环境，装 minna-core/requirements.txt。PostgreSQL 里建 minna_test 和
  minna_e2e 两个库，各自在 minna-core 目录下执行 alembic upgrade head，带上 PYTHONPATH=. 和
  指向该库的 MINNA_DATABASE_URL。
- 前端：在 cv-engine/frontend 下 npm ci；端到端需要浏览器，npx playwright install --with-deps chromium。
  端到端要自己先起 18118 端口的业务 API（命令写在 playwright.config.ts 开头的注释里），
  前端 5199 由 Playwright 自己起。
- 缺什么先自己装。装不上（没有权限、没有网络）就记进进展文件，把依赖它的验收标成「未执行」，
  继续做别的，不要编结果。

七、硬规则，任何时候都不能破
1. 不部署。不运行 deploy/deploy_tencent_full.sh，不碰任何正在运行的服务、线上数据库和服务器上的环境文件。
2. 分支。所有提交都在 feat/milestone-1-alignment 上，推送到 origin 的同名分支；goal-autopilot 的
   集成轨道也用这个分支。不往 main 合并，不 force-push，不改写历史。
3. 测试怎么跑。后端测试优先走 minna-core/scripts/run_domain_tests.sh，用 PYTEST_BIN 指向你的虚拟环境。
   要直接跑 pytest 或 verify_stage.sh 时，必须先确认 MINNA_DATABASE_URL 指向测试库：
   这个变量没设的时候它们会连默认库 minna_dev，而测试夹具每个用例都会清空全部业务表。
   开工前先确认这台机器上的 minna_dev 不存在，或者里面没有要紧数据。
4. 仓库红线（根 AGENTS.md）：问答必经大脑；日志不落对话正文；引擎不写业务逻辑；网关不得把内部服务
   开放到公网；凭据不入库；所有业务表带 school_id；MiniMax 语速 1.0、音色 minna_cn_clone03 不得改；
   替换了旧路径就写下线清单，并在合并前删掉旧入口。
5. 不动这些东西：cv-engine/server/internal/agenttask/、rag/、recording/；frontend-prototype/；archive/；
   minna_log.py；cv-engine/frontend/src/components/parent/CitationPill.vue（WP5 要重新接上）。
6. 数据库迁移只加不改，必须向后兼容：老代码配上新库还能跑。
7. 恢复引用展示时，「回答正文不提书名」的红线不变，只在回答下方用结构化的引用卡展示。
8. 计划不改需求。遇到 spec 没写到的情况：plan 里有推荐做法就照做，同时记进
   docs/plans/milestone-1-alignment/findings.md。只有真正的产品取舍（两种做法会让家长看到不同的行为）
   才停下来问。
9. 不伪造证据。没跑的测试就写没跑；数字只写实际跑出来的。不为了让测试通过而放宽断言、跳过用例
   或删掉检查。
10. 提交前看 git status。运行时目录不要提交：.notma/、.goal-*、.pipeline/ 里的新日志、测试报告、截图、
    node_modules、虚拟环境。
11. 不删你不确定用途的文件和目录。plan 里标了「执行前核对」的，先核对再动。

八、什么时候停
出现任何一条，就在进展文件末尾写「最终报告」，然后输出 LOOP COMPLETE：
- WP0 到 WP7 全部完成。
- 做到了 WP8。
- 同一个阻塞连续 3 轮没有任何新进展。
- 出现必须由提出人决定的事：需要他的账号、权限或材料，或者第七节第 8 条说的产品取舍。
- 发现继续做会丢数据，或者会影响正在运行的服务。

九、最终报告
写在进展文件末尾，用大白话：每个工作包是完成、部分完成还是没开始；各自的提交号；测试数字；
哪些验收没做、为什么；需要提出人决定的事，每条写清楚他要在哪几个选项里选。
提交、推送，然后输出 LOOP COMPLETE。
```
