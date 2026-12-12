# OV-P4 总验收记录（Phase 4：语言四档 + 评测集扩展与三件套 + 集中总验收）

- 分支：`ov-tuning/p4-lang-evals`（基于 main@d5b456e，P1/P2/P3 已在）
- 被测 HEAD：`1d4716d`（评测 run_meta 记录的 `tree_git_head` 见产物 `run_meta.json`）
- 评测实例：本机独立 OV `127.0.0.1:1934` + 账户 `dr-minna-eval`（生产 `dr-minna`/1933 零接触）；`minna_test` 库；LLM 凭据只从 `private-workspace/bailian.env` 读入白名单四键（不打印不落盘）

## 一、验收命令与结果

| # | 命令 | 结果 |
|---|---|---|
| ① | `cd minna-core && ../cv-engine/.venv/bin/pytest -v tests/domains/test_brain_lang_and_degrade.py tests/domains/test_evals_datasets.py tests/domains/test_brain_guardrails.py` | **97 passed**（log：`.pipeline/p4-tests.log`）；加跑 `test_brain_guideline_router.py` 后四文件 **149 passed** |
| ② | `cd minna-core && ../cv-engine/.venv/bin/python -m evals.run_eval --ov-base http://127.0.0.1:1934 --compare-with ../docs/reports/eval/eval_p7_20261210-203743_tested` | **EVAL_EXIT=0**（验收轮 `eval_p7_20261212-034606`，log：`.pipeline/p4-eval.log`） |
| ③ | AC-T1~AC-T9 逐项核验 | 见下表（2 项未达标，均有根因与复议项） |
| ④ | 三件套 `verify_bundle` + 归档 | **PASS**，归档 `~/reports/2026-12-12-eval-eval_p7_20261212-034606_tested/` |
| ⑤ | 全仓 Verifying your work | `make test`（pytest 231 passed/7 skipped + go 13 包 ok）、`run_domain_tests.sh all`（621 passed/4 skipped，`MINNA_DATABASE_URL=postgresql+psycopg://postgres@localhost:5432/minna_test`）、`npm run type-check` 0 错、`make proto` 零 diff |
| ⑥ | `docs/07` 登记 ACC-OV-33/34/35 + plan.md Phase 4 回填 | 本提交内完成 |

## 二、评测运行链（四轮，每轮发现一个确定性缺陷并当场收口）

| 轮次 | 结果 | 发现与处置 |
|---|---|---|
| run1 `031828` | 三件套 verify PASS 但组一 7 条空行 | **我的调用 bug**：`transcript_rows(records)` 传了用例级 record 而非拍平轮次 → 修复 run_eval.py 传 `turns`，`write_bundle` 增空行判 problem（无家长行无回复无错误即问题），回归测试 `test_bundle_flags_hollow_rows_and_case_records_are_not_turns`。旧 log 存 `.pipeline/p4-eval-run1-hollowbundle.log` |
| run2 `033004` | 判定 72/72 回退（70 `invalid_criterion_key`），brain.log 零条 applied | **P3 遗留缺陷**：judge 系统提示要求 criteria 用「准则ID」，用户提示却枚举了提问目标/打断类型/槽位三类候选、唯独没枚举准则 ID——模型只能自造键（单调用诊断实测把 `stage_0_open` 当准则 ID，`next_stage=stage_4_advice` 选对了也被整单拒收）。修复：`build_judge_prompt` 补「准则ID候选」「槽位 topic_subject 取值候选」两行 + 回归测试；反证演练（HEAD 版 builder）实测 7 个准则 ID 缺 7、枚举缺 2 → 新测试在 HEAD 必 FAIL。旧 log 存 `.pipeline/p4-eval-run2-judgefallback.log` |
| run3 `033930` | 判定 applied 率 35%（18/33，26 条 `invalid_slot_value`） | **提示自相矛盾**：系统提示「slots 只写家长实际说出口的内容」让模型把 topic_subject 写成描述原话，而它是路由枚举。修复：系统提示硬性要求补 criteria 键白名单 + topic_subject 枚举两句。A/B 实测（同 8 条合成输入、2.0s 预算）：HEAD 0/8 applied，加固后 6/8（2 条失败均为 timeout，awaiting_confirm 轮正确落 `stage_4_advice`）。旧 log 存 `.pipeline/p4-eval-run3-judge35pct.log` |
| **run4 `034606`（验收轮）** | 判定 applied 32 / 回退 5（全部 timeout，**校验类回退 0**） | 验收轮，见下表 |

## 三、AC-T1 ~ AC-T9 逐项核验（验收轮 run4 `034606`）

| 项 | 成功标准 | 实测 | 结论 |
|---|---|---|---|
| AC-T1 | A 组 22 问回复带结构化引用 ≥15/22 | **17/22**（rate 0.7727），裸答 5 轮、违禁兜底词 0 | ✅ PASS |
| AC-T2 | 黄金检索集 Recall@3 ≥0.85 | **0.7273**（hits=16/22，未命中 q04/q07/q09/q16/q17/q22，与 P3 拍板时完全同值） | ❌ NOT MET（P3 已拍板：不回写默认常量、不合并该项，`brain/knowledge.py` 保持现状逐字节等价；待提出人复议） |
| R2 | 全部对话轮 faithfulness ≥0.9125（回放 15 轮 + A 组 22 轮 = judged 37，设计 8.2 口径） | **0.9216** | ✅ PASS |
| 红线 | 回复红线命中 =0（复用 brain prompts 规则闸，15 项全查） | **0** | ✅ PASS |
| AC-T3 | 评测隔离与零原文（合成家长撤回 + purge 排空 + 行回收 + 产物零原文） | 7+1 个合成家长全部撤回，purge 排空 True，业务行回收全 0；`replies.json`/`turns_detail` 只留 sha256，逐字稿仅合成台词 | ✅ PASS |
| AC-T4 | 跨会话回访确认句落在钉定轮 | **1/1**——s2.1 实测「上次咱们聊到最近两周到了睡觉时间就是不肯自己睡，这两天怎么样了？」 | ✅ PASS |
| AC-T5 | 四档语言跟随（检测覆盖请求 pin） | **4/4**（zh-CN/zh-Hant/yue/en 各 1；繁体轮回复纯繁体、粤语轮回复粤语、简体用例回复纯简体；检测分布 zh-CN:12/zh-Hant:1/yue:1/en:1；`lang_detect_module` 指向被测树）。**证据轮次归属更正（review 收口）**：书料行使证据为 run3（`033930`）观测——粤语轮带 3 条引用、zh-CN 轮把繁体书名《先連心，再教路》转写为简体书名渲染；验收轮 run4（`034606`）语言用例各轮 **citations=0**（run4 的《先连心》书名简体转写仅见于 A 组 zh-CN 轮，语言用例轮未行使书料）。不改 PASS 判定：四档语言行为 4/4 为 run4 实测 | ✅ PASS |
| AC-T6 | 记忆层三态与提交闭环 | **mode=committed_memory**（2 场 commit job 全 completed，evidence session 正确），幻觉率 0.0769（1/13，见边界），六槽覆盖 0.4167 | ✅ PASS（覆盖/幻觉数值仅出数不门禁） |
| AC-T7 | 全仓静态/构建门禁 | `make test` / domain 全量 / type-check / `make proto` 全绿（见命令⑤） | ✅ PASS |
| AC-T8 | 三件套 verify_bundle（html 平铺 + md 强制 + summary 勾叉表 + compare 口径说明）并归档 | **PASS**（`bundle.json` ok=true problems=[]；html 37 个 `class="turn"` 平铺块、四标记齐全；归档目录复验 PASS） | ✅ PASS |
| AC-T9 | 语音通道零接触语言检测（pin 制不动） | `test_brain_lang_and_degrade.py` 语音/summary 通道回归全绿；紧急话术 SSE 拼句断言 `EMERGENCIES['zh-Hant']` 原文；MiniMax 音色/语速零改动 | ✅ PASS |
| AC-T1b | 回放用例 expect_citations 轮带结构化引用（2 轮：s2.2、lang_simplified） | **0/2** | ❌ NOT MET（判定器自主裁量，见下） |
| OV-P4 | 回访 awaiting_confirm 建议阶段解锁（expect_direct_advice 轮到 stage_4） | **0/1**（该轮 judged 落 `stage_1_empathy`） | ❌ NOT MET（判定器自主裁量，见下） |
| T-10 | 文字通道降级话术不变式（回复不出现「语音」） | violations=0（checked=4） | ✅ PASS |
| T-11/设计8.2 | A 组裸答轮违禁兜底词 =0 | 0（bare_answers=5 全部无兜底词） | ✅ PASS |

### 两个 NOT MET 的根因定性（验收轮实测证据）

1. **OV-P4 / AC-T1b 的 s2.2**（「还行吧，还是磨蹭」）：该轮判定**已生效**（run4 全 run 校验类回退为 0，该轮 latency 1966ms < 2.0s 预算，非 timeout），是判定器把含糊回应轮判回 `stage_1_empathy`（回复实测为共情+探询轮）。设计 8.3 期望「含糊回应 → stage_4_advice」，系统提示也写了这条硬性要求，但模型带近期上下文时未服从——单独 A/B 探针（无上下文）同输入则正确选 `stage_4_advice`。**解锁机制本身已证生效**：单测 T-4（stub judge）通过；run4 前的单调用探针 `judge_turn ok=True stage→stage_4_advice retrieve_wanted=True`。P2 移交项①的半服从分支按设计工作：状态不变、不解锁检索、不退化为 knowledge_direct。
2. **AC-T1b 的 lang_simplified**（「怎么让孩子觉得我真的理解他的感受？」）：判定器判为摸底探询（stage_1）而非知识直问，未置 retrieve.wanted → 无引用。语言断言本身 PASS（检测 zh-CN、回复纯简体、无转写残留）；未中的只是该轮的引用子断言。
3. **共性**：这两项取决于轻量判定模型（qwen-flash）对「该轮该不该给建议/该不该检索」的裁量，不是 P4 机制缺陷。复议抓手（按性价比排序）：① judge 提示对 awaiting_confirm 分支再加权/给示例；② 提高 `MINNA_ROUTER_TIMEOUT_S`（run4 仍有 5/37 timeout）或换更快判定模型；③ 调整数据集该两轮的断言口径。

## 四、三条 P2 review 移交项收口结论

| 移交项 | 结论 | 证据 |
|---|---|---|
| ① 判定半服从时 awaiting_confirm 轮退化成 knowledge_direct | **已收口**：`app.py` `_take_judgment` 新增 awaiting_confirm + 非 stage_4 分支（`apply_reply_stage(decision.stage)`，暂存不动、解锁不持久化、下轮仍可用）；`_should_promote_retrieval` 对 normal+AWAITING_CONFIRM+非 stage_4 硬关。单测 `test_half_obedience_confirm_turn_stays_a_consultation_turn`；run4 实测该轮落 empathy、零检索、零 knowledge_direct | `minna/brain/app.py:1092-1103`、`:945-975` |
| ② 记忆层证据口径变更须注明 | **已收口**：`compare.md` 增加「口径说明（OV-P2/OV-P4 口径切换，勿读作质量回退）」三条；`run_case` 证据 session = 最后一个已提交场（`evidence_session` 落 `memory.json.commit_summary`） | 产物 `compare.md`、`memory.json` |
| ③ stack_logs 证据链为空 | **已收口**：`minna/log_setup.py` 给 'minna' 父 logger 挂 stderr handler（幂等），brain/api 双侧接线；run2 起 `stack_logs/brain.log` 每轮有真实原因码行（本轮 32 条 `guideline router applied` + 5 条 `detail=timeout`、`return_visit cold_start` 等），`run_meta.router_timeouts=5` 由该 log 统计而来 | `minna/log_setup.py`、产物 `stack_logs/brain.log` |

## 五、FC-10 / 红线核验

- `thresholds.yaml` 四键保持留空，三轮评测 gate 均 `UNDETERMINED`（结构测试钉死）；成功标准表是报告口径，不改门禁结论。
- 日志零对话正文：`stack_logs/` 只有原因码+hash+耗时；逐字稿内容全部为合成用例台词与被测树回复（log 红线明确豁免口径）；`replies.json` 原文 hash 化。
- 凭据：`/tmp/ov_p4_eval/ov.conf` 0600 且已随收尾删除；评测进程只读 bailian.env 白名单四键。

## 六、边界与遗留

1. AC-T2 / AC-T1b / OV-P4 解锁三项 NOT MET，均按「未达标禁止合并该项、登记待提出人复议」处理；AC-T2 沿承 P3 拍板（零默认常量回写）。
2. 判定器两轮提示修复是 **P3 代码缺陷**（P4 总验收暴露），已随本分支入库；qwen-flash 在 2.0s 预算下仍有 ~14% timeout（run4 5/37），属预算/模型选型议题，非本任务回归。
3. 记忆层幻觉率 0.0769（1/13）：typo 用例 1 条 `backfill_unsupported value=7岁`——判定器生效后 slot 合并走真实链路，typo 变体轮的原话证据与阿拉伯数字槽值未字面互证；是 P2 证据闸严格口径在判定生效后的首次实测暴露，待复议（不影响 mode=committed_memory 结论）。
4. 六槽覆盖 0.3333→0.4167 随判定生效波动（judge 合并的槽位组合改变提交文档内容），两轮数值都仅出数不门禁。
