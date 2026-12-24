# F19 · 试点门禁与时区（D-F19-2 UTC+8 锚点 / D-F19-3 真日历校验 / D-F19-4 PUT 部分更新 / N1 引擎门 / N3 人数上限锁）

## 一句话效果

试点学校的门现在改不错（运营 PUT 只更新传了的字段，暂停和窗口不会再被误抹）、判不偏（起止日按学校所在的 UTC+8 日历日判，凌晨时段不再「昨天=今天」）、假日期进不来（2 月 30 日回业务错误码而不是 500）；引擎通道和家长通道走同一张门、同一个 403 形状；人数上限在并发注册下也只放一人、被拒的不烧邀请码。

## 改前

- **D-F19-4（整文档替换）**：`PilotConfigUpdate` 把缺省 `paused=False`，PUT 无条件覆盖四列——暂停中的学校只传 `{"member_cap":120}` → **paused 被抹成 False、窗口也被清 NULL**（实测比审计记载更宽：不止解暂停，连门一起关掉）。
- **D-F19-3（假日期 500）**：日期只做正则形状检查，`2026-02-30`、`2026-13-01`、`2026-02-29`（2026 非闰年）放行到 DATE 列，驱动层爆 500，无业务错误码。
- **D-F19-2（UTC 锚点）**：门用 `utcnow().date()` 判「今天」——试点学校都在 UTC+8，UTC 16:00–24:00 之间学校的「今天」已是次日：窗口结束=学校昨天的学校被误判未过期，钉钟复现 **admit 200 误放行**。
- **N1（引擎旁门）**：暂停学校家长门 403 `PILOT_PAUSED`，但引擎通道 `/internal/sessions/admit` 返回 **200 ready** 并留下 1 行 chat_sessions——ops 暂停关不住引擎这扇门。
- **N3（并发超员）**：注册人数上限是事务内「先数后插」无锁——cap=1 两路并发（栅栏卡在都数完之后）→ `[200, 200]`，库里 2 个家长超员，两张邀请码 used 各 1/1（名额照烧）。

改前卡（BASE=76930f6 真实运行采集，`_day4-evidence/capture.py`，独立库 `minna_base4_evidence`@0013）：

![D-F19-2 改前：UTC 锚点把学校「今天」判成昨天，200 误放行](before/D-F19-2_pilot_today_anchored_utc8.png)

![D-F19-3 改前：2 月 30 日爆 500 无业务错误码](before/D-F19-3_impossible_date_422.png)

![D-F19-4 改前：PUT 只传 cap，paused 和窗口一起被抹](before/D-F19-4_pilot_put_is_partial_update.png)

![N1 改前：暂停学校引擎门 200 放行并留会话行](before/N1_engine_admit_respects_pilot_gate.png)

![N3 改前：并发注册双双放行、超员且烧码](before/N3_member_cap_advisory_lock.png)

## 改后

- **D-F19-4**：Pydantic `model_fields_set` 区分「没传」与「传了」——缺省键一律保留现值；日期**成对**传 null=清窗（门关），单边 null 仍 422 `PILOT_WINDOW_REQUIRED`（成对口径）；`"paused": null` 仍 422；校验（形状/成对/先后/cap≥1）对着合并后的有效值跑；运营前端本就总传四键，全量替换语义不变。
- **D-F19-3**：形状检查后追加 `date.fromisoformat` 真日历解析——不可能日期一律 422 `INVALID_PILOT_DATE` 且**什么都不写**；真闰日 `2028-02-29` 照常接受。
- **D-F19-2（RT3）**：新增 `_pilot_today() = (utcnow() + 8h).date()`，家长 admit、引擎 admit、队列晋升三处默认锚点同换——判定日固定按学校 +08 日历日（不加列、多时区留将来）；实测钉钟 2026-06-15 20:30 UTC：同窗口改前 200 误放行 → 改后 403 `PILOT_ENDED`、`_pilot_today()=2026-06-16`；对照窗口含学校今天则两边都 200（C-4 含结束日语义未变）。顺手把三处时区飘的测试夹具改锚到生产自己的日期源（N4 修复，见下）。
- **N1**：引擎 admit 处理器顶部加同一张试点门（`pilot_admission_error`），403 形状与家长门逐字一致（`{"code": PILOT_PAUSED/PILOT_ENDED/PILOT_NOT_STARTED}`），位于幂等重-admit 检查之前——ops 暂停期间引擎起不了新会话（0 行 chat_sessions），进行中的会话照旧不中断。
- **N3**：兑换事务的互斥首语句加 `pg_advisory_xact_lock(hashtext('member_cap:{school_id}'))`，锁序=锁→数人数→插入——并发两路只放一人；被拒事务整体回滚：家长 1 人、被拒那张码 used 0/1（名额不烧）。

改后卡（本分支 b7fd106 同一套场景真实运行，库 `minna_evidence`@0014）：

![D-F19-2 改后：+08 锚点 403 拦下、锚点=2026-06-16](after/D-F19-2_pilot_today_anchored_utc8.png)

![D-F19-3 改后：422 INVALID_PILOT_DATE、窗口未写](after/D-F19-3_impossible_date_422.png)

![D-F19-4 改后：缺省键保留，paused/窗口原样、cap 更新](after/D-F19-4_pilot_put_is_partial_update.png)

![N1 改后：引擎门同形 403、0 行会话](after/N1_engine_admit_respects_pilot_gate.png)

![N3 改后：[200, 403] 一人入选、被拒码 0/1](after/N3_member_cap_advisory_lock.png)

## 怎么验证的

**本批新增测试**（层：minna-core 域单测，真库 `minna_test`；全部先红后绿，特性化例除外）：

| 缺陷 | 测试 | RED 证据 |
|---|---|---|
| D-F19-4 | `test_partial_put_does_not_clear_paused`、`test_partial_put_keeps_window_when_dates_omitted`（含 lone-null 422 钉）+ 对照 `test_put_still_supports_full_replace`；评审跟进补 `test_partial_put_keeps_cap_when_omitted` | 2 failed（omitted paused 落 False、omitted dates 清窗） |
| D-F19-3 + C-4 | `test_pilot_config_rejects_impossible_dates`（3 参数）+ `test_pilot_config_accepts_leap_day`（对照）+ 边界三例（末日放行/次日拦/首日放行，两例走真实 admit 路由） | 3 failed（psycopg DatetimeFieldOverflow 500 复现）；边界三例特性化绿（固定窗 2030 / 单元缝注入，零墙钟依赖） |
| D-F19-2 | `test_pilot_gate_uses_school_timezone`（钉 `utcnow` 在 UTC/+08 日期分叉时刻；镜像窗+注入旧判据对照） | 两阶段红：无 `_pilot_today` 属性 → 加了但门还用裸 UTC → 200==403 复现缺陷本身 |
| N4（夹具修复，随本缺陷顺带） | 三个日期飘测试改锚 `safety._pilot_today()` / survey `_utc_today()`（生产自己的日期源） | 修复前实跑 live red（`test_expired_window_blocks_new_admits`、`test_issue_code_outside_window_403` 在飘窗内 200==403） |
| N1 | `test_engine_admit_respects_pilot_gate`（同测试内对照家长门 403） | 1 failed（引擎 200 ready vs 家长 403） |
| N3 | `TestMemberCapConcurrency::test_member_cap_concurrent_registrations_yield_one`（栅栏缝，确定性不靠概率；断言 1 家长/403 码文/配额 [0,1]/双码仍 active） | 1 failed（`[200, 200] == [200, 403]`，确定性红） |

**变异检查**（每条：故意改坏→红→复原→绿）：

- D-F19-4：handler 恢复无条件整文档 UPDATE → 恰两个部分更新例红（全量替换对照绿=变异保持原行为，正确）。
- D-F19-3：删 `fromisoformat` 校验恢复形状-only → 恰 3 个不可能日期例红（闰日对照绿）。
- D-F19-2：`_pilot_today` 改回 `utcnow().date()` → 锚点断言红（06-15 ≠ 06-16）。
- N1：注释掉引擎门 → 引擎例红（200 复发）。
- N3：advisory 锁替换为 no-op → 栅栏例确定性红（两线程都到栅栏）。

**真实运行对比**（`_day4-evidence/`）：改前=76930f6、改后=b7fd106，13 键改后观测值与对应测试断言逐条核对 13/13 一致；`D-F19-2` 卡的钉钟时刻、`N3` 卡的双缝栅栏与测试同缝（改后缝 `_count_school_parents`，改前缝 `redeem_invite` 后），不靠概率不读墙钟。

**N4 红利**：修复前全量套件固定飘红 2 例（试点过期窗/survey 发码窗，UTC 晨间时段 200==403），Task 7 之后全量 0 failed——这 2 例连同本批 5 个生产缺陷的证据都在 `_day4-evidence` 卡上。

**回归**（12-24 全量闸门 + 清单重跑，本收尾任务实测）：

- 全量闸门（`./scripts/ci.sh --full`）：**exit 0，ALL GREEN，0 failed**（同上表）。
- 清单 F19 三条「已覆盖」用例聚焦重跑：`test_paused_school_cannot_start_new_conversation`、`test_queue_promotion_respects_pilot_gate`、`test_member_cap_blocks_registration_at_ceiling` 均 PASS——连同 F18 两条、F12 t05 系列三条共 **8 例一次跑绿（`8 passed, 86 deselected in 1.73s`）**。

## 提交号

`7075552`（D-F19-4 部分更新）、`37b9a7b`（D-F19-3 真日历 + C-4 边界钉）、`d3da048`（D-F19-2 UTC+8 + N4 夹具修复）、`429607b`（N1 引擎门 + N3 advisory 锁）；规格与证据共用 `b7fd106`、`3cc6afe`

## 没做的已知问题

- **KI-23**：survey 报名窗门仍按裸 UTC 判「今天」（pilot 门已改 +08）——UTC 16:00–24:00 两道门相差一个校历日；对齐 Friday D-PRE 一起做，避免两次动同一段。
- **KI-28（审计 N2）**：队列晋升复过试点门时 owner 行查不到则整道门被跳过、队列头直接晋升；修法方向=查不到保守不晋升，需先定口径。
- **KI-35**：引擎幂等重-admit 在暂停期现在同样 403（与家长面同形状，parent-parity 有意为之）——外部 hook 对 403 的重试策略未约定，随合并报告向 Leader 标注；属契约注记非缺陷。
- **真机待验（人工验收 ACC-M9-03）**：试点窗外/暂停期的真机准入拦截 + 外部 hook 403 行为（自动化半边已由 AC-SA-07 锁定），留真机不冒充。
