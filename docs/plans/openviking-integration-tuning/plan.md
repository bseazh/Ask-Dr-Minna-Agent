# Plan: 周博士对话质量调优——检索接线、召回评判、跨会话回访、语言跟随、书库重处理

Status: draft · Date: 2026-12-11
Reviewed by: 待提出人审核 · Accepted by: —

方案依据：`intent/openviking-integration-tuning/intent.md@working-tree` + `intent/openviking-integration-tuning/spec.md@working-tree`（提出人 2026-12-11 accepted；场景 T-1~T-15、需求 M1-M13、验收 AC-T1~AC-T9 以 spec.md 为准）。

## Baseline and upstream anchors

| 锚点 | 修订/基线 | 确认依据 | 执行依赖或集成条件 |
|---|---|---|---|
| 当前代码 | `main@dc155a2`（2026-12-11 只读扫描） | 全部挂点行号已逐个打开核对（见下节） | — |
| OV MarkdownParser | `~/project/minna/OV/openviking/parse/parsers/markdown.py`（仓库外运行时依赖，非上游任务） | 已读文件头：章节标题层级切目录、<512 字符小节合并、>2000 字符单文件、超长无子节按段落切、解析期无 LLM 调用（语义摘要走 SemanticQueue） | 试点书重导入前确认 OV 实例（1933/1934）可用 |
| 评测栈 | 两轮离线评测已实跑通（eval_p6、eval_p7_20261210-203743；ACC-OV-23~26 ✅ 2026-12-10） | `docs/07_验收对照表.md:212-215` | 各 Phase 收尾评测回归 |

无 `upstream-expected` 项：全部改动文件在当前基线上已存在；本任务无上游任务依赖。

## 已核实的代码挂点（执行时直接消费，不必重新排查）

以下行号全部在 `main@dc155a2` 上打开核对过。与 intent/spec 文字的两处修正已标注。

**检索两把锁与既有 promoted 路径**
- `minna-core/minna/brain/app.py:836-838` — `rag_allowed = stage == sm.STAGE_4`（阶段闸，注释 836-837「ONLY the advice stage reaches OpenViking」）。M1 要求语义不变。
- `minna-core/minna/brain/guideline_router.py:615-621` — 判断器阶段钳制（`if retrieve_wanted and next_stage != guidelines.retrieval_stage:` → 清空 wanted/query，日志 reason=`retrieve clamped`）。**主要改点**。
- `minna-core/minna/brain/guideline_router.py:603` — 钳制上方注释「only the advice stage may want retrieval」（T-15 契约下线须同步改）。
- `minna-core/minna/brain/guideline_router.py:464-480` — `_JUDGE_SYSTEM_PROMPT`，其中 :478 准则文本「只有建议阶段才允许 retrieve.wanted=true」（M1 准则文本改点）。
- `minna-core/minna/brain/dialogue_guidelines.yaml:146-150` — `retrieval.allowed_stage: stage_4_advice` + 注释；`guideline_router.py:196-199` 对该 YAML 值做硬校验（必须 == STAGE_4）。**YAML 值不改**（阶段闸语义保持），只改注释与钳制逻辑。
- `minna-core/minna/brain/guideline_router.py:498-499` — `RouterDecision.retrieve_wanted / retrieve_query` 字段（判断器输出结构，M1 不改结构）。
- `minna-core/minna/brain/app.py:879-896` — `_retrieve_promoted`（以 `stage=sm.STAGE_4` 硬编码调 `retrieve_context_deep`，:889）。
- `minna-core/minna/brain/app.py:917-935` — `_finalize_retrieval`；:928 `if decision.retrieve_wanted and not rag_allowed:`（非流式 promoted 检索路径，已存在）。
- `minna-core/minna/brain/app.py:1117-1129` — 流式路径：:1123-1124 promoted 判定，:1125-1128 补发 searching frame（已存在）。
- **核对新增（spec 未列）**：`minna-core/minna/brain/knowledge.py:610-611` — `retrieve_context_deep` 对 `stage != 'stage_4_advice'` 硬断言 raise。知识直问轮走 `_retrieve_promoted`（传 `stage=sm.STAGE_4`）不会触发；**结论：此断言零改动**，但执行时须写一条测试锁住「promoted 任意阶段可调、直调非 advice 阶段仍拒绝」的边界。
- `minna-core/minna/brain/knowledge.py:58` — `MIN_RELEVANCE_SCORE = 0.45`（无命中判定阈值，M2 相关）。
- `minna-core/minna/brain/knowledge.py:584-611` — `retrieve_context_deep` 入口。
- `minna-core/minna/brain/app.py:699` — `channel = _normalize_channel(...)`，值集 voice（默认）/text/summary（app.py:289-297）。

**冷启动恢复与回访**
- `minna-core/minna/brain/app.py:740-747` — 冷启动分支：:741-743 `_fetch_session_memory` → `sm.restore_memory`（仅同 session PG 记忆）；:747 `state.longterm_facts = await longterm_memory.session_facts(session_id)`（OV facts 文档只进 prompt，不反解析）。
- `minna-core/minna/brain/app.py:492-512` — `_fetch_session_memory`（跨 session 时 `found:false` → None）。
- `minna-core/minna/brain/state_machine.py:301-349` — `restore_memory`：**已支持** core_topic/key_facts/slots 回填（:320-344）与 has_real_concern→stage_1 提升（:346-348）。M4 的扩展点 = 新增「OV facts 文档文本 → snapshot payload 形状」的确定性反解析函数，产物交给它，`restore_memory` 本体预期零改动或微调。
- `minna-core/minna/brain/ov_client.py:122-144` — `memory_facts`（`{"exists","length","content","mod_time"}`，按 parent 隔离）。

**语言 pin 与语言块**
- `minna-core/minna/brain/app.py:693-697` — `language = normalize_language(header or body)`（M7 挂点：检测结果覆盖 pin，检测不出才落 pin）。
- `minna-core/minna/brain/prompts.py:389-392` — `normalize_language`（三档 zh-CN/yue/en，别名表 :360-386）。
- `minna-core/minna/brain/prompts.py:395-438` — `build_language_block`（yue 块 :404-418、en 块 :419-431、默认 zh-CN :432-438；zh-Hant 块插入点）。
- `minna-core/minna/brain/app.py:129` — `KNOWLEDGE_INSTRUCTION`（:975 拼接进 system；M8 繁体转写指令落点之一）。

**记忆写入泄漏链（M6，链路修正）**
- intent 所述「`memory.py:128` 落库」经核对修正为：`brain/memory.py:128` 的 `SUBJECT_CHILD = "child"` 只是槽位守卫常量（:199 用于拦截非 child 路径的孩子年龄事实），**不是落库点**。真实违规链路：
  1. `brain/state_machine.py:85-88` 主题枚举（`TOPIC_CHILD = "child"`，:86）；
  2. :419-421 `state.topic_subject = detect_topic_subject(...)` → regex 检测结果「child」进槽位；
  3. `minna-core/minna/domains/memory_commit/service.py:69-90` — `SLOT_TOPIC_SUBJECT="topic_subject"` + `SLOT_LABELS`（:80 `SLOT_TOPIC_SUBJECT: "核心困扰"`）+ `BACKFILL_LINE_TEMPLATE = "【补充】{label}：{value}"`（:90）；
  4. :913-968 `reconcile_six_slots` 把「核心困扰：child」回填进长期记忆文档（注意 :950-956 只有 `tried_methods` 强制家长原话证据，topic_subject 无此检查）；
  5. `evals/metrics.py:202` `hallucination_rate` 对文档字面检查 → 「child」非家长原话 → 违规（eval_p7 幻觉率 0.2 的 2 条违规即此源，ACC-OV-25 证据列）。
- `brain/state_machine.py:627-632` — `_TOPIC_CORE_LABELS`（core_topic 初始锚落「孩子的事」等中文标签，**不违规，保留不动**）。
- 原话片段风格参照：`brain/memory.py:131-158` `extract_rule_facts`（regex 命中前后窗口的短口语片段）。

**降级话术（M9）**
- `minna-core/minna/brain/app.py:140-157` — `FALLBACKS`（:140，无「语音」字样，不动）/`DEGRADES`（:146，三条全带「语音」字样，扩 channel 维）/`EMERGENCIES`（:152，不动）。消费点 `_generate_answer`:948-952。

**书库导入与重导入入口**
- `minna-core/minna/worker/ov_ingest.py:395-432` — `_build_preview`：PDF 本地提取文本层转 markdown（:413-416），无文本层交 OV 自解析（:417-422 `pdf_deferred`）。M10 改点。
- `minna-core/scripts/ov_reimport_books.py` — 已存在（manifest 驱动 `_import_book` :77、`--verify-only` :163、shelf 校验 :142）。试点替换模式在此扩展。
- 18 本书 slug 见 `brain/knowledge.py` BOOK_TITLE_MAP；《先连心》slug `dr-minna-library-xian-lian-xin-zai-jiao-lu`（knowledge.py:60-61，boost 后缀常量同处）。

**三层偏置（M11 消融三点，已核对）**
- `brain/knowledge.py:456-477` — `_select_slots`：:475 `take(dr_hits, 2)`（top-3 里 2 席 pin 给《先连心》）。
- `brain/knowledge.py:420-424` — `_prioritize_dr_minna`（《先连心》命中前置）。
- `brain/knowledge.py:663-676` — 首查无《先连心》命中时追加繁体后缀 `DR_MINNA_BOOST_QUERY_SUFFIX`（:61，'先連心 再教路 周敏'）再搜一轮（:670）。

**评测件**
- `minna-core/evals/datasets/replay_cases.yaml`（77 行，2 条用例；字段 facts/forbidden_memory/commit_between/expect_no_ask/expect_clarify/expect_new_issue；结构由 `tests/domains/test_evals_datasets.py` 校验）。
- `minna-core/evals/datasets/retrieval_golden.yaml`（123 行，22 问黄金集，any_of 口径；加问只改此文件）。
- `minna-core/evals/retrieval_probe.py`（189 行：探针直调 deep retrieval，:129 `uris[:3]` 固定 K=3，无 K 曲线无消融开关）。
- `minna-core/evals/metrics.py:202` — `hallucination_rate`（M12 断言扩展处）；`evals/judge.py`（AI 裁判，引用质量打分扩展处）；`evals/run_eval.py`（:880 写 `summary.md`，md 逐字稿输出扩展处；`--compare-with` 出 compare.md :592/:678）。
- 逐字稿 HTML 全览页：上轮产物已有（`docs/reports/eval/eval_p7_20261210-203743_transcripts.html`，报告层脚本生成，未入库）；M13 的 md 逐字稿由 `run_eval.py` 直接产出最稳，HTML 生成器位置执行时定位复用。

**既有测试与开关**
- `minna-core/tests/domains/test_brain_guideline_router.py`、`test_brain_state_machine.py`、`test_brain_memory.py`、`test_memory_commit.py`、`test_brain_knowledge_deep.py`、`test_evals_datasets.py` 等（brain 行为测试都落 `tests/domains/`）。
- 判断器总开关 `MINNA_ROUTER_ENABLED`（`guideline_router.py:348-350`，**默认 OFF**）。评测/试点环境须显式开；关闭时 M1/M5 行为不存在、维持现状（不加平行机制，见 Alternatives）。

## 设计决定（执行前拍板，spec 移交本 plan 的项）

1. **行为挂在判断器上**：M1/M5 全部经 `MINNA_ROUTER_ENABLED=1` 生效；判断器关闭的部署维持现状（检索仍仅 advice，回访确认句不出现）。理由：规则机没有问题类型概念，另起平行机制违反「动手前先搜现成能力」。评测与试点配置显式开开关；开关本身可秒级回滚全部新行为。
2. **`retrieve_context_deep` 的 stage 断言不动**（knowledge.py:610-611）：知识直问轮一律走 `_retrieve_promoted`（已传 `stage=sm.STAGE_4`），语义是「promoted 检索按 advice 深度预算跑」，断言继续拦住绕过 app 层的误用。
3. **`retrieval.allowed_stage` YAML 值与 :196-199 硬校验不动**：阶段闸语义（M1）保持；放宽的只有 :615 钳制逻辑。YAML :147 注释同步改（下线清单的一部分）。
4. **DEGRADES 两维结构**：`DEGRADES[language][channel_key]`，`channel_key ∈ {voice, text}`（summary 归 text——读回卡是文字）；voice 保留现文案，text 档去掉「语音」字样。FALLBACKS 只在 Phase ④ 补 zh-Hant 档，不加 channel 维。
5. **消融开关用函数参数不用 env**：`retrieve_context_deep` 加 `max_slots: int = 3` 与 `ablate: dict | None = None`（keys `dr_pin`/`dr_priority`/`dr_boost`，None=全开=生产行为逐字节不变）；探针进程传参。生产调用方零改动。
6. **facts 反解析是确定性函数，不是 LLM**：按行前缀映射、值原样截断 ≤30 字、枚举行黑名单跳过、失败槽保持未填。落点建议 `brain/memory.py`（与 snapshot 同层）。

## Files that change

| 状态 | 文件 | 动作 | Phase | 为什么 | 执行前核对 |
|---|---|---|---|---|---|
| existing | minna-core/minna/brain/guideline_router.py:464-480,603-621 | 修改（准则文本 + 放宽钳制） | ① | M1 | 行号与语义已核对 |
| existing | minna-core/minna/brain/dialogue_guidelines.yaml:146-150 + stage_0/stage_4 准则 | 修改（注释 + 回访/知识直问准则文本） | ①② | M1/M5 | YAML 值不动仅文本 |
| existing | minna-core/minna/brain/app.py:146-152,948-952 | 修改（DEGRADES 两维 + 消费点） | ① | M9 | channel 值集已核对 |
| existing | minna-core/minna/brain/app.py:740-747,492-512 | 修改（冷启动加 OV facts 反解析分支） | ② | M4 | restore_memory 已支持 slots |
| existing | minna-core/minna/brain/memory.py 或新文件 brain/facts_parse.py | 新增/修改（反解析纯函数） | ② | M4 | new-by-this-task 路径开工时定并回填本表 |
| existing | minna-core/minna/domains/memory_commit/service.py:69-90,913-968 | 修改（topic_subject 回填改家长原话片段 + 枚举黑名单） | ② | M6 | 链路已核对 |
| existing | minna-core/minna/brain/prompts.py:360-392,395-438 | 修改（zh-Hant 别名 + 语言块） | ④ | M7 | 三档现状已核对 |
| existing | minna-core/minna/brain/app.py:693-697,129 | 修改（检测覆盖 pin + 转写指令） | ④ | M7/M8 | 挂点已核对 |
| existing | minna-core/minna/brain/knowledge.py:456-477,420-424,663-676,584-611 | 修改（max_slots/ablate 参数，默认全开） | ③ | M11 | 三点偏置已核对 |
| existing | minna-core/evals/retrieval_probe.py | 修改（K=1..8 曲线 + 消融矩阵 + S3 落 md） | ③ | M11 | 189 行已通读关键段 |
| existing | minna-core/minna/worker/ov_ingest.py:395-432 | 修改（PDF→章节级 markdown） | ③ | M10 | 已核对 |
| existing | minna-core/scripts/ov_reimport_books.py | 修改（6 本试点替换模式：导新→验证→删旧） | ③ | M10 | 已存在已核对 |
| existing | minna-core/evals/datasets/replay_cases.yaml | 修改（expect_citations/expect_language/回访断言 + b1 三场 + 语言用例） | ①④（分批加） | M12 | 结构校验测试在 test_evals_datasets.py |
| existing | minna-core/evals/metrics.py, judge.py, run_eval.py, gate.py 阈值表 | 修改（断言扩展 + 引用质量裁判 + transcripts.md + 归档断言）；**thresholds.yaml 不动** | ①④ | M12/M13 | gate 阈值留空现状保持（P9 不做） |
| existing | minna-core/tests/domains/test_brain_guideline_router.py 等 | 修改/新增用例（含两通道反证测试） | ①②④ | M12/仓库约定 | — |
| existing | docs/07_验收对照表.md | 追加（AC-T1~T9 登记） | 每批合并前 | 仓库约定 | — |
| — | 生产书库（OV 实例内 6 本试点书切片） | 数据操作：新导入 → 验证 → 删旧切片 | ③ | M10 下线清单 | 试点书清单开工时从 manifest 拍定 |

不触碰：`cv-engine/`（数字人渲染、ASR/TTS、引擎）、语音通道语言行为（M7 范围限定文字通道）、`evals/datasets/thresholds.yaml`。

## Order of work

依赖序：① 放锁是后续引用断言与回访给方法的前提；② 与 ① 无代码依赖但评测上承接（回访确认后「直接给方法」复用 ① 的 promoted 路径）；③ 独立（探针直调），但其「引用质量裁判」需要 ① 产出的真实引用轮；④ 收尾统一评测。**最险一步（① 的钳制放开）最先做且单独成批**，靠总开关可秒回滚。

### Phase ① 检索接线 + 降级话术分通道（M1/M2/M3/M9，T-1/T-2/T-10/T-15）

- [ ] 1. `guideline_router.py`：:478 准则文本改「家长明确要方法/知识（怎么办/怎么做/怎么教类）时 retrieve.wanted=true 并给 ≤200 字检索词，不限阶段；闲聊、纯情绪、摸底问答轮不置 wanted」；:603 注释与 :615-621 钳制放宽（wanted 不再因 `next_stage != retrieval_stage` 被清掉；`retrieve clamped` 日志路径保留给真正的非法载荷）
- [ ] 2. `dialogue_guidelines.yaml:147` 注释改为新契约表述；确认 stage_0~stage_3 的 ask_rules 不与新准则冲突（冲突则改准则措辞，不动阶段预算）
- [ ] 3. 验证 `_finalize_retrieval`（app.py:917-935）与流式 promoted（app.py:1123-1129）对任意阶段知识直问轮生效：**预期零改动**，跑通即证；若 citations 缺 section/depth 字段再做微调并记录
- [ ] 4. 确认 M3：知识直问轮阶段推进仍由判断器 next_stage 决定（`allowed_next_stages` 一次一阶段结构保证，guideline_router.py:397-410 不动）；摸底槽位照常收集（`merge_slots` 不动）
- [ ] 5. `app.py` DEGRADES 扩两维 + `_generate_answer`:952 消费点改造（voice/text；summary 归 text）
- [ ] 6. 测试（`tests/domains/`）：
  - 契约测试：非 advice 阶段知识直问轮 wanted 存活且 citations 非空；无命中（零结果/全低于 0.45）轮回复无新增兜底话术、无 citations（M2 裁决 B 裸答路径）
  - **反证测试（AC-T7）**：文字 + 流式两通道各一条；实现方式 = 契约断言「非 advice 轮 wanted 存活」，任何人恢复 :615 钳制后断言自动失败；测试内附注释指回 spec T-15
  - promoted 边界：直调 `retrieve_context_deep(stage='stage_2_discovery')` 仍 raise（knowledge.py:610 断言不被误拆）
  - DEGRADES：text 通道文案不含「语音」、voice 通道含（AC-T6）；判断器关闭（开关 off）时全部行为回归现状
- [ ] 7. 评测冒烟：`cd minna-core && ../cv-engine/.venv/bin/python -m evals.run_eval --cases evals/datasets/replay_cases.yaml --art-dir /tmp/eval_smoke_p1 --compare-with docs/reports/eval/eval_p7_20261210-203743_tested`（参数按 run_eval 现有 CLI 核对后执行），看：A 组知识直问轮 citations 非空计数、非知识轮 citations 保持空、faithfulness ≥ 0.9125 口径不回退
- [ ] 8. 合并说明写 T-15 下线清单（「仅 advice 检索」契约退役涉及：app.py:836-837 注释、guideline_router.py:603 注释、dialogue_guidelines.yaml:147 注释）；登记 `docs/07_验收对照表.md`

验证方式：`cd minna-core && ./scripts/run_domain_tests.sh all` 全绿；冒烟产物 citations 计数 > 0 且非知识轮为 0；反证测试在 `git diff` 恢复钳制一行后重跑必须失败（在 PR 描述贴失败输出）。

### Phase ② 记忆写入修复 + 跨会话回访（M4/M5/M6，T-3~T-6/T-9）

- [ ] 1. M6：`memory_commit/service.py` `reconcile_six_slots`——topic_subject 回填值改为从 `parent_words` 提取的原话短片段（新增 extract_rule_facts 风格函数，取主题信号首命中 ± 窗口，≤30 字）；「核心困扰」槽遇枚举值（child/family_relation/self_emotion）一律跳过不回填（存量脏数据防御）
- [ ] 2. M4：新增确定性反解析函数（文档行 → snapshot payload）：行前缀映射「核心困扰：/【补充】核心困扰：」→topic_subject、「孩子年龄:」→child_age、「家庭情况:」→relation_context、「试过:/试过的方法:」→tried_methods、「准备程度:」→parent_readiness、「主要带养人:」→caregiver_role，其余实质行进 key_facts；「核心困扰：child」枚举行黑名单跳过；挂进 `app.py:740-747` 冷启动分支（PG miss 且 OV facts exists 时反解析 → `sm.restore_memory`）；stage 不反解析（由回访判定与 has_real_concern 提升链处理）
- [ ] 3. M5：回访准则写进 `_JUDGE_SYSTEM_PROMPT` + `dialogue_guidelines.yaml` stage_0 准则：「画像里有上一场核心困扰 → 先一句回访确认（基线话术『上次咱们聊到〈老问题〉，这两天怎么样了？』）；家长确认或含糊回应（还行吧/嗯类）→ next_stage=stage_4_advice 且 retrieve.wanted=true 本轮直接给方法；明确新问题 → 正常摸底，旧记忆只做背景」
- [ ] 4. 测试：
  - 反解析：各前缀行→槽位；枚举行跳过；空/乱文档不填不炸；失败槽保持未填（M4 边界「不得编造槽值」）
  - memory_commit：topic_subject 回填为家长原话片段（AC-T3 字面可匹配）；枚举值回填被拒
  - 回访三分支：确认/含糊 → advice + 检索；新问题 → 摸底；`test_brain_guideline_router.py` 扩展
  - b1 三场用例：`replay_cases.yaml` `sleep_two_sessions` 扩三场（两次 commit_between）+ 回访断言字段（第二场回访确认句出现、确认后无共情追问、已答槽追问 ≤1、新问题分支正常摸底）（AC-T4）
- [ ] 5. 评测冒烟：三场用例重放——第二场第一轮出现回访确认句、`memory.json` hallucination=0（AC-T3/AC-T4 层面）
- [ ] 6. 回归口径：49 轮全集重放，faithfulness ≥ 0.9125 口径、四类失败计数不升；登记验收对照表

验证方式：`run_domain_tests.sh all` 全绿；冒烟 stdout 的记忆层行 `hallucination=0.0`、回放输出含回访确认句且「确认/含糊」轮带 citations。

### Phase ③ 书库 6 本试点重导入 + Recall@K 评判与偏置消融（M10/M11/S3，T-12/T-13）

- [ ] 1. `knowledge.py` 加 `max_slots: int = 3` 与 `ablate: dict | None = None` 参数（dr_pin→`take(dr_hits, 2)` 改 0 席；dr_priority→跳过前置；dr_boost→跳过繁体后缀重搜）；默认值=现行为逐字节不变；生产调用方（app.py:851/:887）零改动
- [ ] 2. `retrieval_probe.py`：K=1..8 曲线模式（探针传 `max_slots=8` 记录 top-8 URI，逐 K 算 Recall）+ 三层消融矩阵（3 开关独立 + 全开基线，共 4 组）+ 上下文预算核算（top-K 各片段字数 × `CONTEXT_LIMIT_TEXT=800`/条，累计到 system 预算）+ 结果落 md（S3，与三件套同目录）
- [ ] 3. `judge.py`：AI 裁判引用质量打分（「引用章节是否真回答了家长问题」，对 citations 轮逐条打分）；只出数不进门禁（与 `expect_new_issue` 同待遇）
- [ ] 4. 6 本试点书重转 markdown（5 本零召回 + 《先连心》；清单开工时从 manifest 拍定）：
  - 切片粒度参数（按 OV MarkdownParser 能力拍定）：**按章节标题层级组织 markdown（章=H1、节=H2），切片交给 OV parser 的章节目录逻辑；<512 字符小节合并与超长段落切分沿用 OV 默认**；摘要不在本地生成（OV SemanticQueue 负责）
  - 正文保原书语言；《先连心》保繁体（M10）
  - `ov_ingest.py:395-432` pdf 分支从全文平铺改为按标题层级重组（标题识别启发式按 6 本书实际版式调整；无法可靠识别的书退回 `pdf_deferred` 交 OV 自解析并记录）
- [ ] 5. `ov_reimport_books.py` 扩试点替换流程：**新导入 → 22 问黄金集对照验证 → 验证通过才删旧切片**（验证窗口内新旧并存是必要窗口，窗口与存留状态记入评测 summary）；删除动作即 M10 下线清单的执行项，同书不得双份留到合并之后
- [ ] 6. 评判与拍板（按数据，不在本 plan 预先定 K）：
  - K 终值决策规则：取 Recall@K 边际增益 <2 个百分点的最小 K，且 top-K 上下文累计不破文字通道 system 预算；结果 K∈[3,5] 直接采纳，出界回提出人裁决
  - 偏置决策表（每行须同时看 AI 裁判引用质量分，不许单看 Recall）：
    | 消融结果 | 解读 | 裁决 |
    |---|---|---|
    | 全关后 Recall@3 仍 ≥0.85 且引用质量不降 | 偏置在挤占 | 按问题类型触发或降 pin 至 1 席 |
    | 仅关 boost 后达标 | 繁体后缀是主因 | 去掉后缀重搜（改由重导入解决语言差） |
    | 全关后 <0.85、《先连心》席位是命中主体 | 偏置在撑召回 | 保留三层，从切片质量继续提升 |
  - 裁决结果回填本 plan（修订）并登记验收对照表（AC-T2）
- [ ] 7. 测试：消融参数默认值回归（生产调用行为不变——现有 `test_brain_knowledge_deep.py` 全绿即证）；K 曲线与消融 md 输出格式单测；替换流程 `--verify-only` 干跑
- [ ] 8. 验证（AC-T2）：`python -m evals.retrieval_probe --golden evals/datasets/retrieval_golden.yaml --top-k 8 ...`（参数按脚本核对）输出曲线 md；6 本重导后 Recall@3 ≥ 0.85；探针中位耗时不显著回退（基线 209ms 量级）

### Phase ④ 语言自动检测四档 + 评测集扩展与三件套留档（M7/M8/M12/M13，T-7/T-8/T-11/T-14）

- [ ] 1. 语言检测纯函数（文字通道）：判定序 粤语特征字→yue、繁体字占多数→zh-Hant、英文占多数→en、其余→zh-CN；`app.py:693-697` 改为「检测结果覆盖 pin，检测不出才用 pin」；逐轮独立检测
- [ ] 2. `prompts.py`：别名表加 zh-Hant（zh-hant/zh-tw/繁體/繁体）；`build_language_block` 加 zh-Hant 块（繁体普通话口语 + M8 转写指令「检索到的繁体书内容按输出语言转写，引用章节名可保留原文」）；`KNOWLEDGE_INSTRUCTION`（app.py:129）核对是否需补同义指令
- [ ] 3. 评测集扩展（M12）：`replay_cases.yaml` 加 `expect_citations`/`expect_language`/回访断言字段（①②已分批加的在此收拢统一结构）；语言用例简→简、粤→粤、繁→繁、英→英各 ≥1；`metrics.py` 对应断言计算；**thresholds.yaml 不动**（P9 不做，新断言按「仅出数不进门禁」处理）
- [ ] 4. 三件套（M13）：`run_eval.py` 产 transcripts.md（逐字稿 markdown 全览）+ 归档断言三件齐全（逐字稿 HTML + 指标结论 + md）；归档 `~/reports/<日期>-eval-<轮次id>/`
- [ ] 5. AC-T9 语音通道回归：channel=voice 语言维持 pin 制测试（文字通道改动不波及）
- [ ] 6. 全量三层评测：`run_eval` 全集重跑 + `--compare-with` eval_p7 基线，出三件套并归档；成功标准表逐项留痕（intent 的 6 行目标表）
- [ ] 7. 登记验收对照表；合并说明汇总全部下线项

验证方式：`run_domain_tests.sh all` 全绿；语言用例 4 档断言全过；归档目录三件齐全（脚本断言）；AC-T9 回归测试绿。

### 每批次合并前的评测回归口径（四批通用）

1. `cd minna-core && ./scripts/run_domain_tests.sh all` 全绿（含 brain 行为测试，默认连 `minna_test` 库）。
2. 回放冒烟不回退：faithfulness ≥ 0.9125 口径、四类对话失败计数不升、红线命中 0。
3. 涉跨服务契约的批次（①）：文字 + 流式两通道契约测试都在，且故意恢复旧钳制时失败（贴失败输出）。
4. ③ 批次加跑探针层；④ 收尾跑一次全量三层评测出三件套。
5. 每批合并说明写明：本批下线项、判断器开关依赖、回滚方式（关 `MINNA_ROUTER_ENABLED` / 参数默认值回退）。

## Risks and mitigations

| 风险 | 影响 | 缓解 | 验证 |
|---|---|---|---|
| 钳制放开后摸底轮误开检索（①） | 每轮多一次检索延迟；摸底轮被书目内容带偏 | 准则文本明确「闲聊/摸底轮不置 wanted」；误开的结构性兜底 = 无命中裸答（安全侧）+ 文字检索预算 1.2s 封顶 | 评测断言「非知识轮 citations 保持空」；49 轮重放检索调用次数对比 |
| facts 反解析编造槽值（②） | 第二场带着错误画像直接给方法 | 只映射文档中真实存在的行、值原样截断、枚举行黑名单、失败槽保持未填；确定性函数无 LLM | 反解析单测覆盖乱文档/枚举行/空文档 |
| 回访误判：新问题被当老问题（②） | 家长说新事却收到旧方法 | 准则三分支（确认/含糊/新问题）；旧记忆只做背景不硬套 | b1 三场用例新问题分支断言 |
| 书库替换期间新旧切片并存（③） | 检索命中旧低质切片，对照验证失真 | 顺序锁定「导新→验证→删旧」；窗口限定一轮试点评测内；存留状态记入 summary；合并后同书零旧切片 | `ov_reimport_books.py --verify-only` + 书架目录核对 |
| 重转 markdown 标题识别失败（③） | 试点书切片仍平铺，Recall 不达标 | 按书版式调启发式；识别不可靠的书退回 `pdf_deferred` 交 OV 自解析并记录；先 1 本试跑再铺 6 本 | 黄金集对照：逐书命中数 |
| 语言检测误判（④） | 简体夹繁体字/粤字被误升档 | 占比阈值 + 特征字判定；边界轮回退请求 pin | 语言用例 + 混合输入用例（简中夹单字繁体应判 zh-CN） |
| DEGRADES 两维重构波及 summary leg（①） | 读回卡拿到错误文案 | summary 归 text 档；既有 `test_brain_summary_channel.py` 扩断言 | 该测试全绿 |
| 判断器开关未开就上线（①②④） | 新行为全部不生效，误判「改造无效」 | 部署/评测配置显式 `MINNA_ROUTER_ENABLED=1`；合并说明写明开关依赖 | 冒烟 stdout 确认判断器生效（judge 行为出现） |
| 语音通道被文字通道改动波及（AC-T9） | 语音通话回归 | channel 维改动全部带 voice 分支回归测试 | AC-T9 测试 |

## 自我拷问（skill 要求，写进计划）

**这个改动可能破坏什么？** 见上表。此外一个隐性面：M6 改回填值后，评测 `facts` 期望字段（replay_cases.yaml 的 `topic_subject: 不肯自己睡` 等中文期望值）与回填原话片段的字面匹配口径要在评测断言里对齐（原话片段可能带「孩子写作业拖拉」的「孩子」前缀而期望值没有）——④ 统一评测结构时以「字面包含」口径断言并写明。

**最险的一步是什么？** Phase ① 的钳制放开——它改变**每一轮**判断器的行为空间（其余改动都是局部链路），且生效依赖判断器开关这种易漏配置。对策：单独成批最先做；总开关秒回滚；两通道反证测试锁契约；冒烟对比 49 轮基线后再进真机试点。

**放弃了哪些备选方案、为什么？**
- 独立意图分类器另判知识直问 — 每轮多一次 LLM 调用，违反 Phase 3「对话轮最多 2 次模型调用」预算（app.py:942-946）；判断器已具备该能力。
- 检索无命中加「书里没找到」兜底话术 — spec 裁决 B 明确否（书能用上优先）。
- LLM 做 facts 反解析 — 延迟 + 编造槽值风险恰是要消灭的问题；确定性映射可单测。
- 规则机内加知识直问平行机制（不依赖判断器） — 规则机没有问题类型概念，两套真值必然漂移；判断器关闭的部署维持现状。
- 消融开关走环境变量读进生产代码 — 函数参数默认全开更干净，生产路径零感知；env 只留给探针进程做便捷注入。
- 语音通道语言自动检测 — MiniMax 音色约定（`minna_cn_clone03`）无繁/粤对应音色，spec 已裁定本期只做文字通道。
- 18 本书一次全量重做 — intent 明确先 6 本试点、验证后另起全量。

## Proof

- **验收准备分层**：
  - `scenario_defined`：AC-T1~AC-T9 全部（spec Acceptance criteria 已写明角色/数据/操作/预期）。
  - `execution_ready`：评测栈已实跑通（ACC-OV-23~26 ✅ 2026-12-10，含评测专用 OV 账户 `dr-minna-eval`、回收节拍、三态门禁）；缺口 3 项均为本任务产出——试点书 markdown 重转脚本与标题启发式（③）、消融/K 曲线实现（③）、语言与引用断言字段（④）。负责人：本任务执行 agent；再检查时机：各 Phase 开工时。
  - `function_accepted`：每 Phase 收尾在绑定 commit 上按「验证方式」实跑留证（产物目录 + stdout 关键行写进验收对照表证据列）。
- **成功标准对照（intent 表）**：检索接线（A 组 ≥15/22 citations 非空）、Recall@3 ≥0.85（试点后）、幻觉违规 0、第二场重复追问 ≤1、语言跟随断言、降级话术分通道——全部映射到上述各 Phase 验证命令，不新增验收字段。
- **规模估算**：不设行数上限（skill 治理）；定性估计 brain 侧改动 ~200 行量级、评测侧 ~300 行量级、数据操作（书库）不计行。偏差不触发重签。

## Scenario and visual implementation map

| 场景 ID | 实现工作 | 设计依据与确认范围 | 验证方式 |
|---|---|---|---|
| T-1 | ①：钳制放宽 + promoted 生效 | spec M1-M3 + 判断器准则文本 | 22 问重放 citations ≥15（AC-T1） |
| T-2 | ①：裸答路径确认（无新分支） | spec M2 裁决 B | 无命中用例：无新增话术、无 citations |
| T-3/T-4/T-5/T-6 | ②：facts 反解析 + 回访准则 + 三场用例 | spec M4/M5（含含糊当老问题裁决） | b1 三场断言（AC-T4） |
| T-7/T-8 | ④：四档检测 + zh-Hant 块 + 转写指令 | spec M7/M8（文字通道限定） | 语言用例 4 档（AC-T5） |
| T-9 | ②：回填改家长原话片段 | spec M6 | memory_commit 单测 + hallucination=0（AC-T3） |
| T-10 | ①：DEGRADES 两维 | spec M9 | text 无「语音」断言（AC-T6） |
| T-11 | ④：transcripts.md + 归档断言 | spec M13 | 三件齐全脚本断言（AC-T8） |
| T-12 | ③：K 曲线 + 消融 + 裁判 | spec M11 + 本 plan 决策规则 | 曲线 md + Recall@3 ≥0.85（AC-T2） |
| T-13 | ③：6 本试点重导入替换 | spec M10 + OV MarkdownParser 能力 | 黄金集对照 + `--verify-only` |
| T-14 | —（不动） | spec M7 范围边界 | pin 制回归（AC-T9） |
| T-15 | ①：契约下线 + 反证测试 | spec M1/M12 | 两通道契约测试 + 恢复钳制必失败（AC-T7） |

无原型、无视觉验收（spec Visual alignment：家长端 UI 不变）；流程确认范围 = T-3/T-4 回访状态流转（M5 文字规则已确认）。

## Explicitly out of scope

- P9 门禁阈值拍定（`thresholds.yaml` 保持留空）；P10 长对话压力用例（12+ 轮双场）；
- 家长端语言选择器、English 语音输出、语音通道语言自动检测（MiniMax 音色约定）；
- 全量 18 本书一次性重做（6 本试点验证后另起）；飞书 wiki 自动化汇报；
- 「完全不问直接给方法」的回访体验；
- `cv-engine/` 全部（数字人渲染、ASR/TTS、引擎、前端）；
- 生产部署动作（部署与真机验证随各批合并说明另行安排）。

## Alternatives rejected

见「自我拷问」第三问（6 项，均含拒绝理由）。

## 指标

- 先行：plan 批准 → 各批 merged 的时间（每批合并时记录）。
- 滞后：各批重做轮数；merged diff 与本 plan 的偏离（偏离时按 skill 规则同步修订本 plan 并记原因）。
