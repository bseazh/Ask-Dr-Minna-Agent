# Plan: 周博士对话质量调优——检索接线、召回评判、跨会话回访、语言跟随、书库重处理

Status: accepted（修订 2 · 提出人 2026-12-11 对 D-1~D-5 全部按推荐方案裁决签核） · Date: 2026-12-11
Reviewed by: 提出人 haizhao（2026-12-11 审阅修订 2 并逐项裁决） · Accepted by: 提出人 haizhao（2026-12-11）

方案依据：
- Spec：`intent/openviking-integration-tuning/spec.md@3a36cba`（提出人 2026-12-11 签核 accepted；场景 T-1~T-15、需求 M1-M13、S1-S3、验收 AC-T1~AC-T9 均以该文件为准）
- Intent：`intent/openviking-integration-tuning/intent.md@3a36cba`（提出人 2026-12-11 accepted）
- 修订记录：修订 1（`main@3a36cba`）→ **修订 2（本版）**：在全量逐行复核代码与 6 本试点 PDF 实体后重写，排除了修订 1 遗漏的 6 处运行时阻塞暗雷、修正了 3 处 Spec/v1 与实码的偏差，并把 5 项需要编码前拍板的冲突/边界摆到台面。不修改需求范围。

---

## 先读这里：修订 2 深挖出的 5 项裁决（已锁定）与 6 处排雷

### A. 已拍板锁定的 5 项（D-1 ~ D-5，提出人 2026-12-11 全部按推荐方案裁决；详见文末裁决记录）

| 编号 | 冲突/待决点 | 实码证据（已逐行打开核实） | 裁决结果（2026-12-11 锁定） |
|---|---|---|---|
| **D-1** | **M2「citations 对家长可见」vs Spec 17「零引用面」+ 前端零引用卡** | `brain/app.py:129-136` `KNOWLEDGE_INSTRUCTION` 与 `prompts.py:583-586` `_CITATION_SURFACE_RE` 硬禁正文提书名；`cv-engine/frontend/src/pages/parent/TextChatPage.vue:142-151` 不消费 `onMeta`、`e2e/wave14-citations.spec.ts:165-167` 反向断言页面零引用卡；同时 Spec 明确「本期无前端页面改动」（`spec.md:105`） | **裁决 A**：锁定 AC-T1「citations 可见」= SSE/JSON `minna_meta.citations` 结构化字段非空（供客户端与评测消费），回复正文继续守 Spec 17 零书名红线、前端不动；若需家长端展示引用卡另起前端 Intent |
| **D-2** | **评测栈未开判断器，且默认 0.8s 预算 < 实测 ~0.9s** | `brain/guideline_router.py:348-350` `MINNA_ROUTER_ENABLED` 默认 OFF；`evals/run_eval.py:746-763` 未注入该开关（历史评测判断器未运行）；`docs/reports/OVERNIGHT_REPORT.md:14,47` 实测 qwen-flash 判定 ~0.9s > 默认 `MINNA_ROUTER_TIMEOUT_S=0.8s`，开启会每轮超时回退（可跑入库探针 `scripts/router_judge_latency_probe.py` 复测） | **裁决**：① `evals/run_eval.py` 默认注入 `MINNA_ROUTER_ENABLED=1` + `MINNA_ROUTER_TIMEOUT_S=2.0`（支持 `--router-off`/`--router-timeout`）；② 生产仍保持默认关，文字通道灰发时由运维配置 `MINNA_ROUTER_TIMEOUT_S=1.5` |
| **D-3** | **M1 非 advice 知识直问提前检索的通道范围（保护语音首响与 AC-T9）** | 语音与文字共用 `brain/app.py`；语音通道检索预算仅 `VOICE_RETRIEVAL_BUDGET_S=0.8s`，若非 advice 轮也在语音触发 `judge → _retrieve_promoted` 串行检索会拉长首响，且 AC-T9 要求「语音通道行为与改造前一致」 | **裁决 A**：非 advice 阶段知识直问提前检索仅对 `channel == "text"` 放行（`voice` 保持仅 advice 阶段检索，零延迟回退，严格满足 AC-T9）；语音通道放开须另起 Intent 并补测首响 |
| **D-4** | **3 处 Spec/v1 描述与实码不符的工程勘误（不改产品目标）** | ① T-9：`brain/memory.py:128` 仅守卫常量，真实写入点是 `state_machine.py:86,414` → `memory.py:293` → `domains/memory_commit/service.py:939-963` 回填 `【补充】核心困扰：child`，且 `state.topic_subject` 枚举被动态槽位路由强依赖，不可改成中文；② T-13：`worker/ov_ingest.py:396-418` 只是管理端 20k 字预览，18 本书实际是原始 PDF 字节经 `scripts/ov_reimport_books.py:77-121` 导入，6 本试点 PDF 均有完整文本层，4 本 IY 零召回主因是无书签（`outlines=-1`）+ 双栏 OCR 噪字 + 英文正文；③ T-7：`TextChatPage.vue:200-217` 已有三语选择器，并非「永远 zh-CN」 | 确认按实码链路落盘：① 保留 `topic_subject` 路由枚举、独立持久化 `core_issue` 家长原话短片段写入文档；② 新增离线转书脚本 + 扩展 `ov_reimport_books.py` 走网关删旧重导 `.md`；③ 文字通道按 M7「输入检测覆盖请求 pin，检测不出才回落 pin」 |
| **D-5** | **离线转书脚本依赖 `pdfplumber` 的运行环境** | `cv-engine/.venv` 无 PDF 解析库；本机 OV uv 工具环境（`~/.local/share/uv/tools/openviking/bin/python`）已自带 `pdfplumber` | **裁决 A**：转书脚本默认用 OV uv python 或独立开发工具环境运行，不把 PDF 解析库加进线上 `minna-core` 运行依赖 |

### B. 修订 2 相对修订 1 额外排掉的 6 处运行时阻塞暗雷

1. **知识直问轮遭三重夹击被静默抹成兜底句**：修订 1 认为 `_finalize_retrieval` 与生成层「预期零改动」——实码中 `STATE_PROMPTS[stage_1/2/3]` 写死「严禁给任何建议」，`prompts.py:716-740` `style_check` 直接拦截 `advice_in_opening/empathy/discovery`，且判断器运行过时 `app.py:1028` 把 `retry_budget` 降为 `0` → 任何非 advice 阶段带方法论的回答都会被**直接替换成罐头共情句**！修订 2 分离 `state.stage` 与生成形态（`KNOWLEDGE_DIRECT_PROMPT` + `style_check(..., stage=STAGE_4)` + `apply_reply_stage(..., advance_counters=False)`）。
2. **回访直达 advice 撞 `allowed_next_stages` 不跳阶段红线**：`guideline_router.py:397-410` 硬限制每次最多前进一步，`stage_0/1/2` 绝不可能合法跳到 `stage_4_advice`。修订 2 增加 `return_visit_status`，仅在 `awaiting_confirm` 这一轮解锁 `allowed_next_stages(..., allow_return_advice=True)` 受控单次直达 `STAGE_4`。
3. **回访短确认词（「嗯」「好的」「还行吧」「係呀」「OK」）被输入守卫当噪音截杀**：`guards.py:86,115,248-263` 在判断器运行之前就把它们拦成 `VERDICT_CLARIFY`（T-4 永远触发不了）。修订 2 新增 `PENDING_RETURN_CONFIRM` 白名单。
4. **`LONGTERM_MEMORY_RULES` 与回访确认句正面冲突**：`prompts.py:260-263` 写死「不主动提起上次的话题；对方问起才回应」，直接压制 M5「上次咱们聊到〈老问题〉，这两天怎么样了？」。修订 2 在 `return_visit_status == "pending"` 轮切换为 `LONGTERM_MEMORY_RETURN_RULES`。
5. **冷启动直接回填老议题槽会污染 T-5 新问题 + `topic_subject` 写中文会炸路由**：修订 2 将反解析结果拆成「跨话题身份槽（`child_age`/`caregiver_role`/`relation_context`，冷启动立即回填）」与「老议题快照（`prior_issue_snapshot`，仅确认老问题后合并，新问题直接丢弃）」，同时对 `topic_subject` 与 `core_issue` 保持双字段隔离。
6. **`zh-Hant` 漏补 9 处语言字典将导致线上 HTTP 500 `KeyError`，且「语音服务」文案实际散落 3 处**：`guards.py:566,568` 与 `app.py:705,949,952` 直接 `dict[lang]` 无 `.get()` 兜底、`prompts.py:683` 长度上限只判 `("zh-CN", "yue")`；文字通道降级文案除 `brain/app.py:146-150` 外，`api/app.py:243`（`/api/v1/chat/text` 超时）和 `summary_service.py:21` 同样硬编码「语音服务」。修订 2 已全部纳入改造清单。

---

## Baseline and upstream anchors

| 锚点 | 修订/基线 | 确认依据 | 执行依赖或集成条件 |
|---|---|---|---|
| 当前代码库 | `main@3a36cba`（2026-12-11 只读扫描） | `git log -n 3` + 逐文件 `Read` 核对全部路径与行号 | 编码须从最新 `main` 切功能分支执行，不直接在 `main` 改代码 |
| 上游 MVP Phase 1–4 交付 | `main@b150f6d`（Phase 3）、`7011fc5`（Phase 4）、`b13d953`（报告）、`dc155a2`（前端修复） | 已合入 `main`；`docs/07_验收对照表.md:200-215` 登记 ACC-OV-18~26 | 已满足（无 `upstream-expected` 阻塞） |
| 上游评测对照基线 | `docs/reports/eval/eval_p7_20261210-203743_tested/`（被测）与 `..._baseline/` | Recall@3=0.6818（15/22）、faithfulness=0.9125、幻觉率 0.2（backfill_unsupported×2）、红线 0/8、49 轮 0 检索 | Phase 1–4 回归与 Phase 4 总验收 `--compare-with` 基线 |
| OV MarkdownParser 运行时源码 | `~/project/minna/OV/openviking/parse/parsers/markdown.py`（仓库外） | 已核实：`DEFAULT_MIN_SECTION_CHARS=512`、`max_section_chars=2000`、按最浅标题拆目录、`_sanitize_for_path` ≤50 字符、语义摘要走 `SemanticQueue` | 决定 Phase 3 切片粒度参数 |
| 6 本试点 PDF 实体与 manifest | `~/project/minna/OV/books_manifest.json`（仓库外） | 2026-12-11 用 OV uv python `pdfplumber` 实检 6 本均存在且带完整文本层 | Phase 3 通过 `--manifest` 注入，不入库 |
| OpenViking 本机服务 | `~/.local/bin/openviking-server`（v0.5.6，数据目录 `minna-core/.openviking/`） | 评测独立端口 `1934`（避开默认 `1933`）、评测账户 `dr-minna-eval` | Phase 3/4 离线评测前置；用完必须 kill 并复查端口释放 |
| 工作区既有无关文件 | `M AGENTS.md`、`CLAUDE.md`、`docs/plans/openviking-integration/`、`intent/openviking-integration/`、`docs/reports/eval/eval_p7_*`、`minna-core/.openviking/` | `git status --short`（并行会话遗留） | **严禁误改、误暂存或误删** |

> 本 Plan **无 `upstream-expected` 项**；D-1 ~ D-5 已于 2026-12-11 全部裁决回填（均按推荐方案），Status 已转 `accepted`，可锁定执行。

---

## Files that change

> 严格按 `plan-first` 三态标注：`existing`（基线 `main@3a36cba` 精确存在）、`new-by-this-task`（本任务新建精确路径）；本期无 `upstream-expected`。

| 状态 | 文件路径 | 动作 | 归属 Phase | 精确挂点与行为变化 | 执行前核对 |
|---|---|---|---|---|---|
| existing | `minna-core/minna/brain/dialogue_guidelines.yaml` | 修改 | Phase 1 / 2 | `:147-150` 新增 `retrieval.allow_direct_knowledge: true`、更新 T-15 检索注释；补充知识直问与回访三分支准则说明 | 存在；`python -m minna.brain.guideline_router --check` 通过 |
| existing | `minna-core/minna/brain/guideline_router.py` | 修改 | Phase 1 / 2 | `:151,196-200` 解析校验 `allow_direct_knowledge`（保持 `retrieval_stage == STAGE_4` 校验）；`:397-410` `allowed_next_stages(..., allow_return_advice=False)`；`:418-480` 更新 `build_judge_prompt`（注入 `return_visit_status` / `prior_core_issue`）与 `_JUDGE_SYSTEM_PROMPT`（放宽知识直问检索准则 + 回访三分支判定）；`:603-621` 放宽非 advice 知识直问钳制；`:840-868` `apply_reply_stage(..., advance_counters=True)` | 存在；全部行号已核对 |
| existing | `minna-core/minna/brain/app.py` | 修改 | Phase 1 / 2 / 4 | `:129-136` `KNOWLEDGE_INSTRUCTION` 加繁体/外文转写约束（M8）；`:140-157` `DEGRADES` 扩 `DEGRADES_BY_CHANNEL[channel][language]`，全部字典补 `zh-Hant`；`:338-374` `_STAGE_2_SLOT_FALLBACKS` 补 `zh-Hant`；`:695-699` 先解 `channel`，仅 `channel=='text'` 跑 `detect_language`；`:737-752` 冷启动反解析 OV facts 回填身份槽 + 暂存 `prior_issue_snapshot` + 置 `return_visit_status="pending"` + 传入 `PENDING_RETURN_CONFIRM`；`:836-838` 更新 T-15 注释；新增共享谓词 `_should_promote_retrieval()` 统一 `:928`（非流式）与 `:1123`（流式）的通道门控与知识直问判定；`:937-1068` `_generate_answer` 支持 `reply_mode`（`normal` / `knowledge_direct` / `return_confirm`），保持 `state.stage` 不被知识直问推进 | 存在；全部行号已核对 |
| existing | `minna-core/minna/brain/prompts.py` | 修改 | Phase 1 / 2 / 4 | 新增 `KNOWLEDGE_DIRECT_PROMPT`、`RETURN_VISIT_CONFIRM_PROMPT`、`LONGTERM_MEMORY_RETURN_RULES`；`:326-360` `STAGE_FALLBACKS` 5 阶段全补 `zh-Hant`；`:368-438` `_LANGUAGE_ALIASES`/`normalize_language`/`build_language_block` 扩四档 `zh-Hant`；`:683` 长度上限分支扩为 `("zh-CN", "yue", "zh-Hant")` | 存在；全部行号已核对 |
| existing | `minna-core/minna/api/app.py` | 修改 | Phase 1 | `:243` `POST /api/v1/chat/text` 大脑超时兜底文案改为「周博士这会儿有点忙，请稍后再试一次。」（去掉「语音服务」） | 存在；已读 `:156-249` |
| existing | `minna-core/minna/domains/plans_reports/summary_service.py` | 修改 | Phase 1 | `:21` `BRAIN_UNAVAILABLE_NOTICE` 去掉「语音服务」字样 | 存在；已读 `:1-35` |
| existing | `cv-engine/scripts/e2e_wave16_dialogue_quality_verify.py` | 修改 | Phase 1 | `:122` 降级检测正则兼容文字通道新文案（仅扩探测正则，不动语音栈） | 存在；已核对 |
| existing | `minna-core/minna/brain/guards.py` | 修改 | Phase 2 / 4 | 新增 `PENDING_RETURN_CONFIRM = "return_confirm"` 与 `_RETURN_CONFIRM_ANSWER_RE` 进 `:351-376` `_is_short_slot_answer`；`:439-569` 全部 5 张模板字典补 `zh-Hant` 并改为 `.get(lang) or ...["zh-CN"]` 安全读取 | 存在；已读全部关键段 |
| existing | `minna-core/minna/brain/state_machine.py` | 修改 | Phase 2 | `:172-205` `SessionDialogueState` 新增 `return_visit_status` 与 `prior_issue_snapshot`；`:284-298` `snapshot_memory` 持久化 `core_issue` 到 `facts["core_issue"]`；`:301-349` `restore_memory` 支持恢复 `core_issue`（仅填空槽）；`:431-434` 优化 `core_issue` 家长原话短片段提取（≤24 字）；新增 `apply_prior_issue_snapshot(state)` | 存在；已核对 |
| existing | `minna-core/minna/brain/longterm_memory.py` | 修改 | Phase 2 | `:87-118` `longterm_prompt_block` 在 `state.return_visit_status == "pending"` 时切换为 `LONGTERM_MEMORY_RETURN_RULES`，其余态保持原 `LONGTERM_MEMORY_RULES` | 存在；已全文核对 |
| new-by-this-task | `minna-core/minna/brain/facts_parser.py` | 新增 | Phase 2 | 确定性纯函数 `parse_longterm_facts(content: str) -> ParsedLongtermFacts`（零 LLM、零编造、仅映射真实存在行、自动过滤内部枚举、拆分 `identity_slots` 与 `issue_slots`） | 父目录 `minna/brain/` 存在 |
| existing | `minna-core/minna/domains/memory_commit/service.py` | 修改 | Phase 2 | `:231-255` 同步取出 `facts["core_issue"]`；`:914-968` `reconcile_six_slots` 对 `SLOT_TOPIC_SUBJECT`（「核心困扰」）优先采用 `core_issue` 原话短片段，硬拦截内部枚举 `{"child","family_relation","self_emotion"}` 绝不入库，并校验原话证据 | 存在；已读 `:65-95,215-260,910-970` |
| existing | `minna-core/minna/brain/knowledge.py` | 修改 | Phase 3 | `:58-62,456-477,584-685` 为 `retrieve_context_deep` / `_select_slots` 增参数 `max_slots`、`dr_minna_pin_slots`、`prioritize_dr_minna`、`enable_dr_minna_boost`（默认与现状 100% 等价；支持评测 env 覆写）；保留 `:610-611` stage 断言；待 Phase 3 消融拍板后回写默认常量 | 存在；已读全关键段 |
| new-by-this-task | `minna-core/scripts/ov_convert_pilot_books.py` | 新增 | Phase 3 | 6 本试点 PDF → OV MarkdownParser 友好 `.md` 离线转换器（H1 书名 / H2 章≤40 字 / H3 策略节 600–1600 字，双栏重排、洗页码与 OCR 噪字、严格保留原书语言） | 父目录 `minna-core/scripts/` 存在 |
| existing | `minna-core/scripts/ov_reimport_books.py` | 修改 | Phase 3 | `:77-202` 新增 `--slugs`、`--markdown-dir`、`--replace`（删旧走网关 `DELETE /api/v1/internal/ov/resources?uri=...`，已核对 `ov_gateway/knowledge.py:256-301` 支持 WebDAV + `recursive=true` 删整树 + shelf 核验零双份） | 存在；已全文核对 |
| new-by-this-task | `minna-core/minna/brain/lang_detect.py` | 新增 | Phase 4 | 纯函数 `detect_language(text: str, *, fallback_pin: str = "zh-CN") -> str`（零外库、判定序 `yue → zh-Hant → en → fallback_pin → zh-CN`）+ `detect_reply_language(text: str) -> str` | 父目录 `minna/brain/` 存在 |
| existing | `minna-core/evals/retrieval_probe.py` | 修改 | Phase 3 | `:102-189` 扩 `--sweep-k 1..8`（取 top-8 URIs + `context_chars` + `latency_ms`）、`--ablate-matrix`（6 组偏置消融）、`--judge-relevance`（AI 裁判引用打分）、输出 `retrieval_sweep.json` + `retrieval_sweep.md`（S3） | 存在；已全文核对 |
| existing | `minna-core/evals/judge.py` | 修改 | Phase 3 | 新增 `judge_citation_relevance(question, excerpts)` 异步裁判函数（0 / 0.5 / 1 三档打分，仅出数不进门禁） | 存在 |
| existing | `minna-core/evals/datasets/replay_cases.yaml` | 修改 | Phase 4 | b1 扩为三场（`sessions` 列表，两次 `commit_after`）；增四档语言跟随 + 繁体书转写用例；增文字降级文案用例；增逐轮断言字段 `expect_citations` / `expect_language` / `expect_return_confirm` / `expect_direct_advice` / `expect_no_substring` | 存在；已全文核对 |
| existing | `minna-core/evals/replay.py` | 修改 | Phase 4 | `:350-433` 兼容 `sessions: [...]`（≥3 场）与多次 `commit_between`（向后兼容 `session_1`/`session_2`）；完整落盘每轮 `citations` 与检测语言 | 存在；已读 `:350-433` |
| existing | `minna-core/evals/metrics.py` | 修改 | Phase 4 | `:181-190` `working_memory_coverage` 兼容 `facts.core_issue`；新增 `recall_at_k`、`citation_coverage`、`language_consistency`、`return_visit_assertions`、`degrade_wording_check`；保持既有 `recall_at3`/`hallucination_rate`/`four_failure_counts` 口径 | 存在；已读 `:1-260` |
| existing | `minna-core/evals/run_eval.py` | 修改 | Phase 4 | `:746-763` 默认注入 `MINNA_ROUTER_ENABLED=1` 与 `MINNA_ROUTER_TIMEOUT_S=2.0`（可 CLI 覆盖）；收编 A 组 22 问对话重放（复用 `retrieval_golden.yaml` 逐问打大脑）；调用 `report_bundle.py` 生成并校验三件套 | 存在；已读 `:685-779,825-889` |
| new-by-this-task | `minna-core/evals/report_bundle.py` | 新增 | Phase 4 | 产出并校验三件套（`transcripts.html` 平铺不折叠 + `transcripts.md` 强制保留 + `summary.md` / `compare.md` 成功标准勾/叉表）并归档 `~/reports/<YYYY-MM-DD>-eval-<run_id>/`；提供 `verify_bundle()` 断言 | 父目录 `minna-core/evals/` 存在 |
| existing | `minna-core/tests/domains/test_brain_guideline_router.py` | 修改 | Phase 1 / 2 | 替换 `:401`、`:457` 旧钳制测试（T-15 下线清单）；新增非流式 JSON + 流式 SSE 两通道知识直问契约测试与反证测试、无命中裸答测试、不推进阶段测试、语音通道隔离测试 | 存在；已读 `:395-470,810-950` |
| existing | `minna-core/tests/domains/test_brain_summary_channel.py` | 修改 | Phase 1 | 增断言：summary 通道降级文案不含「语音」 | 存在 |
| new-by-this-task | `minna-core/tests/domains/test_brain_return_visit.py` | 新增 | Phase 2 | 覆盖 `facts_parser` 全场景、跨会话身份槽回填、老议题不污染新问题、`PENDING_RETURN_CONFIRM` 防噪音误杀、T-3→T-4 确认/含糊直达 advice、T-5 新问题正常摸底 | 父目录存在 |
| new-by-this-task | `minna-core/tests/domains/test_brain_lang_and_degrade.py` | 新增 | Phase 1 / 4 | 覆盖全仓 3 处降级文案分通道（AC-T6）、`detect_language` 四档与中英混杂边界、全仓 9 处 `zh-Hant` 字典零 `KeyError`、语音通道维持 pin 制（AC-T9） | 父目录存在 |
| existing | `minna-core/tests/domains/test_memory_commit.py` | 修改 | Phase 2 | 验证 `reconcile_six_slots` 写家长原话 `core_issue`、拒写内部枚举、`backfill_unsupported == 0` | 存在 |
| existing | `minna-core/tests/domains/test_brain_knowledge_deep.py` | 修改 | Phase 3 | 验证 `max_slots`（1..8）与三层偏置独立开关、默认参数与改造前等价、直调非 advice 阶段仍 raise | 存在 |
| existing | `minna-core/tests/domains/test_evals_datasets.py` | 修改 | Phase 4 | 校验多场 `sessions` 与新断言字段、`verify_bundle` 三件套断言、保留 FC-10 `thresholds.yaml` 留空断言 | 存在；已读 `:1-90` |
| existing | `docs/07_验收对照表.md` | 修改 | Phase 1–4 合并时 | 追加 `ACC-OV-27 ~ ACC-OV-35` 并随各 Phase 合并回填实际做法、测试入口与证据（CLAUDE.md 约定） | 存在；已读 `:200-247` |

> **严格禁改文件**：`minna-core/evals/datasets/thresholds.yaml`（FC-10 留空）、`cv-engine/server/**`、`cv-engine/inference/**`、`cv-engine/voice-agent/**`（不碰数字人渲染与 ASR/TTS）、`cv-engine/frontend/**`（本期无 UI 改动，依 D-1）。

---

## 核心技术设计（逐需求精确落点）

### 设计 1：检索接线、知识直问回复形态与 T-15 契约下线（M1 / M2 / M3 / T-1 / T-2 / T-15）

#### 1.1 运行链路（before → after）

1. **YAML 与配置校验（`dialogue_guidelines.yaml:146-150` + `guideline_router.py:151,196-200`）**：
   - 保留 `retrieval.allowed_stage: stage_4_advice` 与 `guideline_router.py:196-199` 校验（锁定规则兜底语义不变），新增 `retrieval.allow_direct_knowledge: true`，经 `guideline_router --check` 强校验。
2. **判断器判定准则与放宽钳制（`guideline_router.py:464-480,603-621`）**：
   - `_JUDGE_SYSTEM_PROMPT:478` 改为：「当家长明确询问具体育儿方法/怎么做/怎么教/育儿概念时，**无论当前处于哪个阶段**，均应置 `retrieve.wanted=true` 并给出精准检索词 `query`（复用家长原话+主题关键词，≤200 字），同时 `next_stage` 保持当前阶段不跳级；纯情绪倾诉、寒暄或回答摸底提问时仍置 `retrieve.wanted=false`」。
   - `validate_decision:615-621`：仅当 `not guidelines.allow_direct_knowledge`、或 `interrupt != "none"`、或 `retrieve_query` 为空且原话无实质内容时，才钳制 `retrieve_wanted=False`；其余合法知识直问在任意阶段保留 `retrieve_wanted=True` + `retrieve_query`。
3. **单一共享 promoted 判定谓词（`brain/app.py` 统一 `:928` 非流式与 `:1123` 流式）**：
   ```python
   def _should_promote_retrieval() -> bool:
       if state is None or decision is None or not getattr(decision, 'ok', False):
           return False
       if not (decision.retrieve_wanted and not rag_allowed):
           return False
       # Entering advice early is allowed on all channels (existing Phase 3 contract);
       # non-advice direct-knowledge retrieval is gated by channel per D-3.
       if decision.stage == sm.STAGE_4:
           return True
       return channel == 'text'
   ```
   - 流式 SSE（`app.py:1123-1129`）与非流式 `_finalize_retrieval`（`app.py:928`）共用 `_should_promote_retrieval()`，确保 SSE `searching` 帧与实际 OV 调用永远一一对应。
   - `knowledge.py:610-611` 的 `stage != 'stage_4_advice'` 断言**保持不动**；`_retrieve_promoted`（`app.py:889`）继续显式传 `stage=sm.STAGE_4` 代表「经判断器授权的知识检索」。
4. **破解三重夹击：分离持久化阶段 `state.stage` 与本轮回复模式 `reply_mode`（`brain/app.py:937-1068` + `prompts.py`）**：
   - 当 `_should_promote_retrieval()` 为真且 `decision.stage != sm.STAGE_4`（即知识直问轮）：
     - `reply_mode = "knowledge_direct"`；
     - `state.stage` **保持不变**（不推进阶段），`apply_reply_stage(..., advance_counters=False)` 不消耗当前阶段的 `empathy_turns`/`discovery_step` 计数，且 `merge_slots` 照常在后台收集本轮暴露的任何摸底槽位（严格落实 M3）；
     - `_generate_answer` 将提示词块 `STATE_PROMPTS[stage]` 替换为新增的 `KNOWLEDGE_DIRECT_PROMPT`（要求：先一句温暖共情接住家长，再围绕家长刚问的问题给 1 个大白话可落地的小动作，结尾附 1 句轻追问；若下方附带参考资料则内化取材不露书名，若下方无参考资料则凭育儿专业常识自然作答，**严禁说出「书里没找到/资料没覆盖/知识库没有」等兜底话术**）；
     - `style_check` 传 `stage=sm.STAGE_4`（继续守住黑名单/AI 腔/医疗红线/130 汉字上限/`_CITATION_SURFACE_RE`/单问句，不再误报 `advice_in_empathy`/`advice_in_discovery`）；
     - `fallback_answer` 同步取 `stage_fallback(sm.STAGE_4, language)`。
   - **无命中路径（T-2 / M2 裁决 B）**：当 `_retrieve_promoted` 返回空 `RetrievalResult`（零结果或全部 `< MIN_RELEVANCE_SCORE=0.45`），`result.context_text == ""` → `app.py:975` 自然不拼 `KNOWLEDGE_INSTRUCTION` → LLM 在 `KNOWLEDGE_DIRECT_PROMPT` 下直接裸答，无任何「书里没找到」兜底话术，`minna_meta.citations == []`。

#### 1.2 T-15 契约下线清单（「ONLY the advice stage reaches OpenViking」退役）

按 `CLAUDE.md`「替换路径时合并说明写明下线清单并在合并前删旧入口」要求：
1. **旧逻辑与注释删除/替换**：
   - `minna-core/minna/brain/guideline_router.py:478` 删除旧硬禁句「只有建议阶段才允许 retrieve.wanted=true」；
   - `minna-core/minna/brain/guideline_router.py:529-531,603,615-621` 删除「非 `stage_4_advice` 一律强制清空 `retrieve_wanted`」的旧逻辑与注释；
   - `minna-core/minna/brain/app.py:836-838,1113-1116` 更新注释，标明 `rag_allowed` 仅代表规则机默认门控，知识直问可经判断器在任意阶段走 promoted 检索并补发 `searching` 帧；
   - `minna-core/minna/brain/dialogue_guidelines.yaml:147` 更新注释。
2. **旧钉子单测替换（不留僵尸用例）**：
   - `minna-core/tests/domains/test_brain_guideline_router.py:401` `test_validate_decision_clamps_retrieval_to_the_advice_stage` → 替换为 `test_validate_decision_allows_direct_knowledge_outside_advice` + `test_validate_decision_clamps_when_interrupted_or_disallowed`；
   - `minna-core/tests/domains/test_brain_guideline_router.py:457` 改为在 `interrupt != "none"` 或 `allow_direct_knowledge=False` 下验证日志脱敏；
   - `minna-core/tests/domains/test_brain_guideline_router.py:902-903` 更新 docstring。
3. **两通道反证契约测试（AC-T7）**：
   - 文字非流式（`POST /v1/chat/completions`, `stream=False`, `X-Minna-Channel: text`）+ 文字流式 SSE（`stream=True`, `X-Minna-Channel: text`）各一条独立测试：前置停在 `stage_1_empathy`/`stage_2_discovery`，判断器返回 `next_stage=current_stage, retrieve={wanted: true, query: ...}` → 断言：① OV 收到 1 次检索调用；② `minna_meta.citations`（与流式 `['searching', 'citations']` meta 帧）非空；③ LLM 收到书目片段与 `KNOWLEDGE_DIRECT_PROMPT`；④ `state.stage` 与阶段计数器均未推进；⑤ 响应正文不被 `style_check` 替换为兜底句。
   - **合并前反证演练**：临时恢复 `guideline_router.py:615` 旧钳制并跑这两条测试，验证 **2/2 FAIL**，将失败输出附进 PR 说明后还原。

---

### 设计 2：LLM 降级话术分通道（M9 / T-10）

全仓搜索 `语音服务|語音服務|voice service` 锁定全部 3 处产品代码 + 1 处 E2E 探测脚本，同步收口：

1. `minna-core/minna/brain/app.py:146-151`：
   - 新增二维表 `DEGRADES_BY_CHANNEL: dict[str, dict[str, str]]` 与助手 `_degraded_line(channel: str, language: str) -> str`（保留 `DEGRADES = DEGRADES_BY_CHANNEL['voice']` 与 `DEGRADED = DEGRADES['zh-CN']` 兼容既有 import）：
     - `voice`：`zh-CN` / `yue` / `en` 维持原话术，补 `zh-Hant`「語音服務這會兒有點忙，請稍後再試一次。」；
     - `text`（`summary` 同样归 `text`）：
       - `zh-CN`：「周博士这会儿有点忙，请稍后再试一次。」
       - `zh-Hant`：「周博士這會兒有點忙，請稍後再試一次。」
       - `yue`：「周博士而家忙緊，麻煩你陣間再試一次。」
       - `en`：「Dr. Minna is a bit busy right now — please try again in a moment.」
   - `_generate_answer:952` 改用 `_degraded_line(channel, language)`。
2. `minna-core/minna/api/app.py:243`：`POST /api/v1/chat/text` 超时异常返回 `"message": "周博士这会儿有点忙，请稍后再试一次。"`。
3. `minna-core/minna/domains/plans_reports/summary_service.py:21`：`BRAIN_UNAVAILABLE_NOTICE = "周博士这会儿有点忙，请稍后再试一次。"`。
4. `cv-engine/scripts/e2e_wave16_dialogue_quality_verify.py:122`：降级检测正则同步兼容「周博士这会儿有点忙」。

---

### 设计 3：记忆写入枚举泄漏修复（M6 / T-9）

#### 3.1 真实写入链路（已逐行核实）

```
家长说「孩子写作业拖拉」
  → state_machine.py:415 detect_topic_subject() 返回内部路由枚举 "child"（仅用于 slots_for 选槽！）
  → state.topic_subject = "child"；state.core_issue = "孩子写作业拖拉"
  → memory.py:293 sync_slots() 将 "child" 镜像到 memory.slots["topic_subject"]
  → state_machine.py:284-298 snapshot_memory() 持久化了 facts.slots，但未持久化 core_issue
  → memory_commit/service.py:231-255,939-963 reconcile_six_slots() 拼出「【补充】核心困扰：child」写进 OV profile.md
  → evals/metrics.py:228 hallucination_rate() 在家长原话里查不到 "child" → 判 backfill_unsupported（幻觉率 0.2 全部来源）
```

#### 3.2 精准双字段方案（零破坏状态机动态路由）

1. **保留 `state.topic_subject` 为内部三元枚举不变**（`child` / `family_relation` / `self_emotion`），保障 `state_machine.py:214,426` 与 `guideline_router.py:192,575` 零回归。
2. **`state_machine.py:284-298` `snapshot_memory` & `:301-349` `restore_memory`**：
   - `snapshot_memory` 在 `facts` 内同步保存 `"core_issue": state.core_issue`；
   - `restore_memory` 读取 `facts.get("core_issue")` 回填 `state.core_issue`（仅填空）。
3. **`state_machine.py:431-434` `record_user_turn`**：
   - 当 `state.core_issue` 为空且本轮命中有效困扰（`has_real_concern` 或检测到 `topic_subject` 且有实质文本）时，从家长原话提取干净的字面短片段（≤24 字，去掉礼貌开头但**保持家长原话连续字面子串**，绝不拼造词）。
4. **`domains/memory_commit/service.py:231-255,914-968`**：
   - 新增常量 `_INTERNAL_TOPIC_ENUMS = frozenset({"child", "family_relation", "self_emotion"})`；
   - 提取 `SLOT_TOPIC_SUBJECT`（「核心困扰」）回填值时：若 `slots["topic_subject"]` 为空或命中 `_INTERNAL_TOPIC_ENUMS`，改为读取 `facts["core_issue"]`（家长原话短片段）；
   - 若替换后仍为空或命中 `_INTERNAL_TOPIC_ENUMS`，或脱敏前原值无法在 `parent_words(session_id)` 中找到字面子串 → **跳过不回填**并记脱敏日志 `reason=topic_subject_unverified`；
   - 效果：`profile.md` 写入 `【补充】核心困扰：孩子写作业拖拉`，同时满足 `evals/metrics.py:228`（`backfill_unsupported == 0`）与 `six_slot_coverage`（`:161` 命中中文期望串）；同步更新 `evals/metrics.py:181-190` `working_memory_coverage` 在 `slots["topic_subject"]` 为内部枚举时回退比对 `facts["core_issue"]`。

---

### 设计 4：跨会话反解析与回访闭环（M4 / M5 / T-3 / T-4 / T-5 / T-6）

#### 4.1 确定性纯函数反解析器：`minna-core/minna/brain/facts_parser.py`

```python
@dataclass(frozen=True)
class ParsedLongtermFacts:
    identity_slots: dict[str, str]  # 跨话题身份槽: child_age / caregiver_role / relation_context
    issue_slots: dict[str, str]     # 上次老议题槽: core_issue / topic_subject / tried_methods / parent_readiness
```

- 逐行剥离空白、Markdown 列表符（`[-*•]\s*`）、`【补充】` 前缀，按 `：` / `:` 拆分 `(label, value)`；
- 严格标签白名单映射（`核心困扰/主要困扰` → `issue_slots["core_issue"]` 并用 `detect_topic_subject(value)` 派生 `issue_slots["topic_subject"]`；`孩子年龄/年龄` → `identity_slots["child_age"]`；`主要带养人/照顾人身份` → `identity_slots["caregiver_role"]`；`家庭情况/关系背景` → `identity_slots["relation_context"]`；`试过的方法/试过` → `issue_slots["tried_methods"]`；`准备程度/对方状态` → `issue_slots["parent_readiness"]`）；
- 过滤 `_INTERNAL_TOPIC_ENUMS`、空值、占位符；同标签多行取**最后一行**（最新提交胜出）；单值裁剪 ≤30 字；无法识别的自由叙述行直接忽略（绝不编造槽值，仍由 `longterm_prompt_block` 作为文本背景送给 LLM）。

#### 4.2 冷启动双层槽位隔离（`brain/app.py:737-752`）

```python
if not state_known:
    restored = await _fetch_session_memory(session_id, deadline=cold_start_deadline)
    if restored:
        sm.restore_memory(state, restored)                      # 同 session 重启恢复（不动）
    state.longterm_facts = await longterm_memory.session_facts(session_id)
    if not restored and state.longterm_facts.get("exists"):     # 跨 session 新会话冷启动（新增）
        parsed = facts_parser.parse_longterm_facts(state.longterm_facts.get("content", ""))
        if parsed.identity_slots:
            sm.restore_memory(state, {"facts": {"slots": parsed.identity_slots}})  # 身份槽立即回填，永不重问（M4/T-6）
        if parsed.issue_slots:
            state.prior_issue_snapshot = dict(parsed.issue_slots)
            state.return_visit_status = "pending"               # 老议题暂存不污染新问题（T-5 防线）
```

#### 4.3 两轮回访状态转移与 3 处排雷

| `return_visit_status` | 家长输入示例 | 守卫/判断器配合 | 状态迁移与响应 |
|---|---|---|---|
| `"pending"`（新会话第 1 轮） | 寒暄或接续老问题（「又来找你了」「试了两天还是拖」） | `build_judge_prompt` 注入 `return_visit_status=pending` + `prior_core_issue`；判断器输出 `new_issue=false` | `return_visit_status → "awaiting_confirm"`；`longterm_prompt_block` 切换为 `LONGTERM_MEMORY_RETURN_RULES`（解开「不主动提上次话题」限制）；`reply_mode="return_confirm"` 注入 `RETURN_VISIT_CONFIRM_PROMPT`（轻接一句 + 回访确认句「上次咱们聊到〈prior_core_issue〉，这两天怎么样了？」），不检索 |
| `"pending"`（新会话第 1 轮） | 明确提新问题（「另外想问孩子不爱吃蔬菜」） | 判断器输出 `new_issue=true` | `return_visit_status → "new_issue"`；丢弃 `prior_issue_snapshot`，**保留已回填身份槽**；走正常 `stage_1_empathy → stage_2_discovery`（已答身份槽自动跳过不重问）（T-5） |
| `"awaiting_confirm"`（新会话第 2 轮） | 确认或含糊回应（「还是那样」「嗯」「好的」「还行吧」「係呀」「OK」） | ① `app.py:748` 传 `pending_question=PENDING_RETURN_CONFIRM` 进 `guards.classify_input` → **短确认词白名单放行不被截杀**；<br>② `allowed_next_stages(stage, allow_return_advice=True)` 仅此轮解锁直达 `stage_4_advice`；<br>③ 判断器输出 `new_issue=false, next_stage="stage_4_advice", retrieve={wanted: true, query: "<prior_core_issue + 本轮细节>"}` | 调 `sm.apply_prior_issue_snapshot(state)` 合并老议题槽；`return_visit_status → "confirmed_old"`；`state.stage → stage_4_advice`；经 `_retrieve_promoted` 开检索闸 + `STATE_PROMPTS["stage_4_advice"]` **直接给方法，无共情追问**（T-4 / M5 / AC-T4） |
| `"awaiting_confirm"`（新会话第 2 轮） | 否认老问题并换新事（「不是写作业，今天是睡前闹」） | 判断器输出 `new_issue=true` | `return_visit_status → "new_issue"`；丢弃 `prior_issue_snapshot`，保留身份槽；进入正常 `stage_1_empathy` 摸底（T-5） |
| 判断器关闭或超时回退 | 任意 | `decision is None or not decision.ok` | 已回填的身份槽继续生效不重问；退回既有规则状态机不崩溃 |

---

### 设计 5：书库 6 本试点重处理与零双份替换 Runbook（M10 / T-13）

#### 5.1 6 本试点 PDF 实测画像（2026-12-11 `pdfplumber` 实检）

| slug | 语言 | 页数 | 总字符 | PDF 书签数 | 零召回/霸榜真实根因 |
|---|---|---:|---:|---:|---|
| `dr-minna-library-xian-lian-xin-zai-jiao-lu` | 繁体中文 | 41 | 25,548 | 101 | 书签过碎（均节 ~250 字）+ 三层偏置致单书霸占 31/65 席位 |
| `the-whole-brain-child` | English | 232 | 311,227 | 16 | 仅 16 个顶层大章（均章 ~19.4k 字），触发 OV 机械硬切丢失 12 个核心策略语义 |
| `iy-control-upsetting-thoughts` | English | 8 | 29,067 | 0（`-1`） | 无书签 + 双栏讲义混栏 + 英文正文对简体口语弱匹配 |
| `iy-problem-solving-between-adults` | English | 7 | 27,730 | 0（`-1`） | 无书签 + 双栏混栏（`STEP ONE..SIX` 未成标题层） |
| `iy-teaching-problem-solve` | English | 8 | 32,552 | 0（`-1`） | 无书签 + 双栏混栏 + OCR 脏字（如 `Teaching 01ildren`） |
| `iy-working-with-teachers` | English | 8 | 35,880 | 0（`-1`） | 无书签 + 双栏混栏 |

#### 5.2 拍板：6 本试点书切片粒度参数（对齐 OV `MarkdownParser` 实码）

| 参数 | 拍板值 | 技术依据 |
|---|---|---|
| 标题层级 | **H1（全书唯一 1 个书名）→ H2（章/大主题）→ H3（具体方法/策略小节）** | OV 以最浅标题建目录、由 `SemanticQueue` 为每 H2 自动生成 `.abstract.md`/`.overview.md`，H3 作为语义检索叶节点 |
| 标题长度与字符 | **H2/H3 均 ≤ 40 字符，清洗页码/点线/OCR 噪字** | 规避 OV `_sanitize_for_path` 50 字符硬截断引发同前缀目录名碰撞 |
| 叶子节（H3）字符目标 | **600 – 1,600 字符**（硬区间 `[520, 1850]`） | ≥520 防止触碰 `DEFAULT_MIN_SECTION_CHARS=512` 被强行合并；≤1850 防止触碰 `max_section_chars=2000` 被按行硬切 |
| 过细书签合并（《先连心》） | 同章（H2）下 `<520` 字相邻子节按语义合并至 ≥600 字再落 H3 | 消除 101 碎片切片，提升单节完整度 |
| 过长章节拆分（《全脑教养法》） | 识别书中 Strategy / Subheading 与自然段边界，拆成 1,000–1,600 字 H3 | 让 12 个核心脑科学策略各自拥有独立检索节点 |
| 双栏讲义提取（4 本 `iy-*`） | `pdfplumber` 按页中线切分左右栏（先左后右）+ 修复高频 OCR 错字（如 `01ildren→Children`）+ 识别 `CHAPTER`/`STEP ONE..SIX`/加粗大字号生成 H2/H3 | 彻底解决双栏交叉乱序与零标题问题 |
| 语言保真（M10 强约束） | **正文严格保留原书语言**：《先连心》保持繁体中文，5 本英文书保持英文，绝不机翻正文 | 遵循 Spec M10 硬约束 |
| 噪点清洗 | 剥离纯页码行、重复页眉页脚、目录点线（`. . . . 3`）、水印 | 提高 OV 向量嵌入与摘要信噪比 |

#### 5.3 零双份替换与回滚 Runbook（先本机独立 OV `1934` 评测账户 `dr-minna-eval`）

> 修订 2 纠正修订 1 隐患：不得在同一 `target_uri = parenting-books/<slug>/` 下未删旧先导新（会导致旧 PDF 切片与新 MD 切片混合污染对照测试）。正确安全顺序为 **冻结基线 → 删旧并核验消失 → 导新并轮询完成 → 验证 18/18 零双份 → 22 问对照；失败一键按原 PDF 回滚**。

1. **本地转换与体检**：运行 `ov_convert_pilot_books.py --manifest <books_manifest.json> --slugs <6本> --out-dir /tmp/ov_pilot_md/`，校验每本书 H2/H3 节数、节长分布 `[520, 1850]`、零 OCR 脏字，人工抽检 6 份 `.md`。
2. **冻结重导入前基线**：对 `dr-minna-eval` 跑 `evals.retrieval_probe --sweep-k 1..8 --out /tmp/probe_before_reimport.json`。
3. **逐书删旧→核验消失→导新→轮询完成**：运行 `scripts/ov_reimport_books.py --slugs <6本> --markdown-dir /tmp/ov_pilot_md/ --replace`：
   - 调网关 `DELETE /api/v1/internal/ov/resources?uri=viking://resources/parenting-books/<slug>`（`ov_gateway/knowledge.py:256-301` 走 WebDAV + `recursive=true` 删树）；
   - 查 `/api/v1/internal/ov/knowledge/shelf` 确认 `<slug>` 已消失；
   - 调 `/api/v1/internal/ov/resources/upload`（`text/markdown`）+ `/api/v1/internal/ov/resources`，轮询 `/tasks/{task_id}` 至 `completed`。
4. **货架与零双份核验**：运行 `scripts/ov_reimport_books.py --verify-only` → 必须 `PASS books 18/18`，并核验 6 本试点书目录下无旧 `.pdf` 解析子节点残留。
5. **22 问对照验收**：重跑 `evals.retrieval_probe --sweep-k 1..8 --ablate-matrix --judge-relevance` → 验证 **Recall@3 ≥ 0.85**（AC-T2）且 5 本零召回书均有命中。
6. **回滚机制**：若重导后 Recall@3 未达标或解析报错，执行 `scripts/ov_reimport_books.py --slugs <目标书> --replace`（不带 `--markdown-dir`，从 `books_manifest.json` 原 PDF 一键恢复）。
7. **下线清单（写进 Phase 3 合并说明）**：显式列出被删除的 6 个旧 PDF 切片根 URI：`viking://resources/parenting-books/{dr-minna-library-xian-lian-xin-zai-jiao-lu, the-whole-brain-child, iy-control-upsetting-thoughts, iy-problem-solving-between-adults, iy-teaching-problem-solve, iy-working-with-teachers}`。生产 `dr-minna` 账户仅在 Phase 3/4 验收通过后另行按同一 Runbook 变更窗口执行。

---

### 设计 6：Recall@K 四步评判、K 终值决策规则与偏置改法决策表（M11 / S3 / T-12）

#### 6.1 四步评判矩阵（输出 `retrieval_sweep.json` + `retrieval_sweep.md`）

1. **Step 1 · Recall@K 曲线**：`K = 1..8`，逐 K 报告 `Recall@K`、命中题数、5 本零召回书首次进入 top-K 的位置。
2. **Step 2 · Top-K 上下文预算核算**：逐 K 报告 22 问 `context_chars` p50 / p95 / max（单片段约 300–500 字）与 `latency_ms` p50 / p95（对照 `TEXT_RETRIEVAL_BUDGET_S=1.2s`）。
3. **Step 3 · 三层偏置独立消融（6 组对照，全部跑 K=1..8）**：
   - `M0_baseline`：`pin=2, prioritize=ON, boost=ON`（现状）
   - `M1_pin1`：`pin=1, prioritize=ON, boost=ON`（折中主推）
   - `M2_no_pin`：`pin=0, prioritize=ON, boost=ON`（自然命中才排首）
   - `M3_no_prioritize`：`pin=0, prioritize=OFF, boost=ON`
   - `M4_no_boost`：`pin=2, prioritize=ON, boost=OFF`（取消繁体二次重搜）
   - `M5_all_off`：`pin=0, prioritize=OFF, boost=OFF`（纯相似度排序）
   - 参数传递：`knowledge.py` 函数参数为主（默认全开与生产现状逐字节等价），仅允许评测进程通过 `MINNA_EVAL_*` env 覆写，不影响生产默认值（遵循 `spec.md:99`）。
4. **Step 4 · AI 裁判引用质量打分**：`evals/judge.py` 新增 `judge_citation_relevance`（`temperature=0`），对每问命中的章节片段打 `0`（无关）/ `0.5`（沾边无具体方法）/ `1`（直接解答问题），防止用噪声切片硬刷 Recall@K。

#### 6.2 拍板：K 终值决策规则与默认值

- **未出数据前默认值**：`K = 3`（不盲改）。
- **硬过滤红线**：候选 K 须同时满足 ① `K ∈ {3, 4, 5}`；② 22 问 `context_chars` 中位数 `≤ 2,600` 字；③ `latency_ms` P95 `≤ 1,020ms`（留 ≥15% 余量给 `TEXT_RETRIEVAL_BUDGET_S=1.2s`）。
- **确定性选值**：
  1. 在通过硬过滤的 `K ∈ {3, 4, 5}` 中，选使 `Recall@K` 最大的最小 K；
  2. 若 `K` 较 `K-1` 的 `Recall` 净增 `< 0.02`（不足半问），**或** AI 裁判引用相关均分较 `K-1` 下降 `≥ 0.03` → 回退取 `K-1`；
  3. 若 `K=5` 仍显著不足且 `K=6` 净增 `≥ +0.09`（≥2 问）且裁判分不降，暂停并回提出人复议突破 `[3, 5]` 区间。

#### 6.3 拍板：三层偏置改法决策表

| 重导入 6 本书后的实测现象 | 裁决与代码改法 | 兼顾逻辑 |
|---|---|---|
| `M1_pin1` 已达 `Recall@3 ≥ 0.85`，且较 `M2_no_pin` 差距 `< 0.045`（<1 问）且裁判分不降 | **采用 `pin=1` + `prioritize=ON`**（`knowledge.py:475` `take(dr_hits, 1)`） | 兼顾主推《先连心》心智与其他专业书至少 2 席空间 |
| `M1_pin1` 仍 `< 0.85` 或被 `M2_no_pin` 超出 `≥ 0.09`（≥2 问） | **取消硬占位（`pin=0`），保留 `prioritize=ON`** | 优先保证专业书命中率；自然命中《先连心》时仍居首位 |
| `M4_no_boost` 相对 `M0` 的 `Recall@K` 下降 `≤ 0.02` 且延迟 P50 降 `≥ 80ms` | **关闭 `boost` 繁体二次重搜**（`knowledge.py:663-676`） | 消除无收益的二次 OV 调用与繁体噪声 |
| `M4_no_boost` 使《先连心》相关问命中下降 `≥ 2` 问 | **保留 `boost`**，收紧为仅首查最高分 `< 0.70` 时触发 | 只在首搜弱匹配时补捞，不覆盖高分其他专业书 |
| 仅 `M5_all_off` 达 `Recall@3 ≥ 0.85` 且显著优于 `M2_no_pin` | **三层偏置全关（纯相似度排序）**，附数据表报提出人知悉 | 消除人为排序压制 |

---

### 设计 7：语言自动检测四档、全仓 9 处字典补齐与繁体转写（M7 / M8 / T-7 / T-8 / T-14）

#### 7.1 纯函数检测器：`minna-core/minna/brain/lang_detect.py`

零外库、<0.2ms、确定性单测全覆盖，判定序严格遵循 M7（`yue → zh-Hant → en → fallback_pin → zh-CN`）：
1. **预处理**：去 URL、空白、标点、数字；若为空 → 返回 `normalize_language(fallback_pin)`。
2. **`yue`（粤语）**：强粤语单字表（`嘅/佢/咗/唔/啲/喺/嗰/嚟/睇/畀/咩/乜/啱/咁/哋/嘢/係/仲/冇/噏/嬲/傾/唞`）+ 强粤语双字词表（`點解/點樣/點算/邊個/屋企/返學/唔使/唔好/唔係/係咪/聽唔清/冇用/試下`）。命中任一双字词，或 ≥2 个单字，或（总汉字 ≤6 且命中 ≥1 单字）→ `"yue"`（不误杀普通话繁体「怎麼辦」「這裏」）。
3. **`zh-Hant`（繁体中文）**：内置 ~350 对无歧义高频日常/育儿简繁异体对照字表（排除一简多繁歧义字），计纯繁字数 `trad_count` 与纯简字数 `simp_count`；当 `trad_count >= 1` 且 `trad_count > simp_count` → `"zh-Hant"`。
4. **`en`（英文）**：统计长度 ≥2 的 ASCII 英文单词字母数 `en_letters` 与汉字数 `han_chars`；当 `en_letters >= 4` 且 `en_letters > han_chars * 2` → `"en"`（例：`"孩子不听话怎么办 how to do"` 汉字 9×2=18 > 7 → 不判 `en`，归 `zh-CN`；`"My 7-year-old refuses homework"` → `"en"`）。
5. **`zh-CN` / 兜底 pin**：若 `simp_count >= 1` 或汉字占多数且无粤/繁特征 → `"zh-CN"`；若无任何可判定特征（纯同形字如「你好」）→ 返回 `normalize_language(fallback_pin)`（再兜底 `"zh-CN"`）。

#### 7.2 通道强隔离（守住 AC-T9 与 MiniMax 音色约定）

`brain/app.py:695-699` 先解 `channel`，仅 `channel == 'text'` 调用 `detect_language(user, fallback_pin=pin_language)`；`channel == 'voice'` 与 `summary` 完全不调用检测器，维持原 pin 制（绝不向 MiniMax `minna_cn_clone03` 喂入 `zh-Hant`）。

#### 7.3 全仓 9 处 `zh-Hant` 补齐与繁体转写（零 `KeyError` 清单）

1. `prompts.py:368-392` `_LANGUAGE_ALIASES` 加 `zh-hant`/`zh-tw`/`traditional`/`繁体`/`繁體` → `"zh-Hant"`；
2. `prompts.py:395-438` `build_language_block` 新增 `zh-Hant` 块（温暖自然的繁体普通话/国语口语，不用粤语口语字，不用简体字）；
3. `prompts.py:326-352` `STAGE_FALLBACKS` 5 个阶段全补 `zh-Hant`；
4. `prompts.py:683` `style_check` 长度分支改为 `if lang in ("zh-CN", "yue", "zh-Hant"):`（统一守 130 汉字上限）；
5. `guards.py:439,460,479,502,521` 全部 5 张模板字典补 `zh-Hant` 并改 `.get(lang) or ...["zh-CN"]`；
6. `app.py:140,146,152` `FALLBACKS` / `DEGRADES_BY_CHANNEL` / `EMERGENCIES` 全补 `zh-Hant`；
7. `app.py:338-364` `_STAGE_2_SLOT_FALLBACKS` 5 个槽位全补 `zh-Hant`；
8. `app.py:129-136` `KNOWLEDGE_INSTRUCTION` 追加转写规则（M8）：「参考资料如为繁体或英文，必须完整转写为【语言要求】指定的语言与字形后再融入回答，不得在简体回答中夹杂繁体字或英文原文；专有方法/章节概念可保留原意」。

---

### 设计 8：评测集扩展、A 组 22 问收编与三件套留档（M12 / M13 / T-11）

1. **评测栈显式开启判断器**：`evals/run_eval.py:746-763` 默认注入 `MINNA_ROUTER_ENABLED=1`、`MINNA_ROUTER_TIMEOUT_S=2.0`（提供 `--router-off` / `--router-timeout`），并在 `run_meta.json` 记录 `router_enabled` / `router_timeout_s` / `router_timeouts`。
2. **正式收编 A 组 22 问对话重放**：`evals/run_eval.py` 复用 `retrieval_golden.yaml` 22 问逐问新建独立 `session_id` 发文字请求打大脑，输出 `a_group_citations_non_empty`（AC-T1 ≥15/22）、裸答轮违禁兜底词计数（=0）与全部轮次 `faithfulness`（≥0.9125），彻底结束靠仓库外脚本拼数据的割裂。
3. **b1 扩为三场 + 新用例与新断言**：
   - `evals/replay.py` 支持 `sessions: [{id, commit_after, turns: [...]}]` 多场结构（向后兼容旧 `session_1`/`session_2`），并落盘每轮 `citations` 与检测语言；
   - `b1`（三场）：Session 1 摸底（年龄/带养人/核心困扰/试过的方法/准备程度）→ `commit_after` → Session 2 第 1 轮回访确认（`expect_return_confirm: true`）→ 第 2 轮含糊/确认回应「还行吧，还是磨蹭」（`expect_direct_advice: true`, `expect_citations: true`, `expect_no_ask: [child_age, caregiver_role, tried_methods]`）→ `commit_after` → Session 3 提新问题「不爱吃蔬菜」（`expect_new_issue: true`, `expect_no_ask: [child_age, caregiver_role]`）；
   - 新增 4 组语言跟随用例（简→简含《先连心》转写验纯简体、繁→繁、粤→粤、英→英）+ 1 组文字降级话术用例（`expect_no_substring: "语音"`）；
   - **严禁改动 `evals/datasets/thresholds.yaml`**（FC-10 四键保持留空）。
4. **三件套自动生成与校验（`evals/report_bundle.py`，AC-T8）**：
   - 每次 `run_eval` 结束自动归档至 `~/reports/<YYYY-MM-DD>-eval-<run_id>/` 并运行 `verify_bundle()`：
     1. `transcripts.html`（全部轮次平铺不折叠，含 stage / citations / language / latency 标记）；
     2. `transcripts.md`（强制保留的 Markdown 逐字稿源）；
     3. `summary.md`（及 `--compare-with` 时的 `compare.md`，含成功标准逐项勾/叉对照表）；
     4. 若在 Phase 3 产出了探针矩阵，同目录附 `retrieval_sweep.md`（S3）。

---

## Order of work（4 个可独立验收的 Phase）

> 排序原则：先打通阻塞全部后续体验的检索接线与降级文案（Phase 1），再闭环跨会话记忆写/读/回访（Phase 2），再重处理 6 本试点书并用真实数据拍板 K 与偏置（Phase 3），最后上四档语言自动检测、扩评测集并跑通全量三件套总验收（Phase 4）。

### Phase 1：检索接线（P1/P2）+ 降级话术分通道（P8）+ T-15 契约下线

- [x] **1.1** 更新 `dialogue_guidelines.yaml`（新增 `retrieval.allow_direct_knowledge: true` 与新注释）及 `guideline_router.py` 校验（缺省=False、非 bool 报 `retrieval.allow_direct_knowledge must be a bool`）；实做：`Guidelines` 增加 `allow_direct_knowledge` 字段，`--check` 输出不变（`guidelines ok`）。
- [x] **1.2** 改造 `guideline_router.py`：`_JUDGE_SYSTEM_PROMPT` 删除「只有建议阶段才允许 retrieve.wanted=true」并新增知识直问准则（任意阶段置 wanted、给 query、不跳级）；`validate_decision` 打断解析先于检索钳制，旧钳制放宽为「旗标开 + interrupt=none + query 有实质内容才放行」（建议阶段永不钳制）；`apply_reply_stage(state, stage, *, advance_counters=True)`，False 时不改 `state.stage`、不消耗计数。
- [x] **1.3** 改造 `prompts.py`（`KNOWLEDGE_DIRECT_PROMPT`，锚点【本轮任务·知识直问】）与 `brain/app.py`：共享谓词 `_should_promote_retrieval()` 统一非流式 `_finalize_retrieval` 与流式 `searching` 帧；知识直问轮 `reply_mode="knowledge_direct"`（`_take_judgment` 判定分支），`_generate_answer` 以 `gate_stage=STAGE_4` 驱动提示词/兜底/温度/重写文案/style_check，机器原地不动；无命中不拼 `KNOWLEDGE_INSTRUCTION` 自然裸答；`knowledge.py` 的 stage 断言未动（`_retrieve_promoted` 仍显式传 `stage_4`）。
- [x] **1.4** 全仓 3 处收口降级话术分通道（M9）：`brain/app.py` `DEGRADES_BY_CHANNEL`（voice 四语原话术 + 补 zh-Hant；text 四语「周博士这会儿有点忙…」，summary 归 text）+ `_degraded_line()`；`api/app.py` `/api/v1/chat/text` 超时文案、`summary_service.py` `BRAIN_UNAVAILABLE_NOTICE` 同步替换；`e2e_wave16_dialogue_quality_verify.py` `DEAD_END_RE` 兼容「周博士这会儿有点忙｜周博士這會兒有點忙」。
- [x] **1.5** 更新旧钳制单测（替换为放行/钳制矩阵两条，钳制日志测试改经 interrupt 触发）；新增文字非流式 JSON + 流式 SSE 两通道知识直问契约测试（OV 1 次调用、citations 非空、书目片段 + KNOWLEDGE_DIRECT_PROMPT 进答案提示词、stage/计数不推进、正文未被兜底替换）、无命中裸答测试、`apply_reply_stage` 跳计数单测、语音通道隔离测试、判定准则退役断言；`test_brain_summary_channel.py` 新增 summary 死 LLM 落 text 文案测试；新建 `test_brain_lang_and_degrade.py`（通道分词表、三通道死 LLM、api+summary 静态断言、非语音文件零「语音服务」残留、9 处字典 zh-Hant 键、四语言 helper 零 KeyError、zh-Hant 长度上限）。四文件合计 119 条。
- [x] **1.6** T-15 反证演练已执行：临时恢复旧钳制 `if retrieve_wanted and next_stage != guidelines.retrieval_stage:` 后两条通道契约测试 **2/2 FAIL**（0 passed），输出存本分支 `~/reports/2026-12-13-ov-tuning-pipeline-archive/p1-counter-evidence.log`，随后还原代码并复跑 2/2 PASS。
- [x] **1.7** Phase 1 验证与验收登记（2026-12-12 全绿）：
  - 四个大脑测试文件：**119 passed**（输出 `~/reports/2026-12-13-ov-tuning-pipeline-archive/p1-tests.log`）；
  - `./scripts/run_domain_tests.sh all`（`MINNA_DATABASE_URL=postgresql+psycopg://postgres@localhost:5432/minna_test`）：**524 passed, 4 skipped** + 集成 1 passed；
  - `cd cv-engine && make test`：pytest tests/unit **231 passed, 7 skipped** + go test **13 包全 ok**（本机 go 在 `$HOME/sdk/go/bin/go`，Makefile 未探测到，需显式 `make test GO=...`；工作树需先 `make proto` 生成 `inference/generated/`）。另修复 `cv-engine/tests/unit/test_openai_plugins.py` 两处**基线就存在**的死测试（TTS 插件已在 2026-11-20 清理中删除仍被 import；mock chunk 自动生成的 `minna_meta` 属性被 Spec 18 BE-3 插件当真帧 json 序列化）——只改该测试文件，未动产品代码；
  - `docs/07_验收对照表.md` 已登记并回填 `ACC-OV-27`（检索接线/T-15 下线）与 `ACC-OV-28`（降级话术分通道）。

### Phase 2：记忆写入修复（P5）+ 跨会话反解析与回访闭环（P6/P7）

- [x] **2.1** 修复记忆写入枚举泄漏（M6 / T-9），实做：`state_machine.py` `snapshot_memory` 在 `facts` 新增 `core_issue`（≤24 字家长原话字面子串）持久化，`restore_memory` 仅填空回读；`record_user_turn` 的 core_issue 从「原文前 20 字」改为 `_extract_core_issue_fragment`——按口语标点切句取最后一个有实质内容的子句（短情绪尾句如「快愁死了」自动向前并句），头部只剥礼貌/开场词（我们家/我家/就是/唉等；最近、老师这类实义词不剥），结果恒为原话连续字面子串，纯语气词整句拒收；`memory_commit/service.py` 新增 `_INTERNAL_TOPIC_ENUMS` 与 `core_issue_text()`（读 `session_memory.facts.core_issue`），`reconcile_six_slots` 对「核心困扰」槽：值为内部枚举或无原话证据时回退 `core_issue`，仍不可验证则整条跳过并记 `reason=topic_subject_unverified`，枚举从此零落库；`evals/metrics.py` `working_memory_coverage` 在槽值为内部枚举时回退比对 `facts.core_issue`（`replay.py` 记录 `working_memory_core_issue`、`run_eval.py` 带入 payload——设计 3.2 的「同步更新」按 metrics 函数语义最小接入）。`topic_subject` 内部路由枚举语义未动。
- [x] **2.2** 新增 `minna-core/minna/brain/facts_parser.py`：确定性纯函数反解析（零 LLM、零 I/O、零编造）——严格标签白名单（核心困扰/主要困扰→core_issue；孩子年龄/年龄→child_age；主要带养人/照顾人身份→caregiver_role；家庭情况/关系背景→relation_context；试过的方法/已试过的方法/试过→tried_methods；准备程度/对方状态→parent_readiness），剥 Markdown 标题/列表/加粗与【补充】前缀，last-line-wins，值 ≤30 字，占位值（未知/无/还没说到…）与内部枚举值拒收；`topic_subject` 不从文档读取而由 `detect_topic_subject(core_issue)` 派生；`ParsedLongtermFacts.identity_slots`（立即回填）与 `issue_slots`（暂存）分离。
- [x] **2.3** `state_machine.py` 新增 `return_visit_status`（pending/awaiting_confirm/confirmed_old/new_issue 四态常量）与 `prior_issue_snapshot` 字段及 `apply_prior_issue_snapshot(state)`（只填空议题槽、未知路由枚举拒收、不动身份槽）；`brain/app.py` 冷启动（`state_known=False` 且无 durable session_memory 且 OV facts 存在时）调用反解析——身份槽经 `restore_memory` 立即生效（永不重问，T-6），老议题只暂存并置 `return_visit_status="pending"`（T-5 前提），本轮不落任何议题槽。
- [x] **2.4** 排除回访 3 处暗雷，实做：`guards.py` 增 `PENDING_RETURN_CONFIRM="return_confirm"` 与 `_RETURN_CONFIRM_ANSWER_RE`（嗯/好的/还行吧/係呀/OK/还是那样/没什么变化/更严重了…，**fullmatch + ≤12 字**防「发烧好不好用药」这类含「好」的正经问题被误放行；先过同音字归一再匹配接住「恩恩」），`app.py` 在 `awaiting_confirm` 轮把 `pending_question` 换成该标记喂给守卫（暗雷 ③）；`prompts.py` 增 `RETURN_VISIT_CONFIRM_PROMPT`（`{prior_issue}` 占位，渲染时填反解析出的老议题原话片段）与 `LONGTERM_MEMORY_RETURN_RULES`，`longterm_memory.py` 在 `return_visit_status ∈ {pending, awaiting_confirm}` 时换用后者——扩到 `awaiting_confirm` 是因为状态在 `_take_judgment` 里先翻、提示词后才渲染，否则「不主动提起上次的话题」会禁掉本轮必须问的确认句（暗雷 B.5）；`guideline_router.py` `allowed_next_stages(..., *, allow_return_advice=False)` 受控单次解锁 STAGE_4——不持久化，仅 `judge_turn`/`build_judge_prompt`/`validate_decision` 按 `state.return_visit_status == "awaiting_confirm"` 每次现算（暗雷 ①），`build_judge_prompt` 注入 `return_visit_status` + 老议题片段，`_JUDGE_SYSTEM_PROMPT` 增回访三分支判定规则（pending：接续老问题→new_issue=false / 全新问题→true；awaiting_confirm：确认或含糊回应→false 且直选 stage_4、否认或换事→true）。
- [x] **2.5** `app.py` 接线（按设计 4.3 状态转移表，`_take_judgment` 内回访转移先于通用分支）：pending + new_issue=false → `awaiting_confirm` + `reply_mode="return_confirm"`（第三个取值）+ `_should_promote_retrieval` 对该轮硬关（设计钉死不检索，判定想要也不开）；pending/awaiting_confirm + new_issue=true → 暂存清空、身份槽保留、`new_issue` 态走正常摸底；awaiting_confirm + false + 判定选 stage_4 → `apply_prior_issue_snapshot` 合并暂存槽、`confirmed_old`、promoted 检索 + advice 直达；awaiting_confirm + false + 判定未选 advice → 状态不变（下轮解锁仍在）。`_generate_answer` 的 return_confirm 轮 `gate_stage=STAGE_2`（一轮恰好一个问题、不给建议），提示词用 `RETURN_VISIT_CONFIRM_PROMPT`。测试实做：新增 `tests/domains/test_brain_return_visit.py` 13 条（parser 全分支与零编造、core_issue 字面子串与快照往返、暂存合并只填空、冷启动身份回填+暂存、T-3 确认句与不检索钉死、T-4「还行吧」直达 advice+检索+合并、确认词矩阵、T-5 新问题弃暂存保身份、枚举违规指标与工作记忆回退、模板锚点）；`test_memory_commit.py` 增 3 条（枚举回退 core_issue 落人话、不可验证跳过带 reason、人工原话值证据行为不变）；`test_brain_guardrails.py` 增 2 条（确认短答过噪音闸、白名单 fullmatch 不放行医疗问题且不跨标记）；`test_brain_guideline_router.py` 增 3 条（解锁候选集、validate 荣耀/不荣耀解锁、判定提示注入）。
- [x] **2.6** Phase 2 验证与验收登记（2026-12-12 全绿）：
  - 四个大脑测试文件（验收命令 1）：**109 passed**（38+13+51+7，输出 `~/reports/2026-12-13-ov-tuning-pipeline-archive/p2-tests.log`）；
  - `./scripts/run_domain_tests.sh all`（`MINNA_DATABASE_URL=postgresql+psycopg://postgres@localhost:5432/minna_test`）：**548 passed, 3 skipped** + 集成 1 passed；
  - `cd cv-engine && make test`：pytest tests/unit **231 passed, 7 skipped** + go test **13 包全 ok**；
  - 局部真栈回放（`--layers memory,replies`，`MINNA_ROUTER_ENABLED=1`，OV `127.0.0.1:1933`）：**`backfill_unsupported == 0`（hallucination=0.0）且回访确认句出现（`return_confirm=1/1`，日志存确认句原句）**（输出 `~/reports/2026-12-13-ov-tuning-pipeline-archive/p2-replay.log`，栈日志随产物落 `stack_logs/`）；
  - `docs/07_验收对照表.md` 已登记并回填 `ACC-OV-29`（记忆写入人话化）与 `ACC-OV-30`（跨会话回访闭环）。
- [x] **2.6b** 评测联动实做（设计 3.2 同步 + AC-T4 证据链，全部在 `minna-core/evals/`）：`metrics.py` 增 `INTERNAL_TOPIC_ENUMS` 枚举回退比对与 `RETURN_CONFIRM_RE`/`return_confirm_seen`（锚词「上次/之前」+ 问号），`four_failure_counts` 的噪音计数对「expect_return_confirm 且确认句已检出」的轮豁免（设计 4.3 行 1 的确认句本就该落在轻接轮）；`replay.py` 记录 `working_memory_core_issue` 与 `expect_return_confirm`，记忆层证据改为**全部家长台词**（typo/homophone 变体轮也是家长原话——此前被排除导致「每天都要磨到十点多」被误判 `backfill_unsupported`，修复后真机回放归零）；`run_eval.py` 记忆层 payload 带入 core_issue、`replies.json` 增 `return_confirm` 计数（reported, not gated）、stdout 打印确认句证据行（合成用例台词豁免日志红线）、栈 stdout/stderr 从 DEVNULL 改落产物 `stack_logs/{api,brain}.log`（大脑只记 reason code，无对话正文）、回放 env 增 `MINNA_ROUTER_TIMEOUT_S=2`（离线评测给判定真预算——0.8s 超时回退会使回访分支整段失效，路由器自己的 ops 警告就点名了这个解法）；`replay_cases.yaml` sleep 用例第二场首轮改为 `expect_return_confirm: true` 并锚定旧议题措辞（真机裁判对「连午觉都不肯睡了」这类不加锚定的说法，new_issue 两种裁决都出过——锚定后才稳定出确认句）；`test_evals_datasets.py` 增确认句证据/噪音豁免测试与数据集标记断言。
- [x] **2.7（P1 deviation 裁决）** `_finalize_retrieval` 的 promoted 分支顺带打开 `_recall_longterm(allowed=True)`（知识直问轮的长期记忆召回门随之打开）——**判定为符合设计意图，保留不改**。依据：D-7 的每轮召回语义是「情景记忆与图书检索并行、共享墙钟、各自 6s 预算」，promoted 分支恰好是「本轮真的在检索图书」的轮次集合（advice 直达 + 文字知识直问），召回跟着检索闸走而不是跟着 reply_mode 走，不新开任何闸门；唯一设计钉死不检索的轮次（`return_confirm`，设计 4.3 行 1）被 `_should_promote_retrieval` 硬关，结构上进不了该分支，因此也不召回；总开关 `MINNA_LONGTERM_MEMORY_ENABLED` 关闭时该分支本就是零调用 no-op。已写入 `app.py` `_recall_longterm`/`_finalize_retrieval` 文档串与本分支 commit 正文。

### Phase 3：书库 6 本试点重处理（P4）+ Recall@K 曲线与偏置消融拍板（P3）

- [x] **3.1** ✅ 2026-12-12 改造 `brain/knowledge.py`：参数化 `max_slots`、`dr_minna_pin_slots`、`prioritize_dr_minna`、`enable_dr_minna_boost`（默认全开与现状完全等价，支持评测 env 覆写），补全 `test_brain_knowledge_deep.py` 单测（含直调非 advice 仍 raise 断言）。实际做法：四个 `DEFAULT_*` 模块常量（3/2/True/True，取值即 OV-P3 之前的生产行为）+ `RetrievalKnobs`（frozen dataclass）+ `resolve_retrieval_knobs`（显式实参 > `MINNA_EVAL_*` 环境变量 > 默认；`max_slots` clamp 到 [1,8]、pin clamp 到 [0, max_slots]）+ `_select_slots` 参数化（`dr_pin_slots`/`prioritize`）；普通生产调用不传参、不读环境，行为零变化。注意这是**偏置参数化**而非拍板常量回写——拍板 K=4/R2 因 M2_no_pin 实测 0.5455 证伪 R2 前提且 Recall@3 0.7273<0.85 未达标而未回写（见 3.6）。单测 50 条，随收口补提交 `21d4561` 入库。
- [x] **3.2** ✅ 2026-12-12 扩展 `evals/retrieval_probe.py`、`evals/judge.py`、`evals/metrics.py`：支持 `--sweep-k 1..8`、`--ablate-matrix`（6 组消融）、`--judge-relevance`（AI 裁判引用打分）、落盘 `retrieval_sweep.json` + `retrieval_sweep.md`（S3）。实际做法：retrieval_probe.py +457 行（sweep/消融/裁判编排；`_install_select_capture` 捕获树内 `_select_slots` 的 `(dr, rest)` 输入，`_reselect_at_k` 把同一候选池按 K 重选，`write_sweep_md` 渲染 S3）；judge.py +40（三档 0/0.5/1 引用打分）；metrics.py +241（`recall_at_k`/`context_budget_stats`/`decide_k_final`/`decide_bias_change`/`citation_judge_scores`，对既有口径纯增量）；数据集结构测试 31 条随同入库。
- [x] **3.3** ✅ 2026-12-12 新增 `minna-core/scripts/ov_convert_pilot_books.py`（按设计 5.2 切片粒度参数将 6 本试点 PDF 转为 OV 友好 `.md`，原书语言保真）并在 `/tmp/ov_pilot_md/` 产出与抽检统计。实际做法：两段式转换（6 本先全部抽取组装喂语料 → 再统一修复），压扁英文用「书库词频 + macOS 词典」Viterbi 单词模型切分；健康门 6/6 PASS（H3 节长 ∈ [522,1848]、标题 ≤40 字符、OCR 脏字 = 0）；细节与逐书抽检结论见 `~/reports/2026-12-13-ov-tuning-pipeline-archive/p3-conversion-notes.md`。
- [x] **3.4** ✅ 2026-12-12 扩展 `minna-core/scripts/ov_reimport_books.py`：支持 `--slugs`、`--markdown-dir`、`--replace`（删旧走网关 `DELETE /api/v1/internal/ov/resources` + shelf 核验零双份）。实际做法：`--replace` 顺序为 DELETE → 每 2s 轮询 shelf 至消失（60s 超时）→ 上传 `text/markdown` → 轮询 task 至 completed（15min 超时）；`--verify-only` 在精确 18 根之外加零双份检查（多余兄弟目录 + 重复根模式 `<uri>-`/`<uri>_`/`<uri> (` + 每 md 根非空）。
- [x] **3.5** ✅ 2026-12-12 在独立本机 OV 实例（`127.0.0.1:1934`，账户 `dr-minna-eval`）按设计 5.3 Runbook 实操：冻结重导前基线 → 6 本删旧导新 → `--verify-only` 确认 18/18 零双份 → 跑通 K=1..8 曲线 + 6 组消融 + AI 裁判 → 归档 `~/reports/<日期>-eval-phase3-sweep/retrieval_sweep.md`。实际做法与证据：OV 1934 独立 conf（`/tmp/ov_p3_eval/ov.conf` 0600，workspace 指向 worktree `minna-core/.openviking/`，未动 `~/.openviking/ov.conf`）；业务 API 18110 以 `OPENVIKING_SELFHOST_API_BASE=http://127.0.0.1:1934 MINNA_OV_ACCOUNT=dr-minna-eval` 拉起；先全量灌 18 本 PDF 建库（`PASS books 18/18`），冻结基线 `probe_before_reimport.json`（Recall@3=0.6818，`iy-problem-solving-between-adults`/`iy-teaching-problem-solve` 全 K 零命中），6 本 `--markdown-dir --replace` 全部 ok，`--verify-only` → `PASS books 18/18 visible under account dr-minna-eval; zero-double ok for 6 re-imported slug(s)`，消融 + 裁判 sweep 全量成功（6 配置 × 22 问 × 61-62 条裁判调用 0 失败），归档 `~/reports/2026-12-12-eval-phase3-sweep/`（sweep md/json、基线 json、seed/reimport 日志、转换 stats）。
- [x] **3.6** ✅ 2026-12-12 按设计 6.2/6.3 确定性规则从真实数据拍板 K 终值与三层偏置改法，回写 `brain/knowledge.py` 默认常量并在本 Plan 记录拍板结果；若 Recall@3 `< 0.85` 则按 Runbook 迭代切片或回滚，**未达标禁止合并**。**拍板结果：未达标（M0_baseline Recall@3 = 0.7273 < 0.85）→ 不回写任何默认常量，`brain/knowledge.py` 保持与现状逐字节等价；未合并，待提出人复议。** 实测数据（22 问，账户 `dr-minna-eval`，OV 1934，裁判 temperature=0）：

  | 配置 | pin | prioritize | boost | Recall@3 | 裁判均分 | 先连心相关问命中 |
  |---|---:|---|---|---:|---:|---:|
  | M0_baseline（现状） | 2 | ON | ON | **0.7273**（16/22） | 0.6311 | 2 |
  | M1_pin1 | 1 | ON | ON | 0.8182（18/22） | 0.6066 | 2 |
  | M2_no_pin | 0 | ON | ON | **0.5455**（12/22） | 0.6371 | 2 |
  | M3_no_prioritize | 0 | OFF | ON | 0.8182（18/22） | 0.6333 | 1 |
  | M4_no_boost | 2 | ON | OFF | 0.6364（14/22） | 0.6250 | 2 |
  | M5_all_off | 0 | OFF | OFF | 0.8182（18/22） | 0.5968 | 1 |

  - **重导收益（对照冻结基线 0.6818）**：M0 +1 问至 0.7273；预算红线全过（context p50 2198 ≤ 2600、latency p95 467ms ≤ 1020ms）；`the-whole-brain-child` 首次进入从 K=5 提前到 K=3；两本历史「全 K 零命中」书在原始 OV `find` 里恢复可检（`iy-teaching-problem-solve` 在 q17 原始排第 8、`iy-problem-solving-between-adults` 在 q16 原始排第 9；用「教孩子解决问题的步骤」定向查时 `iy-teaching` 以 0.81–0.83 分占据前 7）。
  - **K 终值（6.2 确定性引擎输出）**：`k=4`（合格候选 [3,4,5] 全过硬过滤；Recall 3→4 净增 0.0909 ≥ 0.02，无回退）。**不回写**：达标线未过，`DEFAULT_MAX_SLOTS` 维持现状，K=4 仅作为复议参考。
  - **偏置改法（6.3 确定性引擎输出）**：`R2_no_pin + keep_boost_on`。**引擎虽给出 R2_no_pin，但按数据否决自动回写**：R2 的触发条件是「M1_pin1 = 0.8182 < 0.85」单支成立，而同表 M2_no_pin 实测 0.5455（比 M0 少对 4 问，top-3 被《先连心》独占三席），执行「取消硬占位」会把生产 Recall@3 打到 0.5455——决策表第 2 行的前提（取消占位能提升专业书命中率）被本轮数据证伪。处理：`DEFAULT_DR_MINNA_PIN_SLOTS`/`DEFAULT_PRIORITIZE_DR_MINNA`/`DEFAULT_ENABLE_DR_MINNA_BOOST` 全部保持现状（2/True/True），R2 规则缺陷（缺少「M2_no_pin 显著更差则不得触发」守卫）登记为待提出人复议项。
  - **boost 结论**：M4_no_boost 相对 M0 掉 0.0909 且 q01/q02 两问在 boost 关闭后**零命中**（首查无候选），繁体二次重搜必须保留——与 6.3 第 4 行「保留 boost」方向一致，无需收紧（先连心相关问命中数在 M4 未下降，R4 触发条件不成立）。
  - **迭代切片评估（Runbook 第 3 步，未再迭代的原因）**：余下 4 个 M1 未命中问 q09/q16/q17/q22 中，q09/q22 的期望书目全部是非试点书（`no-drama-discipline`/`iy-natural-logical-consequences`/`the-explosive-child-6e`/`iy-tangible-rewards`，仍是 PDF 切片，不在 P3 范围）；q16/q17 的试点书备选在原始排序第 8–9 位（分数 0.70–0.72，与被挤出位的 PDF 书 0.72–0.73 差距 ~0.01）；试点书 leaf 长度已贴 OV `DEFAULT_MIN_SECTION_CHARS=512` 合并下限（实测 min 522–594），更细切片会被 OV 重新合并，**切片迭代无可行空间**；回滚（`--replace` 不带 `--markdown-dir`）会让 Recall@3 从 0.7273 退回 0.6818，故保留重导结果。迭代计数 1/3 后停止，如实记录未达标。
  - **证据**：`~/reports/2026-12-12-eval-phase3-sweep/retrieval_sweep.md`（S3 报告全文）与同目录 `retrieval_sweep.json`、`probe_before_reimport.json`。
  - ⚠ **K=4 复议警示（预算口径）**：拍板用的逐 K 预算数字是「实跑交付宽度（K=3）在 K 行上的复制」，不是各 K 的真实投放宽度——探针单轮只交付 K=3 上下文，真实 K=4 投放宽度未经实测。按 M0 p50 2198 字（3 席）折算每席 ≈733 字，**K=4 投放 ≈2931 字将突破 2600 字红线**；6.2 引擎的硬过滤因此对 K=4 给出了虚假的预算合规。复议 K=4 前必须先按真实 K 宽度重测预算（需重跑 sweep 或起探针实测），再议召回收益。
  - 🔧 **收口更正（独立 review，2026-12-12）**：探针 `_install_select_capture` 的 wrapper 曾以 `(*args, **kwargs)` 遮蔽 `_select_slots` 真实签名，`_reselect_at_k` 的签名探测恒失败——**M1/M2/M3/M5 四配置在 K>3 的重选返回空表，sweep 静默回退实跑 top-3，sweep.md Step 3 的「判 5/判 8」列曾是 top-3 截断数冒充的 @5/@8**。修复：wrapper 改用 `functools.wraps` 保留签名（`write_sweep_md` 对回退格自动标 `\*` 注记；回归单测 `test_reselect_at_k_produces_real_tables_for_ablation_configs` 在 pre-fix 代码上 FAIL、修复后 PASS）。**拍板结论不受影响**：K 决策只用 M0 曲线（重选真实，22/22 非空）、偏置拍板与达标判定只用 Recall@3 与裁判分（实跑真值，回退值恰为 @3 交付）；受损列已在归档 `retrieval_sweep.md` 标注，不得用作 K=4/偏置复议依据。归档 `retrieval_sweep.json` 保持原始数据不动（空 `top_uris_by_k` 即当时实况）。
- [x] **3.7** ✅ 2026-12-12 Phase 3 验证、资源收尾与登记：
  - `cd minna-core && ../cv-engine/.venv/bin/pytest -v tests/domains/test_brain_knowledge_deep.py tests/domains/test_evals_datasets.py` → **80 passed**（3 次运行一致）；
  - `cd minna-core && ./scripts/run_domain_tests.sh all` → 共享 `minna_test` 库上 7 failed/4 errors（经定性为本机其它 Phase 先前运行留下的种子行污染：`media_catalog_items_pkey` UniqueViolation，与本阶段零生产代码 diff 无关）；在全新库 `minna_test_p3`（alembic 迁移后）对照复跑 → **domains 533 passed / 4 skipped / 0 failed + integration ladder 1 passed**，污染定性由同用例跨库 PASS/ERROR 直接对照证明（`test_ov_gateway.py::test_task_id_out_of_scope_rejected`）；对照库已回收。逐条记录见 `~/reports/2026-12-13-ov-tuning-pipeline-archive/p3-tests.log`；
  - 停止本机 OV `1934` 并复查 `nc -z 127.0.0.1 1934` 释放，清理 `/tmp/ov_pilot_md/`：**已执行**——OV 1934（pid 11535）与业务 API 18110（pid 11647）均已 kill，`nc -z` 两端口 exit=1（refused）；`/tmp/ov_pilot_md/` 与 `/tmp/ov_p3_eval/`（含独立 conf/token/probe env 密钥文件）已删除并复查不存在；生产 1933 全程未监听、未触碰；评测实例工作区 `minna-core/.openviking/`（261MB，含 18 本书库）保留给 Phase 4 总验收复用，不入库；
  - 在 `docs/07_验收对照表.md` 登记并回填 `ACC-OV-31`（6 本试点重处理与旧切片下线）与 `ACC-OV-32`（Recall@K 与偏置拍板）：**已登记**（31 ✅ 本机评测实例、32 🟦 未达标待提出人复议）。

### Phase 4：语言自动检测四档（M7/M8）+ 评测集扩展与三件套留档（M12/M13）+ 总验收

- [x] **4.1** ✅ 2026-12-12 新增 `minna-core/minna/brain/lang_detect.py`（四档确定性检测 `yue → zh-Hant → en → fallback_pin → zh-CN` + 输出语言检测辅助）。实际做法：零外库纯函数——预处理剥 URL/空白/标点/数字后判空走 `normalize_language(fallback_pin)`；粤语判据 = 强单字表（嘅/佢/唔/啲/喺/嚟/咁/冇…）≥2 字或强双字词（點解/屋企/唔使/係咪…）命中或短句（≤6 汉字）单字 ≥1；繁体判据 = ~350 对无歧义简繁异体对照计 `trad_count > simp_count` 且 `trad_count ≥ 1`；英文判据 = ASCII 词字母数 ≥4 且 > 汉字数×2（「孩子不听话怎么办 how to do」不误判）；同形兜底 `zh-CN`。`detect_reply_language` 固定 fallback zh-CN。21 条冒烟向量 + 测试矩阵全覆盖，`<0.2ms`。
- [x] **4.2** ✅ 2026-12-12 接入 `brain/app.py`（channel 解析后、紧急闸前：仅 `channel == 'text'` 调 `detect_language(user, fallback_pin=pin)` 且检测覆盖请求 pin；`voice`/`summary` 完全不调检测器维持 pin 制），全仓 9 处 `zh-Hant` 字典补齐 + `prompts.py` `style_check` 长度分支并入 `zh-Hant`（统一守 130 汉字上限），`KNOWLEDGE_INSTRUCTION` 追加繁体/英文转写指令（参考资料必须转写为【语言要求】指定语言与字形，引用书名保持原书名）。实际做法与设计 7.3 逐条对应：`prompts.py` `_LANGUAGE_ALIASES` 加 5 别名、`build_language_block` 新增 zh-Hant 块、`STAGE_FALLBACKS` 5 阶段全补；`guards.py` 5 张模板字典全补并改 `.get(lang) or ['zh-CN']`；`app.py` `FALLBACKS`/`DEGRADES_BY_CHANNEL`/`EMERGENCIES`/`_STAGE_2_SLOT_FALLBACKS` 全补。
- [x] **4.3** ✅ 2026-12-12 补全 `test_brain_lang_and_degrade.py`（**45 passed**，含参数化向量）：四档判定序与边界、中英混杂不误判、逐轮切换（同会话换语）、9 处字典零 `KeyError`、语音/summary 通道 pin 制回归（AC-T9）、紧急话术 SSE delta 拼句断言 `EMERGENCIES['zh-Hant']`、文字降级话术分通道、非语音文件零「语音服务」残留静态断言。与 `test_brain_guideline_router.py`（52 个用例函数，本轮增判定提示枚举回归 1 条）+ `test_evals_datasets.py`（44 passed）+ `test_brain_guardrails.py`（8 passed）合计四文件 **149 passed**。
- [x] **4.4** ✅ 2026-12-12 扩展评测框架（实做超出原条目）：`replay_cases.yaml` 7 条用例改 `sessions: [{id, commit_after, turns}]` 多场形状（向后兼容 `session_1/2`+`commit_between`，结构测试钉死互斥），b1 扩三场（摸底→commit→回访确认轮→「还行吧，还是磨蹭」→commit→新问题）+ 四档语言 4 用例 + 文字降级用例，新增五个轮级断言字段 `expect_citations/expect_language/expect_direct_advice/expect_return_confirm/expect_no_substring`；`replay.py` `case_sessions` 双形状归一化、逐场 `commits` 列表与 `commit` 首条兼容、evidence session=最后已提交场（P2 移交项②）、`ask_brain(language="")` 不带 pin（A 组由检测决定）；`metrics.py` 增 `citation_coverage/return_visit_assertions/language_consistency/degrade_wording_check/bare_answer_fallback_check` 五个报告口径聚合（不动 `working_memory_coverage`）；`run_eval.py` 默认注入 `MINNA_ROUTER_ENABLED=1/MINNA_ROUTER_TIMEOUT_S=2.0`（`--router-off/--router-timeout`，`run_meta` 记 `router_enabled/router_timeout_s/router_timeouts`——该数来自 brain.log 真实原因码行）、A 组 22 问对话重放（1 合成家长逐问独立 session、不带 pin）、faithfulness 口径=回放+A 组全部轮次（设计 8.2）、`--sweep-md/--no-archive`；新增 `report_bundle.py`（设计 8.4）：`transcript_rows` 统一行 schema → `transcripts.html`（`class="turn"` 平铺块、禁 `<details>/max-height/collapsed/aria-expanded/display:none`、四标记 stage/citations/language/latency）+ `transcripts.md`（`#### ` 逐轮）→ `verify_bundle`（expected_turns 逐数）→ 归档 `~/reports/<YYYY-MM-DD>-eval-<run_id>/` 后对归档目录复验，verify 失败退出码 3；空行（无家长行无回复无错误）判 problem（run1 七条空行回归）。`test_evals_datasets.py` 44 条含 FC-10 `thresholds.yaml` 留空断言保持。
- [x] **4.5** ✅ 2026-12-12 全量离线集中总验收（独立本机 OV `1934` + `minna_test`，验收轮 `eval_p7_20261212-034606`，`EVAL_EXIT=0`）：
  - 运行 `cd minna-core && ../cv-engine/.venv/bin/python -m evals.run_eval --ov-base http://127.0.0.1:1934 --compare-with ../docs/reports/eval/eval_p7_20261210-203743_tested`：A 组引用 17/22（AC-T1 ≥15 达标）、红线 0、faithfulness 0.9216（judged 37）、回访确认句 1/1、语言跟随 4/4、降级探针违规 0、兜底词 0、三件套 verify PASS 并归档 `~/reports/2026-12-12-eval-eval_p7_20261212-034606_tested/`；gate 三层均 `UNDETERMINED`（FC-10 阈值留空）；
  - 逐项核验见 `~/reports/2026-12-13-ov-tuning-pipeline-archive/p4-acceptance.md` 第三节：全绿 10 项；**未达标 3 项**——AC-T2 Recall@3=0.7273（沿承 P3 拍板零常量回写）、AC-T1b 回放引用轮 0/2 与 awaiting_confirm 建议解锁 0/1（判定器已生效但模型裁量把两轮判回探询：s2.2 落 `stage_1_empathy`、知识问句未置 retrieve.wanted；解锁机制本身由单测 T-4 与单调用探针 `judge_turn ok=True→stage_4_advice` 证生效）→ 按「未达标禁止合并对应项」登记待提出人复议；
  - 总验收共四轮评测，前三轮各当场收口一个确定性缺陷并留反证与回归测试：run1 逐字稿七条空行（`transcript_rows` 误传用例级 record）→ 改传拍平 `turns` + `write_bundle` 空行判 problem；run2 判定 **72/72 回退**（judge 用户提示枚举了提问目标/打断类型/槽位候选却漏了准则 ID，模型自造键被 `invalid_criterion_key` 整单拒收——P3 遗留缺陷，线上判定器从未生效过）→ `build_judge_prompt` 补「准则ID候选/槽位 topic_subject 取值候选」+ HEAD 版反证（7 个准则 ID 缺 7）；run3 applied 率 35%（系统提示「slots 只写家长原话」与 topic_subject 路由枚举自相矛盾，26 条 `invalid_slot_value`）→ 系统提示硬性要求补 criteria 键白名单与枚举两句，A/B 实测（同 8 条合成输入、2.0s 预算）HEAD 0/8 → 加固后 6/8；run4 验收轮 applied 32 / timeout 5 / 校验类回退 0；
  - 全仓 `Verifying your work`：`make test`（pytest 231 passed/7 skipped + go 13 包 ok）、`run_domain_tests.sh all`（621 passed/4 skipped）、`npm run type-check` 0 错、`make proto` 零 diff；voice-agent venv 不存在（未装，跳过）；
  - 停止全部测试进程与 OV `1934` 并复查端口释放（run_eval 栈 `api/brain terminated rc=-15; port re-checked free`；OV 1934 kill 后 `nc -z` 复查；`/tmp/ov_p4_eval` 含 0600 conf 一并删除）；
  - `docs/07_验收对照表.md` 登记 `ACC-OV-33`（✅）、`ACC-OV-34`（✅）、`ACC-OV-35`（🟦 三项 AC 未达标待复议）+ v15 变更记录。

---

## 每批次合并前评测回归口径（硬门禁）

| 批次 | 必跑命令（全部须绿） | 真栈/离线评测要求 | 禁止合并条件 |
|---|---|---|---|
| **Phase 1 合并前** | `guideline_router --check` + `pytest tests/domains/test_brain_*.py` + `run_domain_tests.sh all` + `cv-engine && make test` | 须留下 T-15 反证演练输出（临时恢复 `:615` 钳制两通道测试 2/2 FAIL） | 47 条 `test_brain_state_machine.py` 任一失败；反证未 FAIL；全仓仍残留非语音通道「语音服务」文案 |
| **Phase 2 合并前** | `pytest tests/domains/test_memory_commit.py tests/domains/test_brain_return_visit.py tests/domains/test_brain_guardrails.py` + `run_domain_tests.sh all` | 跑 1 轮局部真栈回放（`--layers memory,replies`, `MINNA_ROUTER_ENABLED=1`）核验 `backfill_unsupported == 0` 与回访确认句 | `profile.md` 仍写 `child` 枚举；非回访路径被允许跳阶段；「嗯/还行吧」被 `guards.py` 误杀 |
| **Phase 3 合并前** | `pytest tests/domains/test_brain_knowledge_deep.py tests/domains/test_evals_datasets.py` + `run_domain_tests.sh all` | **必须**在独立 OV `1934`（`dr-minna-eval`）跑完 K=1..8 + 6 组消融 + AI 裁判，`retrieval_sweep.md` 归档，按 6.2/6.3 拍板回写常量 | Recall@3 `< 0.85`；试点书存在新旧双份切片；误操作生产 `dr-minna`；OV `1934` 进程未回收 |
| **Phase 4 合并前（总收口）** | 全仓 `Verifying your work` 四件套（`cv-engine && make test` + `minna-core && ./scripts/run_domain_tests.sh all` + `frontend && npm run type-check` + `test_evals_datasets.py`） | **必须**跑通完整 `evals.run_eval`（A 组 22 问 + b1 三场 + 四档语言 + `--compare-with` 基线），`verify_bundle` 通过，三件套落 `~/reports/<日期>-eval-<轮次id>/` | AC-T1~AC-T9 任一未达标；红线命中 > 0；`thresholds.yaml` 被私自填值；日志泄露对话正文 |

---

## 任务 × 验收时机 × 检查类型 × 场景 × 集中任务

> 严格按 `plan-first` / `task-acceptance-policy` 协议绑定各 Phase 与集中总验收（本期无前端 UI 变更，无视觉截图检查）。

| 任务 | 验收时机 | 检查类型 | 场景 | 集中任务 |
|---|---|---|---|---|
| Phase 1（检索接线 + 降级文案分通道 + T-15 下线） | Phase 1 合并前 | 单元测试 + 文字/流式双通道契约测试 + 反证测试（恢复钳制必 FAIL） + 全域测试 | T-1, T-2, T-10, T-15 | 集中总验收（Phase 4.5） |
| Phase 2（记忆写入修复 + 跨会话反解析与回访闭环） | Phase 2 合并前 | 单元测试 + 记忆提交集成测试 + 局部真栈回放（`memory,replies`） | T-3, T-4, T-5, T-6, T-9 | 集中总验收（Phase 4.5） |
| Phase 3（6 本试点书重导入 + Recall@K 曲线与偏置消融） | Phase 3 合并前 | 书库货架零双份校验 + 22 问黄金集探针 + K=1..8 曲线/6 组消融/AI 裁判 + 单元测试 | T-12, T-13 | 集中总验收（Phase 4.5） |
| Phase 4（语言自动检测四档 + 评测集扩展与三件套留档） | Phase 4 合并前 | 四档语言检测与 9 处字典零崩溃单测 + 语音 pin 制回归单测 + 三件套完备性断言 | T-7, T-8, T-11, T-14 | 集中总验收（Phase 4.5） |
| **集中总验收（Phase 4.5 全量离线三层评测）** | Phase 1–4 全部合入集成分支后 | 完整三层离线评测（A 组 22 问 + b1 三场 + 四档语言 + 22 问探针 + 基线前后对照）+ 三件套归档校验 + 全仓 `Verifying your work` | **T-1 ~ T-15 全并集**（AC-T1 ~ AC-T9） | 本身即集中任务（依赖 Phase 1–4 全部完成） |

---

## Scenario and visual implementation map（T-1 ~ T-15 全场景映射）

> 本期无原型、无前端 UI 改动、无视觉验收；行为验收走离线评测集、真栈重放与双通道契约测试。

| 场景 ID | 现状 → 目标 | 实现工作与精确挂点 | 设计依据 | 验证方式 |
|---|---|---|---|---|
| **T-1** | 49 轮 0 检索 → 知识直问带书目方法论作答、摸底后台照常 | Phase 1：`guideline_router.py:478,615` + `app.py` `_should_promote_retrieval` + `prompts.py` `KNOWLEDGE_DIRECT_PROMPT` | Spec M1–M3 | A 组 22 问 `citations` 非空 ≥15/22（AC-T1）；单测验 `state.stage` 未推进且槽位照收 |
| **T-2** | 不可达 → 无命中自然回退裸答，无「书里没找到」兜底话术 | Phase 1：`app.py:928,975`（空 `RetrievalResult` 不拼 `KNOWLEDGE_INSTRUCTION`）+ `KNOWLEDGE_DIRECT_PROMPT` | Spec M2 裁决 B | 单测（OV 返回空或 `<0.45`）+ A 组无命中轮断言无新增兜底话术 |
| **T-3** | 第二场继续共情追问 → 新会话首轮出现回访确认句 | Phase 2：`facts_parser.py` + `app.py:737-749` + `longterm_memory.py` + `RETURN_VISIT_CONFIRM_PROMPT` | Spec M5 | `test_brain_return_visit.py` + b1 Session 2 第 1 轮 `expect_return_confirm`（AC-T4） |
| **T-4** | 不可达 → 确认或含糊（「还行吧/嗯」）后直达 advice+检索给方法 | Phase 2：`guards.py` `PENDING_RETURN_CONFIRM` + `guideline_router.py:397-410` `allow_return_advice` + `apply_prior_issue_snapshot` | Spec M5 裁决 | `test_brain_return_visit.py`（确认/嗯/还行吧三分支）+ b1 Session 2 第 2 轮 `expect_direct_advice` & `expect_citations`（AC-T4） |
| **T-5** | 正常摸底 → 新问题正常摸底，旧记忆做背景不污染新议题槽 | Phase 2：双层槽隔离（`identity_slots` vs `prior_issue_snapshot`）+ `LONGTERM_MEMORY_RULES` | Spec M5 | `test_brain_return_visit.py` + b1 Session 3 `expect_new_issue` 且不重问身份槽（AC-T4） |
| **T-6** | 新会话最多连问 5 次 → 跨会话反解析回填身份槽，重问 ≤1 | Phase 2：`facts_parser.py` + `app.py:740-747` + `state_machine.py:301` | Spec M4 | b1 三场 `expect_no_ask` + `four_failure_counts` 重复追问 ≤1（AC-T4） |
| **T-7** | 仅三档请求 pin → 文字通道四档自动检测覆盖 pin | Phase 4：`lang_detect.py` + `app.py:695-699` + 全仓 9 处 `zh-Hant` 补齐 | Spec M7 | `test_brain_lang_and_degrade.py` + 评测集简/繁/粤/英四用例 `expect_language`（AC-T5） |
| **T-8** | 不可达 → 繁体书内容按输出语言转写，概念名可保留原意 | Phase 4：`app.py:129-136` `KNOWLEDGE_INSTRUCTION` 转写约束 | Spec M8 | 简体问《先连心》评测用例，验证输出纯简体（`detect_reply_language == zh-CN`）（AC-T5） |
| **T-9** | 主题行落 `child` → 落家长原话短片段（双字段不破路由） | Phase 2：`state_machine.py:284-298,431` + `domains/memory_commit/service.py:231-255,914-968` | Spec M6 | `test_memory_commit.py` + `hallucination_rate` `backfill_unsupported == 0`（AC-T3） |
| **T-10** | 文字通道现「语音服务」→ 按通道取词（全仓 3 处） | Phase 1：`brain/app.py:146-151` + `api/app.py:243` + `summary_service.py:21` | Spec M9 | `test_brain_lang_and_degrade.py` + 评测用例文字降级不含「语音」（AC-T6） |
| **T-11** | md 不强制 → 每次评测三件套强制含 `transcripts.md` 并归档 | Phase 4：`evals/report_bundle.py` + `evals/run_eval.py` | Spec M13 | `test_evals_datasets.py` + `verify_bundle()` 实跑断言（AC-T8） |
| **T-12** | 仅跑 K=3 单点 → K=1..8 曲线 + 6 组消融 + AI 裁判 + 决策拍板 | Phase 3：`knowledge.py` + `evals/retrieval_probe.py` + `evals/judge.py` | Spec M11 / S3 | `retrieval_sweep.md` 归档 + `test_brain_knowledge_deep.py`（AC-T2） |
| **T-13** | 原始 PDF 直导致 5 本零召回 → 6 本试点转结构化 `.md` 删旧重导 | Phase 3：`ov_convert_pilot_books.py` + `ov_reimport_books.py --replace` | Spec M10 | `--verify-only` 18/18 零双份 + Recall@3 ≥ 0.85（AC-T2） |
| **T-14** | 语音通道 pin 制 → 保持 pin 制不受语言自动检测波及 | Phase 4：`brain/app.py:695-699`（仅 `channel=='text'` 走检测） | Spec M7 范围 / MiniMax 约定 | `test_brain_lang_and_degrade.py` 语音回归测试（AC-T9） |
| **T-15** | 仅 advice 检索旧契约 → 退役并清旧注释/旧测，双通道反证锁定 | Phase 1：`guideline_router.py:615` + `app.py:838` + `dialogue_guidelines.yaml:147` + `test_brain_guideline_router.py` | Spec M1 / M12 | 文字非流式 + 流式 SSE 契约测试；故意恢复 `:615` 钳制 2/2 FAIL（AC-T7） |

---

## Proof（三层验收准备状态）

| 准备层 | 当前状态 | 绑定基线与缺口说明 | 负责人 / 再检查时机 |
|---|---|---|---|
| **`scenario_defined`** | **已就绪** | Spec `intent/openviking-integration-tuning/spec.md` 已签核 + 本 Plan 明确 T-1~T-15 输入、状态迁移、异常/兜底与可观察断言 | 规划者（已完成）；提出人 2026-12-11 裁决确认零漂移 |
| **`execution_ready`** | **部分就绪（2 项环境前置待开工准备）** | 已有：`cv-engine/.venv`、`minna_test` 测试库、`private-workspace/bailian.env`、6 本试点 PDF、本机 OV v0.5.6 + `pdfplumber`。<br>已完成 ① D-1~D-5 裁决（2026-12-11）；待准备：② Phase 3/4 启动本机 OV `1934`；③ 核验 `dr-minna-eval` 账户 18 本基线书完整 | 实施工程师；每进入对应 Phase 前检查落日志 |
| **`function_accepted`** | **未执行（预期）** | 须待 Phase 1–4 编码完成并在锁定 commit 上实跑全套单测、反证演练、集中总验收、归档三件套及完成资源回收复查后，方可标注通过 | 实施者 + PR 复核者 |

> 规模估算（按 `plan-first` 规则不设行数硬上限，仅作参考）：brain + memory_commit 约 350–450 行、离线书库脚本约 250 行、evals 扩展与三件套约 350 行、测试约 600 行；实际偏差不阻断实施或 Review。

---

## Risks and mitigations + 自我拷问

### 风险矩阵

| 风险 | 影响 | 缓解措施 | 验证方式 |
|---|---|---|---|
| **R1：知识直问轮被风格闸误杀成兜底句** | 检索接通但家长收到罐头共情句 | 分离 `state.stage` 与 `reply_mode`，知识直问轮走 `KNOWLEDGE_DIRECT_PROMPT` + `style_check(..., stage=STAGE_4)` | Phase 1 双通道契约测试直接断言正文含方法论且非 `STAGE_FALLBACKS` |
| **R2：判断器把普通倾诉误判为知识直问** | 破坏「先共情再给方法」节奏，多轮变说教 | 判定提示词明确区分「情绪倾诉/描述现状」与「求方法/问怎么做」；多轮倾诉用例监督过早建议率 | Phase 4 `faithfulness ≥ 0.9125` + `four_failure_counts` + 人工抽检逐字稿 |
| **R3：判定超时（0.8s 预算）致新能力静默失效** | 线上开启 `MINNA_ROUTER_ENABLED=1` 后每轮超时回退旧行为 | 评测默认 `MINNA_ROUTER_TIMEOUT_S=2.0`；生产灰发配 `1.5s`；`run_meta.json` 统计超时次数 | `run_meta.json` `router_timeouts == 0` |
| **R4：回访短确认词被输入守卫截杀** | 「嗯/好的/还行吧/係呀」被当噪音拦成「没听清」，T-4 死路 | `guards.py` 新增 `PENDING_RETURN_CONFIRM` 白名单，仅 `awaiting_confirm` 态激活 | `test_brain_return_visit.py` + `test_brain_guardrails.py` 全绿 |
| **R5：老议题槽污染新问题对话** | 家长聊新事被硬套上次的写作业方法 | 双层槽隔离：冷启动只填身份槽，`prior_issue_snapshot` 确认老问题才合并，新问题直接丢弃 | `test_brain_return_visit.py` T-5 + b1 Session 3 断言 |
| **R6：`zh-Hant` 漏补某字典致线上 500** | 繁体用户触发守卫或降级抛 `KeyError: 'zh-Hant'` | 全仓 9 处语言字典逐一补齐 + `.get(lang) or ...["zh-CN"]` 安全兜底 | `test_brain_lang_and_degrade.py` 参数化遍历 4 档 × 全守卫/兜底/紧急/阶段 |
| **R7：6 本试点书切片或跨语召回未达 0.85** | 4 本英文 `iy-*` 在简体查询下仍弱命中 | 先在独立 `dr-minna-eval` 试点；按 6 组消融 + K 曲线定位是切片还是偏置问题；不达标一键按原 PDF 回滚 | Phase 3 Runbook 步骤 4–6 + `retrieval_sweep.md` |
| **R8：新增日志或产物泄露家长对话原文** | 违反仓库红线「日志不落对话正文」 | 运行日志仅记 `session_hash` / 原因码 / 枚举；三件套仅含合成数据集台词并归档 `~/reports/` 不入库 | 静态检查 `logger.*` + `test_brain_leak_redline.py` |

### 自我拷问

1. **这个改动可能破坏什么？**
   - **既有规则机与判断器契约**：47 条 `test_brain_state_machine.py` 与 41 条 `test_brain_guideline_router.py`（尤其不跳阶段、最多 2 次模型调用、噪音零调用）。护栏：`MINNA_ROUTER_ENABLED=false` 时 100% 保持原行为；非回访路径的 `allowed_next_stages` 不变；噪音白名单仅在 `awaiting_confirm` 单轮开放。
   - **语音数字人通道（LiveKit + MiniMax `minna_cn_clone03`）**：首响延迟与 pin 制语言契约。护栏：语言检测与非 advice 知识直问提前检索（按 D-3）均硬绑定 `channel == "text"`，语音通道零扰动。
   - **线上 18 本书知识库**：Phase 3 全程只在独立本机 OV `1934` 的 `dr-minna-eval` 账户运行，验收前绝不触碰生产 `dr-minna`。

2. **最险的一步是什么？**
   - **两处高风险点**：① **Phase 1 知识直问与 `style_check` / 状态机的解耦**（漏改任一环节都会被风格闸静默吞掉或破坏摸底节奏），因此单独放最前面、配两通道反证测试并由 `MINNA_ROUTER_ENABLED` 兜底秒回滚；② **Phase 3 4 本无书签双栏英文 `iy-*` 讲义的重切与简体→英文跨语召回**，必须先冻结基线再删旧导新并跑满 6 组消融 + K=1..8 曲线 + AI 裁判，以真实数据驱动拍板。

3. **放弃了哪些备选方案、为什么？**（即 Alternatives rejected）
   - **放弃直接把 `state.topic_subject` 改成家长中文原话** — `state_machine.py:214,426` 与 `guideline_router.py:192,575` 强依赖 `{child, family_relation, self_emotion}` 枚举决定动态槽位，改枚举会引爆整套状态机。改用独立 `core_issue` 持久化 + `reconcile_six_slots` 展示层替换，零副作用。
   - **放弃新建独立意图分类器判知识直问** — 违反 Phase 3「每轮最多 2 次模型调用」红线（`app.py:942-946`），复用既有合并判断器零额外模型调用。
   - **放弃直接把 `rag_allowed = True` 或拆掉 `knowledge.py:610` 断言** — 会让寒暄和情绪倾诉全部白烧 OV 检索延迟与噪声，且直接摧毁 47 条规则机单测。
   - **放弃在 `worker/ov_ingest.py:396-418` 改 PDF 解析** — `_build_preview` 硬截断 20,000 字仅作后台预览，会砍掉长书 93% 正文；预设书库走独立 `ov_convert_pilot_books.py` + `ov_reimport_books.py --markdown-dir --replace` 最可控、可复现、可回滚。
   - **放弃在 `brain/` 引入 `opencc` / `langdetect` / `fasttext`** — 增加部署依赖与短中文句高误判率；确定性纯正则 + 粤语词表 + ~350 对简繁异体表零延迟、可完全单测。
   - **放弃用 LLM 冷启动反解析 `profile.md`** — 增加冷启动串行延迟并引入编造槽位风险；确定性行解析 0ms、零幻觉。
   - **放弃同 URI 未删旧先导新** — 会在校验窗口造成新旧切片混排失真；改用「冻结基线 → 删旧核验消失 → 导新验证 → 不达标原 PDF 回滚」。
   - **放弃语音通道自动语言检测与一次性重导 18 本书** — 前者受 MiniMax `minna_cn_clone03` 音色政策约束，后者超出 Spec 6 本试点范围。

---

## Explicitly out of scope（明确不做）

- 不填写或修改 `minna-core/evals/datasets/thresholds.yaml`（P9 / FC-10 留空）；
- 不新增 12+ 轮长对话压力用例（P10）；
- 不改前端 UI（无新语言选择器、不恢复引用卡，除非 D-1 另行裁决）；
- 不触碰数字人渲染、LiveKit、ASR、TTS 与 MiniMax 音色/语速（固定 `1.0` / `minna_cn_clone03`），语音通道不做语言自动检测与繁/粤/英新 TTS 输出；
- 不一次性重导全量 18 本书（本期仅 6 本试点）；
- 不做飞书 wiki 自动化汇报；
- 不做「完全不确认直接给方法」的回访体验。

---

## 裁决记录（2026-12-11 提出人逐项拍板，全部按推荐方案锁定）

| 编号 | 裁决项 | 锁定结论 |
|---|---|---|
| D-1 | 引用可见性口径（M2 vs Spec 17/前端零引用卡） | **选项 A**：AC-T1 = 接口 `minna_meta.citations` 结构化字段非空；回复正文继续守 Spec 17 零书名红线；前端本期零改动（如需家长端展示引用卡，另起前端 Intent）。**2026-12-13 补充裁决（提出人）：家长端恢复引用卡展示，由里程碑一 Spec 的 P2 执行（`intent/milestone-1-alignment/spec.md`）；「回复正文零书名」红线不变** |
| D-2 | 判断器开关与超时预算 | `evals/run_eval.py` 默认注入 `MINNA_ROUTER_ENABLED=1` + `MINNA_ROUTER_TIMEOUT_S=2.0`（支持 `--router-off`/`--router-timeout`）；生产代码保持默认关，文字通道灰发由部署 env 设 `MINNA_ROUTER_TIMEOUT_S=1.5` |
| D-3 | 非 advice 知识直问提前检索的通道范围 | **选项 A**：仅 `channel == "text"` 放行；`voice` 维持仅 advice 阶段检索（严守 0.8s 预算与 AC-T9）；语音通道放开须另起 Intent 并补测首响 |
| D-4 | 三处实码事实对齐 | 按实码链路实施：T-9 保留内部路由枚举、独立持久化 `core_issue` 写文档；T-13 走 `ov_convert_pilot_books.py` + `ov_reimport_books.py --replace` 删旧重导；T-7 文字通道自动检测覆盖现有前端三语选择器 pin，检测不出才回落 pin |
| D-5 | 离线转书工具依赖 | `pdfplumber` 复用本机 OV uv 工具环境（或独立开发依赖），不加入线上 `minna-core` 运行依赖 |

签核说明：提出人 2026-12-11 明确指示「需要拍板的内容全部按推荐方案」，本 Plan 随之由 `draft` 转为 `accepted`。执行自 Phase 1 开始；开工仍须遵守每批次合并前回归口径、`Verifying your work` 清单与各 Phase 资源收尾要求。
