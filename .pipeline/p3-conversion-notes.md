# OV-P3 转换笔记（6 本试点书 PDF → Markdown）

生成日期：2026-12-12
转换器：`minna-core/scripts/ov_convert_pilot_books.py`
运行环境：D-5 指定的 OpenViking 工具 venv（`/Users/haizhao/.local/share/uv/tools/openviking/bin/python`，含 pdfplumber 0.11.11；minna-core 运行时依赖未加 pdfplumber）
输入：`/Users/haizhao/project/minna/OV/books_manifest.json` + `/Users/haizhao/project/minna/000-Assets/Parenting books/` 下 6 个 PDF
输出：`/tmp/ov_pilot_md/<slug>.md`（Runbook 5.3 第 1 步产物，导入后按资源生命周期清理）
健康门（全部通过）：H3 节长 ∈ [520, 1850]、H2/H3 标题 ≤40 字符、OCR 脏字 = 0、每本书一个 H1

## 一、切片参数（设计 5.2 落地值）

- 全局：H1 唯一书名；H2 章节 ≤40 字符；H3 目标 600–1600，硬区间 [520, 1850]
  （OV `MarkdownParser`：`DEFAULT_MIN_SECTION_CHARS=512` 以下合并、`max_section_chars=2000` 以上硬切、`_sanitize_for_path` ≤50 字符）
- xian（繁体中文，单栏 A4，字号信号 24.8=章 / 14.3=节）：H2 按字号，目录页（≥3 条引导线）与页眉页脚行剔除，章节前泄漏行剔除；合并目标 600
- wbc（英文电子版，无字号信号，纯文本标记）：H2 用 CHAPTER/INTRODUCTION:/CONCLUSION/Acknowledgments 标记；H3 用 `Whole-Brain Strategy #N`（标题取自目录页 5–9 的 strategy→title 映射）；章节按段落切成 1000–1600 的 chunk
- iy ×4（横版 2-up 扫描）：按页中线切左右栏，页眉带（top<32）剔除，首页小字剔除；H3 用 `STEP ONE..SIX` 与 Title-case 独立短行；手写图注 OCR 垃圾剔除

## 二、OCR/排版修复（保守词典 + 语料统一词模型）

机制：全部 6 本先抽取、组装（不修复），把所有原文喂进语料计数器（`feed_corpus`），再统一跑修复
pass——压扁英文串的切分用「书库自身词频 + macOS 词典回退」的 Viterbi 单词模型（ unseen 词典词伪计数
0.05、屈折词干 0.2、`a`/`i` 有真实词频），保证 `message` 胜 `mess age`、`are adults` 胜 `area dults`、
`needs to be done` 胜 `need stobed one`。解析不了的串一律原样保留（保守降级）。

修复规则计数（最终一轮）：

| 书 | squashed_latin | token_split | period_glue | comma_glue | interior_caps |
|---|---|---|---|---|---|
| xian | 63 | 13 | 15 | 5 | 0 |
| wbc | 522 | 25 | 1 | 0 | 4 |
| iy-control | 44 | 3 | 0 | 0 | 0 |
| iy-problem | 47 | 2 | 0 | 0 | 0 |
| iy-teaching | 45 | 0 | 0 | 0 | 0 |
| iy-teachers | 54 | 3 | 0 | 0 | 0 |

专项修复（沿用并扩展）：`01ildren`→`Children`、`you7`→`you?`、`/\s`→`A's`、内部大写小写化
（`sOlving`→`solving`）、`col~ laboration`→`collaboration`、teache1 类数字替换、软连字符跨行拼接、
`respectfully.I`→`respectfully. I`、`Bryson,Ph.D.`→`Bryson, Ph.D.`、`Pdfpp.8`→`Pdf pp. 8`。

## 三、健康门结果（exit 0，6/6 PASS）

| slug | 页 | H2 | H3 | 总字符 | min | p50 | max | 脏字 |
|---|---|---|---|---|---|---|---|---|
| dr-minna-library-xian-lian-xin-zai-jiao-lu | 41 | 16 | 16 | 16,819 | 547 | 1,060 | 1,405 | 0 |
| the-whole-brain-child | 232 | 9 | 207 | 304,625 | 572 | 1,538 | 1,761 | 0 |
| iy-control-upsetting-thoughts | 8 | 1 | 23 | 27,160 | 522 | 1,336 | 1,643 | 0 |
| iy-problem-solving-between-adults | 7 | 1 | 25 | 26,067 | 591 | 988 | 1,819 | 0 |
| iy-teaching-problem-solve | 8 | 1 | 25 | 30,825 | 594 | 1,326 | 1,742 | 0 |
| iy-working-with-teachers | 8 | 1 | 26 | 33,781 | 576 | 1,428 | 1,848 | 0 |

## 四、人工抽检结论（6 份 .md 已逐一开卷）

1. **xian**：繁体保真（家長示範語句的繁/简/英三语块完整）；16 章各自一个 H3；来源提示中的英文引文
   已从压扁态完整复原（`Our styles may not be identical, but I want the child to receive the same
   message: there are limits in this family, …`）；引用块渲染为 `（PDF pp. 8–26）`。
   残留：重要說明 leaf 里仍带少量前置页噪音（`目 錄iii iv`）；正文段落中夹有页码+页眉行
   （如「4第一章　管教的目的…」，来自 PDF 版面把页眉与正文排在同一行）。
2. **wbc**：207 个 leaf 全部挂到对应 Strategy 标题，章节切分读感连贯（Strategy #1 样张为标准成段英文）；
   语义顺序与原书一致。
3. **iy-control**：STEP 结构完整；第 9–11 页的 Depression/Anger Cycle 手绘图注仍有部分嵌入正文
   （`Messy living room. T "I'm a terrible parent." of depression and and spanking. …`）——可读性差但不产生脏字，
   单 leaf 内占比小，不影响主题检索。
4. **iy-problem / iy-teaching**：标题层与正文干净，样张无 OCR 残留。
5. **iy-teachers**：正文干净；发现 2 处跨页断词残留（`sup port`、`relation-`+`ships`→`ships`），
   来自 2-up 扫描的栏/页边界连词丢失，量级为个位数单词。

## 五、已知边界（如实记录）

- iy 书 1 个 H2：书本身是单章小册子（H3 承载 STEP/小节结构），符合「H2=章节」语义，非转换缺陷。
- iy 扫描件的手写图注只能做到「剔除+少量嵌入」，无法复原成结构化文本。
- 跨栏/跨页断词（`sup port` 类）为 pdfplumber 栏切分的已知损耗，未逐个修复；量级个位数。
- 全部 6 本书保持语言保真（Spec M10）：未做任何翻译。

## 六、复现命令

```bash
/Users/haizhao/.local/share/uv/tools/openviking/bin/python \
  minna-core/scripts/ov_convert_pilot_books.py \
  --manifest /Users/haizhao/project/minna/OV/books_manifest.json \
  --slugs dr-minna-library-xian-lian-xin-zai-jiao-lu,the-whole-brain-child,iy-control-upsetting-thoughts,iy-problem-solving-between-adults,iy-teaching-problem-solve,iy-working-with-teachers \
  --out-dir /tmp/ov_pilot_md --stats-json /tmp/ov_pilot_md/stats.json
```

exit 0 = 全部 PASS；exit 1 = 存在越界/脏字/标题超长（problems 逐条打印）。
