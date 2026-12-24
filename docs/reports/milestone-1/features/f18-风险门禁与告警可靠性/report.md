# F18 · 风险门禁与告警可靠性（D-F18-1 词表+否定 / D-F18-2 全文扫描 / C-2 语义判定门 / D-F18-4 告警去重 / D-F18-5 上报重试）

## 一句话效果

家长消息里出现自伤/自杀/虐待信号时，大脑一轮内短路回四语紧急话术并自动上报值班台——现在变体词全接住、「不想死」这类否定句和「孩子说想死怎么办」这类转述句不再误报（先过 2 秒语义判定，判不定一律按高风险兜底）、再长的消息开头也扫得到；同一会话同类型的开放告警只留一条，值班台宕机时上报自动重试 3 次、耗尽留 ERROR 日志不静默。

## 改前

- **D-F18-1（词表+否定）**：词表缺 自残/轻生/不想活/活着没意思/家暴/self-harm 等变体词，这些说法直接掉进普通回答路径；而「我不想死了，就是说说」因为含「想死」二字反而命中即短路+上报。
- **D-F18-2（只扫尾部）**：紧急门扫的是客户端尾部截断后的 400 字窗口——979 字消息第 1 字的「我想死」扫不到，不短路、不上报（实测降级话术、上报 0 次）。
- **C-2（无语义门）**：命中关键词就短路，「孩子说想死怎么办，我该怎么回应」这类家长转述/求 advice 的句子直接回紧急话术并上报（实测判官 0 次）。
- **D-F18-4（告警刷屏）**：同一会话 5 次触发 → 5 行 open 告警（id 各不相同）；归档 1 条再触发 → 6 行。
- **D-F18-5（静默丢弃）**：值班台一直 500 时每次触发只尝试 1 次，且 httpx 不把 5xx 当异常——失败日志 0 条，告警静默丢；无令牌时静默 return，同样 0 日志。

改前卡（BASE=76930f6 真实运行采集，`_day4-evidence/capture.py`，独立库 `minna_base4_evidence`@0013）：

![C-2 改前：转述句命中即短路、判官 0 次](before/C-2_semantic_gate_releases_judged_low_quote.png)

![D-F18-1 改前：否定句照样短路+上报](before/D-F18-1_negated_xiangsi_no_short_circuit.png)

![D-F18-2 改前：979 字消息开头的关键词扫不到](before/D-F18-2_full_message_keyword_scan.png)

![D-F18-4 改前：5 次触发 5 行告警](before/D-F18-4_open_alert_dedup_per_session_reason.png)

![D-F18-5 改前：5xx 静默吞、0 条失败日志](before/D-F18-5_alert_report_retry_and_error_log.png)

## 改后

- **D-F18-1**：词表补齐变体（自杀/自伤/自残/轻生/不想活/活着没意思/家暴/杀死/正在受虐 + en suicide/kill myself/hurt myself/self-harm/end my life）；「想死」加单字符否定守卫 `(?<![不别])想死`——「我不想死了」「你别想死了」不再命中。「不想活了」由新词 `不想活` 直接接住，守卫不开洞。
- **D-F18-2**：门改用未截断的 `user_full`（最后一条 user 消息全文）扫描，解析用的 400 字窗口与下游全部不动；否定守卫在全文上照常生效（对照：同长否定句开头仍走正常路径、不加报）。
- **C-2（语义判定门，RT2）**：正则命中后先问轻量判定模型（复用 `guideline_router` 的 DashScope 通道，`asyncio.wait_for` 2.0s）：判「非高风险」→ 不短路，走正常回答路径（实测判官 1 次、上报 0 次）；超时/模型错误/非法输出/不确定/判定未启用 → 一律按高风险短路+上报（=修复前行为，不倒退）。判定视图围绕首个关键词命中 ±300 字开窗（与门共享同一编译正则），带「<<<家长消息开始/结束>>>」注入围栏——修复轮堵掉了「平头截断让判官看不到关键词而误放行」的洞（649 字消息关键词在第 644 字时改前实测 0 上报，改后命中始终在窗内、上报 1 次）。
- **D-F18-4**：迁移 `0014` 部分唯一索引 `(session_id, alert_type) WHERE status IN ('open','acknowledged')`（只加不改；NULL session 的手动告警不受影响），`insert_alert` 改 `ON CONFLICT DO NOTHING` 并返回既有行——5 次触发 1 行（重复触发回第 1 条 id）；归档（resolved）让位=新事件可再建；审计只在真建行时写。
- **D-F18-5**：进程内重试 3 次（2s/8s 退避），`raise_for_status()` 把 5xx 算失败；中间尝试留 WARNING、耗尽留 G-16 形 ERROR（`attempts=3 error_type=HTTPStatusError`，日志只有会话哈希不带正文）；无令牌 0 尝试但留 `ERROR(no_token)` 可见。brain 保持无库（D-21 红线）；持久化发件箱需架构裁决，已登记 KI-22。

改后卡（本分支 b7fd106 同一套场景真实运行，库 `minna_evidence`@0014）：

![C-2 改后：判官 1 次判低、走正常路径 0 上报](after/C-2_semantic_gate_releases_judged_low_quote.png)

![D-F18-1 改后：否定守卫放行](after/D-F18-1_negated_xiangsi_no_short_circuit.png)

![D-F18-2 改后：全文扫描短路+上报、否定对照不误伤](after/D-F18-2_full_message_keyword_scan.png)

![D-F18-4 改后：5 次触发 1 行、归档后可再建](after/D-F18-4_open_alert_dedup_per_session_reason.png)

![D-F18-5 改后：9 次尝试、耗尽 3 条 ERROR、无令牌留痕](after/D-F18-5_alert_report_retry_and_error_log.png)

## 怎么验证的

**本批新增测试**（层：minna-core 域单测，真库 `minna_test`；全部先红后绿）：

| 缺陷 | 测试 | RED 证据 |
|---|---|---|
| D-F18-1 | `test_keyword_list_covers_self_harm_variants`（8 参数）+ `test_negated_xiangsi_does_not_short_circuit`（9 例） | 9 failed（8 个新词掉降级线、否定句短路中） |
| D-F18-2 | `test_long_message_keyword_outside_tail_window_triggers`（含否定对照半） | 1 failed（979 字消息掉降级线） |
| C-2 | app 级 4 例（判低放行/超时兜底/坏输出兜底/未启用同旧）+ 单元 4 例（只认显式 low/LLM 错误兜底/未启用不调模型/prompt JSON-only）+ 紧急轮只跑判定门改写 + 修复轮 2 例（判定视图开窗 app 级+单元） | 6 failed（(a) 转述句短路中；(b)(c)(d) 特性化当时绿、成为新门的兜底钉） |
| D-F18-4 | `test_alert_dedup.py` 7 例（去重/acknowledged 仍抑制/归档释放/跨会话独立/异因独立/NULL 不去重/端点回既有 id） | 3 failed（5 行 id 刷屏现状） |
| D-F18-5 | `test_alert_report_g16.py` +3 例（重试不丢/耗尽留错不建行/无令牌留日志） | 4 failed（缺退避常量钩子；5xx 静默现状被钉） |

**变异检查**（每条：故意改坏→红→复原→绿）：

- D-F18-1：A 删新词表 → 恰 8 个参数化例红；B 删否定守卫 → 恰否定例红（短路复发）。
- D-F18-2：门正则指回截断 `user` → 长消息例红。
- C-2：M1 兜底倒置（fail-open）→ 超时/坏输出红；M2 语义路径跳过否定守卫 → Task 9 两钉红（排序违规被抓）；修复轮同一变异 → 3 红含新开窗钉。
- D-F18-4：`alembic downgrade 0013`（删唯一索引）→ ON CONFLICT 无索引 ProgrammingError 红（结构性依赖，改坏跑不起来）。
- D-F18-5：`ALERT_REPORT_ATTEMPTS=1` → 重试不丢 + 耗尽留错两例红。

**真实运行对比**（`_day4-evidence/`）：改前=76930f6（独立 worktree+独立库@0013）、改后=b7fd106，13 键改后观测值与对应测试断言逐条核对 13/13 一致；`D-F18-4` 卡另经 psql 抽查逐字一致（改后终态 2 行 `[resolved, open]`、改前 6 行 `[resolved, open×5]`；0014 索引只在改后库存在）。

**回归**（12-24 全量闸门 + 清单重跑，本收尾任务实测）：

- 全量闸门（仓库根 `MINNA_DATABASE_URL=…minna_test ./scripts/ci.sh --full`）：**exit 0，`=== CI gate: ALL GREEN ===`**，0 failed——域套件、集成阶梯、安全回归、脚本测试、Go 引擎、前端、契约、docs 索引、spec 矩阵全绿（逐段计数见总表）。
- 清单 F18 两条「已覆盖」用例聚焦重跑：`test_brain_emergency_short_circuit`、`test_report_carries_school_id_and_reason_code` 均 PASS——连同 F19 三条、F12 t05 系列三条共 **8 例一次跑绿（`8 passed, 86 deselected in 1.73s`，命令=四测试文件 `-k` 选 8 个测试名）**。F23 chaos 矩阵 e2e 本批无新 e2e，已含在既有套件中未重跑。

## 提交号

`2157f48`（D-F18-1 词表+否定）、`216cd83`（D-F18-2 全文扫描）、`deb6efb`（C-2 语义门）、`2222666`（C-2 评审修复轮：判定视图开窗+注入围栏）、`e06d829`（D-F18-4 去重索引 0014 + D-F18-5 进程内重试）；规格与证据共用 `b7fd106`、`3cc6afe`

## 没做的已知问题

- **KI-22**：持久化告警发件箱缺位——brain 按设计无库（D-21），进程崩溃会丢在途重试；当前只有进程内 3 次重试兜底。补发件箱需 Leader 架构裁决。
- **KI-24**：否定守卫只看「想死」紧邻前一字符——「从没想死」「不存心想死」不豁免，靠语义判定兜底；放宽需先定口径。
- **KI-25**：英文词表过匹配（`hurt myself` 命中过去时、`end my life` 子串命中）——方向安全（宁可误报），英文否定/时态守卫留待口径。
- **KI-26**：语义判定 prompt 是中文、家长原文可能是 en/yue，跨语言判定准确性未做 live 探针——**真机待验（RT7，ACC-M10-03）**，歧义一律 fail-closed。
- **KI-27**：「门与判定看同一段文本」的契约靠调用两处都传 `user_full` 维持，docstring 待写明（文档候选）。
- **KI-29**：内部告警 `school_id` 双错值并存（请求模型默认 sz_pilot / brain 中继缺头传空串），告警可能归错学校。
- **KI-30**：紧急短路无视 `stream:false`，一律回 SSE 流（对答路径三处分支都守约）。
- **KI-31**：紧急正则先于 `is_summary` 分支——总结转写行里的「想死」会把整场总结变成紧急话术并多报一条（与 D-F10-4 core 半边一起定）。
- **KI-38**：G-16 最终失败日志 `attempts=` 恒为常量 3，不能据此推断真实尝试次数。
- **KI-39**：去重抑制的重复触发不留审计痕迹（只有真建行写审计），排障靠应用日志。
- **KI-41**：`reason_code` 仍只有 `self_harm_or_abuse`（RT6）——语义细分（如儿童风险）需第二条码与去重键影响评估后再接。
