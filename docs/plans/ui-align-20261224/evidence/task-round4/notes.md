# Round 4 Evidence — 知识库管理页：书架行高统一 + OV 检索测试卡挪页尾（feat/ui-align-20261224）

日期：2026-12-25 · 截图：本地栈 vite 5299（resident）→ minna-core 18118（minna_e2e 库），ops 账号 password login 注入 `minna_admin_token`，1440×900 fullPage。来源 `http://localhost:5299/admin/knowledge`。

## 一、改前问题与根因

**缺陷 1（书架行高不一）**：`.row-title` 仍是 Round 3 的两行 `-webkit-line-clamp: 2`（且带 `overflow-wrap: anywhere`）。英文长标题（用户红框行「DR Minna Library Xian Lian Xin Zai-Jiao LU」）折成两行，行内文本块 38–39px（单行行 20px），整行比其他行高约 1/3–1 倍；其余行标题短，看起来"单行"，于是全表行高肉眼不一致。注意：`.row-sub`（描述行）在 Round 3 已是单行 nowrap ellipsis，用户看到的"描述折两行"实际是标题行的两行 clamp。

本机 minna_e2e 库的 20 行全是短标题版本行，缺陷不复现 → 用客户端 DOM 注入用户红框同款长英文标题行（不落库）做复现：`before-defect1-repro.png` 首行 titleH=39（2 行）、rowH=81 vs 其余 62。

**缺陷 2（检索测试卡占首屏右上）**：`.kb-columns` 双栏 grid（`minmax(340px,5fr) minmax(320px,4fr)`）把「OpenViking 实时检索测试」放在新建上传右侧（`before-knowledge.png` 首屏右上）。检索测试是调试工具，按 modern web 层级原则不该占首屏黄金位置。本机未安装「modern-web-guidance」技能，按标准 modern web 布局层级（首屏 = 主任务，页尾 = 辅助工具）执行。

## 二、修复（只动布局；检索功能、数据流、i18n 未动）

1. **行高统一**：`.row-title` 由两行 line-clamp 改为统一单行省略（`display:block; white-space:nowrap; overflow:hidden; text-overflow:ellipsis`），与 `.row-sub` 一致；全文悬停走已有 `:title`（4 处 row 均已带）。
2. **配套列约束（关键）**：单行 nowrap 在 auto table layout 下会成为列 min-content——实测长标题把表撑到 1464px（wrap 只有 1118px），授权来源列被挤成 4 行、**全表行高又变成 95px**。故给书架标题单元格加 canonical table-ellipsis 配方 `td.cell-title { max-width: 0 }`（标题列拿内容定宽列之后的剩余宽度，`th.col-title` 的 min 260/max 460 仍生效），内层 overflow-hidden 触发省略号。该约束只挂在新 class 上，不碰空态 colspan 行。
3. **OV 测试卡挪页尾**：删 `.kb-columns` 双栏 grid（含 1100px 媒体查询里的对应规则），页面改为单栏流：KPI → 新建上传（全宽单栏）→ 知识书架 → 页尾「OpenViking 实时检索测试」全宽卡；`.search-row` 加 `max-width: 560px` 保持全宽卡内输入框可用宽度。template 顺序调整 + 文件头注释更新。

## 三、验证与证据

| 截图 | 状态 | 核对点 |
| --- | --- | --- |
| `before-knowledge.png` | 改前 | 首屏右上=检索测试卡（缺陷 2 实拍） |
| `before-defect1-repro.png` | 改前 + 注入长标题行 | 首行标题折 2 行、行高 81 vs 其余 62（缺陷 1 根因实拍，程序量测 titleLines=2） |
| `after-knowledge.png` | 改后 | 首屏无检索测试卡；单栏 KPI→上传→书架；页尾=检索测试卡；20 行全 62px（量测 rowH distinct={62}） |
| `after-defect1-repro.png` | 改后 + 同款注入 | 长标题单行省略（titleH=20、clipped=true，title 属性有全文）、22 行全 62px（rowH distinct={62}）、授权列不再被挤 |

- 注入为纯客户端 DOM（复现用，不落库）；注入节点补了 Vue scope 属性使 scoped 样式真实生效。
- 闸门（worktree feat/ui-align-20261224 终态）：`npm run type-check` OK；`npx vitest run` 20 files / 168 tests 全绿；`MINNA_E2E_DATABASE_URL=… npx playwright test e2e/10-admin.spec.ts` 2 passed；`bash scripts/ci.sh` ALL GREEN（hex 25 ≤ 基线 673，本次零新增）。
- 本页 e2e 引用（`wave8-upload-center.spec.ts` 的 `.wb-table .row-title`）不受影响。
