# WP0.6 断链清零与过程产物归档 · 记录

## 一句话效果

仓库的入库 Markdown 里散着 78 行本机绝对路径、20 处指向旧机器的死链接、16 个当证据引用的过程日志和一个没索引的根目录报告，换台机器或交给别人就全是查不到的路径。现在：入库 Markdown 绝对路径清零，`.pipeline` 移出仓库归档且两份引用它的文档改指归档位置，根目录报告入位 `docs/reports/`，`cv-engine/claude.md` 变成软链（两份手工同步文件的错位从此不可能再发生）。

## 改前

> 2026-12-13 在 main `e092348` 上实测。

1. 入库 Markdown 含本机绝对路径 **78 行**（`git grep -n '/Users/' -- '*.md'`）：`docs/reports` 评测产物 25 行、`specs` 29 行、`intent/openviking-integration/spec.md` 20 行（OV 引用依据卡）、plans 与根目录报告等。其中 20 处是 `[路径](file:///Users/Apple/…)` 形式的死链接（旧机器用户名 `Apple` 的路径，点击必失败），2 处含旧机器历史路径 `/Users/Apple/…`、1 处含另一用户 `/Users/wow/…`。
2. `.pipeline/` 16 个跟踪文件（10 个日志 + 转换笔记 + 验收记录 + 4 个 review JSON）入库；`docs/07` 验收对照表 8 处和 OpenViking 调优 plan 7 处把它们当证据引用，直接删会让那两份文档失去出处（G-21 张力，Q-13 已裁决：移出仓库归档到仓库外报告目录，引用改成归档位置）。
3. 根目录 `OVERNIGHT_REPORT.md` 不在 docs 索引内（REP-8）。
4. `cv-engine/AGENTS.md:3` 与 `cv-engine/claude.md:3` 都写着 `@./AGENTS.local.md`，该文件不存在，是死 @import；且 `cv-engine/AGENTS.md` 与 `cv-engine/claude.md` 是两份手工同步的文件，已漂移出一处差异（第 63 行 docs/15 的写法）。

## 改后

- **绝对路径清零**：`git grep -n '/Users/' -- '*.md'` 返回 0 行。改写分四类——仓库内路径删前缀变仓库相对（12 处）；本机仓库外路径 `/Users/haizhao/…` 改 `~/…`（46 处，保留家目录展开语义、去用户名）；旧机器死链接 `[路径](file:///Users/Apple/…)` 降级为行内代码（24 处，%20 已解码；历史规格文本不变、只去掉必断的链接语法）；3 处语义特殊行逐句改写（specs/13 的「去除硬编码路径」改「去除硬编码的本机家目录绝对路径」、OVERNIGHT_REPORT 里另一用户的路径改文字描述、根 AGENTS.md 的手工同步告警改为软链事实）。
- **`.pipeline` 归档**（提交见下）：16 个文件原样复制到仓库外 `~/reports/2026-12-13-ov-tuning-pipeline-archive/`（逐文件 `cmp` 校验一致后）从仓库删除；`docs/07` 9 处与调优 plan 7 处引用改为 `~/reports/2026-12-13-ov-tuning-pipeline-archive/<文件名>`；交接提示词的「运行时目录不要提交」清单保留 `.pipeline/` 并加注归档去向（防再犯提醒，不是归档引用）。
- **报告入位**：`OVERNIGHT_REPORT.md` `git mv` 到 `docs/reports/`（该目录在 README 索引里是目录粒度，无需逐文件登记）；tuning plan 的行号引用改新路径；OpenViking plan 两处历史审计描述加「2026-12-13 起移到 docs/reports/」括注（历史事实保留，现状可查）。
- **软链**：`cv-engine/claude.md` 从普通文件（100644）改为指向 `cv-engine/AGENTS.md` 的软链（120000，与根目录 `CLAUDE.md→AGENTS.md` 同模式），第 63 行的那处漂移随软链消失（以 AGENTS.md 为准）；`cv-engine/AGENTS.md:3` 的死 @import 行删除；根 `AGENTS.md` 的「两份手工同步」踩坑条目改写为软链事实。

## 怎么验证的

| 验证 | 结果 |
|---|---|
| 绝对路径清零 | `git grep -n '/Users/' -- '*.md'`（排除 `.pipeline`）= 0 行；改写计数 6+24+12+46+1=89 处覆盖全部 78 行，逐类抽样核对语义无损（`~/` 形式、行内代码化、%20 解码） |
| 归档完整性 | 16/16 文件复制后逐个 `cmp` 一致；`git ls-files .pipeline` = 0，`.pipeline` 目录已不存在 |
| 引用改写 | docs/07 9 处 + 调优 plan 7 处全部指向归档位置；残留 grep 仅剩任务定义行（plan/intent 描述 G-21 本身的句子，属历史记录，不属引用） |
| 文档校验器 | `scripts/check_docs_index.py`：0 missing / 0 broken |
| 门禁：minna-core | 773 passed / 4 skipped / 0 failed（`minna_test` 库，与本轮之前基线持平） |
| 门禁：cv-engine | pytest 231 passed + `go test ./...` 全 ok |
| E2E | 未跑——本批零前端文件改动（只有 md、软链和 `.pipeline` 删除），前端运行时不可能受影响；WP0.5 已验证前端全绿（74/4/0） |
| 资源收尾 | 无新建进程/端口；归档目录在仓库外 `~/reports/`（保留用途：文档证据引用指向它），无临时产物残留 |

## 提交号

- `7edf91b`：全部改动（路径清零、归档、入位、软链、功能记录与总表）主体提交；随后一个小提交修正本段提交号回填（首次回填写的是 amend 前的暂存号）。

## 没做的、已知问题

- **评测 JSON 快照里的绝对路径保留**：`docs/reports/eval/*/run_meta.json` 等 17 个 JSON 是评测脚本生成的元数据快照（`tree_minna_core`、`cases` 等字段记录当时在哪棵树跑的，是证据链事实）；`intent/*/repo-capabilities.json` 同理（记录探测时的仓库路径）。手改生成快照等于改评测证据，K7 范围明确是 Markdown，故不动。
- **活代码里的绝对路径保留**：`cv-engine/frontend/e2e/wave6-media.spec.ts:10`（本机测试素材路径）、`minna-core/evals/run_eval.py:65` 与 `minna-core/scripts/ov_*.py` 的默认 env/manifest 路径是运行默认值，改动会影响行为，不在 K7 文档范围；后续波次若清理需各自带测试。
- `specs/09/10/11` 等 2026 年 11 月的历史规格里 `~/project/...` 仍指向仓库外的历史目录（`Ask-Dr-Minna-Agent`、旧 `OV` 检出），路径格式可移植但目标未必存在——历史规格按惯例不改写内容。
- OpenViking plan/intent 里描述「当时仓库根有未跟踪的 OVERNIGHT_REPORT.md」的句子保留原措辞（当时事实），已加括注指出现状。
