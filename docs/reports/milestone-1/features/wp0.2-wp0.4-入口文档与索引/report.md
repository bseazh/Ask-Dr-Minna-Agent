# WP0.2–WP0.4 入口文档收敛与索引校验 · 记录

## 一句话效果

原来「这个项目现在做到哪了」没有唯一答案：根目录 HANDOFF.md（105 行，现状停在 11-19）、specs/00 认知地图、README（105 行）、docs/00 旧版各说各的，docs/ 索引只覆盖约一半文件，且没有任何机制拦住「新文档不登索引」「移动文件不修链接」。现在仓库收敛为唯一入口 docs/00（50 行）+ ≤30 行 README，历史文档全部搬进 docs/history/（开头一行写明被谁取代），docs/README 全目录索引，且新增自动校验脚本挂进测试门禁——漏登索引或断链直接让测试变红。

## 改前

> 2026-12-12 在 main `3b1fda4` 上实测或打开文件核对。

1. 四个入口各说各话：根 `HANDOFF.md`（105 行，自述「现状描述停在 2026-11-19」）、`specs/00_认知地图与执行总纲.md`（已被后续文档取代但还放在现役 specs/ 里）、`README.md`（105 行，命令与 docs/00 重复）、`docs/13_项目目录与文件功能地图.md`（220 行，实测 126 条目录条目里 50 条指向不存在的路径，如 `admin-web/`、`server/internal/agenttask` 之外还列了 `src/components/ChatPanel.vue` 等已不可达文件）。
2. `docs/README.md`（59 行）只链接部分顶层文档，`api/`、`diagrams/`、`history/`、`plans/`、`reports/`、`research/` 六个子目录零覆盖；没有任何校验。
3. 归档动作（K2）没做：被取代的文档留在原位，agent 和新人分不清哪份是现行口径。
4. 体检/评测报告（`docs/reports/checks/` 3 份）被 git 跟踪，每次重跑都产生待提交噪音。

## 改后

```
# 唯一入口链（改后）
README.md（22 行，项目一句话+入口链接+快速命令）
  → docs/00_项目现状与入口.md（50 行，新建：项目是什么/做到哪/先读什么/去哪查什么/红线速记）
    → AGENTS.md（命令与红线） → docs/README.md（66 行全目录索引）
```

配套变化（diff 见提交）：

- **归档（K2）**：`HANDOFF.md`、`specs/00_认知地图与执行总纲.md` git mv 进 `docs/history/`，各加「已被取代（2026-12-12，WP0.2）」头部行；内部相对链接按新层级重写（HANDOFF 16 处、总纲 14 处，含 `](../docs/`→`](../`、spec 链接改 `](../../specs/…)` 并还原自引用）；`devpack/00_总索引.md`、`docs/17` 里指向根 HANDOFF 的引用改为 `docs/history/HANDOFF.md`（已归档）。
- **全目录索引（K2）**：`docs/README.md` 重写为六区（现状入口/定版口径/执行方案/验收运维/子目录/编号说明），覆盖顶层 23 个文件 + 全部 6 个子目录；`specs/`、`intent/` 链目录。
- **校验挂门禁（K3）**：新建 `scripts/check_docs_index.py`（118 行）——curated 覆盖（docs 顶层 .md/.html + 18_架构全景图.png 逐文件）、子目录覆盖（立即子目录必须以 `name/` 带斜杠出现在索引文本，防子串误命中）、断链检查（tracked md 的相对链接目标存在性，跳过外链/锚点/绝对路径，剥 obsidian `@` 前缀、unquote 解码 %20）；`minna-core/tests/scripts/test_docs_index.py` 5 个测试把它挂进 `run_domain_tests.sh all` 门禁：2 个活仓断言（0 missing / 0 broken）+ 3 个合成夹具（沙盒里故意造未登索引文档、未登索引目录、断链，校验器必须报得出来——防校验器静默失效还保持绿灯）。
- **文件地图（K4 部分）**：`docs/13` 按 2026-12-13 实际仓库结构全量重写（220→152 行），50 条幽灵条目清零，新增「功能 → 文件」速查表 16 行全部真实路径。
- **验收表（K4 部分）**：`docs/07` M1 区重塑——旧 ACC-M1-01~04（验证码登录时代）作废并写明原因，新登记 ACC-M1-05~10（邀请码注册旅程、5 次锁定、运营重置、生产强制关闭、bootstrap 建号、手机号脱敏）；统计 35→37；变更记录 v16。
- **部署入口页（K4 部分）**：`docs/08` 「入口脚本现状」按实际仓库根 `scripts/` 清单改写，补 `bootstrap_staff.py` 与 `accounts` 测试目标。
- **检查产物（K8 部分）**：`.gitignore` 加 `docs/reports/checks/` 与 `*.check-report/`，`git rm -r --cached` 取消跟踪 3 份旧体检报告（文件留在磁盘，历史证据在 git 历史里）。
- 首跑校验器即抓出真实断链一批（归档错位链接、obsidian `@` 前缀、`%20` 编码），全部修清后才归零——门禁第一轮就证明了自己有用。

## 怎么验证的

| 验证 | 结果 |
|---|---|
| scripts 门禁（含 5 个新测试） | 30 passed（原 25 + 新增 5），0 失败 |
| minna-core 全量回归（`run_domain_tests.sh all`） | 773 passed / 4 skipped / 0 failed（基线 768 过 + 新增 5，零回退） |
| 校验器终验 `python3 scripts/check_docs_index.py` | `0 missing / 0 broken`，退出码 0 |
| 变异检查 1：造一个未登索引的文档 | 门禁变红：`docs index coverage: 1 missing` ✔（删除后归零） |
| 变异检查 2：文档里写一条指向不存在文件的链接 | 门禁变红：`markdown links: 1 broken` ✔（删除后归零） |
| 校验器自身防失效（合成夹具 3 个） | 故意让校验器「该报不报」的场景全部被抓：未登索引文档/目录/断链各 1 例必须报出 ✔ |

## 提交号

`a8838e7`（2026-12-13，main）。

## 没做的、已知问题

- ~~WP0 剩余两件没在本批~~：均已后续完成——死代码删除见 [wp0.5](../wp0.5-死代码删除/report.md)；绝对路径与 `.pipeline` 归档见 [wp0.6](../wp0.6-断链清零与归档/report.md)（入库 Markdown 绝对路径清零、`.pipeline` 16 个跟踪文件按 Q-13 移出仓库归档到 `~/reports/2026-12-13-ov-tuning-pipeline-archive/`、引用改归档位置）。
- ~~校验器的断链检查只管 tracked md 的**相对**链接~~：家目录绝对路径已在 WP0.6 清零（见上条）。
- `docs/00` 的「现在做到哪」一节是快照（2026-12-12），里程碑进度以总表为准，此处只写到里程碑级；总表每次更新后需人工对一遍 docs/00 的里程碑行（已列入 WP0 收尾核对项）。
