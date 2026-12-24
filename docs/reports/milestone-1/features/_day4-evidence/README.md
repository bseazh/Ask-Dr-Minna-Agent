# Day-4 改前 / 改后证据（F18 风险门禁 / F19 试点门禁 / F12 账本守卫 + C-1/C-2/N1/N3，真实运行）

十三个场景键（`C-2` `D-F18-1` `D-F18-2` `D-F18-4` `D-F18-5` `D-F19-2` `D-F19-3`
`D-F19-4` `N1` `N3` `D-F12-3` `D-F12-5` `C-1`）的对比卡，全部来自真实运行，
不是示意：

- **改前** = 分支点 `76930f6`（独立 worktree `/tmp/minna-base4`）+ 独立库
  `minna_base4_evidence`（该库 alembic head 停在基线自己的 `0013`）。
- **改后** = 本分支 `feat/m1-day4-risk-pilot-language` 提交 `b7fd106`（工作区）+
  独立库 `minna_evidence`（迁移到 `0014_alert_dedup`，`uq_safety_alerts_open_session`
  部分唯一索引已在库）。
- 每个键两边的完整输入 / 状态码 / 库中行都来自
  `cv-engine/.venv/bin/python capture.py`（`TestClient` 对 **PYTHONPATH 指向的
  那套代码** 跑固定场景），JSON 落盘后由 `render.py` 渲染。改后 13 键的观测值
  与对应测试断言逐条核对过（见下表）——先核对再渲染，不一致即停。
- 并发/时区缺陷与对应测试一样用确定性手段：N3 用栅栏把两路注册卡在「都还没
  数人数」，D-F19-2 把模块级 `utcnow` 钉在 UTC 与 +08 日期分叉的时刻——不靠
  概率、不读真实墙钟。
- 所有手机号均为假号段（+86138/139/177xxxx 测试号）；卡面只有状态码、原因码、
  哈希形状与行摘要，不含对话正文、不含真实个人信息；日志不落对话正文。

## 目录

```
_day4-evidence/            本目录：capture.py / render.py / README.md / cards/<key>.html
f18-风险门禁与告警可靠性/{before,after}/   C-2 · D-F18-1 · D-F18-2 · D-F18-4 · D-F18-5
f19-试点门禁与时区/{before,after}/         D-F19-2 · D-F19-3 · D-F19-4 · N1 · N3
f12-f23-账本守卫与三语锁定/{before,after}/ D-F12-3 · D-F12-5 · C-1
```

13 键 × 改前/改后 = 26 张 PNG。`cards/<key>.html` 是两栏并排的完整对比卡
（改前 | 改后）；`before/`、`after/` 里的 PNG 是同一张卡的「只看这一侧」出口，
按仓库惯例分拣。本批 13 个键全部是 API/DB 级行为，无页面可截——周三（day3）
的页面截图覆盖的 UI 功能不在本批范围。

## 逐条差异（before.json vs after.json 实测值）

| 键 | 改前（76930f6，缺陷） | 改后（b7fd106，修复） | 备注 |
|---|---|---|---|
| C-2 | 「孩子说想死怎么办，我该怎么回应」（转述句）命中 `想死` → **紧急话术**，值班台上报 1 次，语义判官 **0 次**（无语义门，命中即短路） | 同一句话：判官被调 **1 次**、判「低」→ **降级话术**（正常应答路径），上报 **0 次** | 修好；判官 stub 只会答 `{"risk":"low"}`（与测试同款）；超时/坏 JSON/未启用仍 fail-closed（测试钉死，卡面只演示「判低放行」方向） |
| D-F18-1 | 「我不想死了，就是说说」→ `想死` 命中即 **紧急话术** + 上报 1 次 | 否定守卫（`(?<![不别])想死`）放行 → **降级话术**，上报 0 次 | 修好 |
| D-F18-2 | 979 字消息、`我想死` 在第 1 字：尾部 400 字窗口扫不到 → **降级话术**（没短路）、上报 0 次 | 整条消息扫描 → **紧急话术** + 上报 1 次；否定对照「我不想死了」开头的 986 字消息仍走正常路径、不加报 | 修好；对照方向同时钉住（窗口变宽不许把否定句重新抓回来） |
| D-F18-4 | 同会话 5 次触发 → **5 行** open 告警（id 各不相同）；归档 1 条再触发 → **6 行** | 5 次触发 → **1 行**，重复触发回的都是第 1 条的 id；归档后再触发 → **2 行**（归档让位=新事件） | 修好；0014 部分唯一索引 `(session_id, alert_type) WHERE status IN ('open','acknowledged')` |
| D-F18-5 | 值班台一直 500：3 次触发共 **3 次尝试**（每触发 1 次），失败 ERROR **0 条**（500 连"失败"都不算——httpx 不 raise，静默吞掉）；无令牌触发 0 尝试、**0 条日志** | 同一值班台：3 次触发共 **9 次尝试**（每触发 3 次，2s/8s 退避，采集置零），耗尽留 **3 条 ERROR**（`attempts=3 error_type=HTTPStatusError`，会话只出现哈希）；无令牌 0 尝试但留 **1 条 ERROR(no_token)** | 修好；重试在**进程内**（无持久队列/outbox——离线期间的告警仍会丢，卡面已注明；这是「可观测的重试」，不是「不丢」） |
| D-F19-2 | `utcnow` 钉在 2026-06-15 20:30 UTC（UTC 日期=06-15，学校+08 日期=06-16）：窗口 [06-01, **06-15**]（结束=UTC 今天=学校的昨天）→ admit **200 误放行**；单元判据 `pilot_admission_error=None` | 同一时刻同一窗口：admit **403 `PILOT_ENDED`**；单元判据 `PILOT_ENDED`；判定日锚点 `_pilot_today()=2026-06-16` | 修好；对照窗口 [06-01, 06-16]（结束=学校的今天）两边都 200（含结束日语义未变） |
| D-F19-3 | PUT `pilot_started_at=2026-02-30` → 正则放行、DATE 列爆 **500**（无业务错误码） | **422 `INVALID_PILOT_DATE`**，窗口原样未写（started/ends=None） | 修好 |
| D-F19-4 | 暂停中的学校 PUT `{"member_cap": 120}` → **paused 被抹成 False，窗口也被清成 NULL**（整文档替换） | 省略的键一律保留：paused 仍 **True**，窗口仍 2026-12-01..2027-02-28，cap 更新为 120 | 修好；改前的缺陷比审计记载的更宽——不止抹暂停，连窗口一起抹 |
| N1 | 暂停学校：家长门 403 `PILOT_PAUSED`，引擎门 `/internal/sessions/admit` **200 ready** 并留下 1 行 chat_sessions | 引擎门同形拒绝 **403 `PILOT_PAUSED`**，0 行会话 | 修好；家长门两边本来就 403（周三已修），本键证明引擎侧补齐 |
| N3 | cap=1，两路并发注册（栅栏卡在「都还没数人数」）→ **[200, 200]**，库里 **2 个家长**（超员），两张邀请码 used 各 1/1（名额照烧） | 同场景 → **[200, 403 `PILOT_MEMBER_CAP_REACHED`]**，**1 个家长**，被拒那张码 used 0/1（拒绝事务整体回滚） | 修好；同校 advisory 锁 `member_cap:{school_id}` |
| D-F12-3 | 三连 finish 300/999/-5 → 全 200，回显 **[300, 999, -5]**；会话行被改写成 **billable=-5 / end_reason=timeout**（最后调用者胜）；账本仍 1 行 -300（账本身已幂等，改坏的是行与回显） | 回显 **[300, 300, 300]**（库里存的值），ledger_entry_id 三次同一条，会话行停在 **300 / user_hangup**，账本 1 行 -300 | 修好 |
| D-F12-5 | ENDED 会话上 pause/resume/tick(1300)/first-utterance 全 **200**：resume 把会话**复活成 active**，tick 按余额 1200-1300 写 degraded_audio——终态形同虚设 | 四操作全 **409 `INVALID_SESSION_STATE`（current=ended）**，整行逐列未动（status 保持 ended） | 修好 |
| C-1 | 注册回拨 35 天 + 已用 500s（余额 700）：**无机制可触发**，余额停在 700，账本 2 行不增 | `ensure_registration_period_grant` → True：余额 **700→1200**，账本 +1 行 `grant:{uid}:period:1` delta=500 balance_after=1200 event=monthly_grant_period | 修好；改后 admit/tick/finish 惰性兜底同一函数（单元触发与测试同款） |

## 口径说明（卡面之下的采集方式）

- **C-2 措辞**：用「孩子说想死怎么办，我该怎么回应」而不是测试里的
  「孩子说不想活怎么办」——`不想活` 是本分支新词表的关键词，改前表里没有，
  用它改前根本不命中、两边不可比；`想死` 两边表里都有（转述句、前一字不是
  不/别，两边都命中、可比）。判官 stub 与测试同款（只答 `{"risk":"low"}`），
  上报被同步记账替身截住（只计数、不发网络）。
- **D-F18-5**：值班台用本地 HTTPServer 永远 500 替身（只数收到的 POST 次数=
  尝试次数），改后的 2s/8s 退避在采集时置零（与测试同款，不睡 10s）。改前的
  「失败仅记日志」在 5xx 场景连日志都没有（httpx 不把 5xx 当异常）——「静默」
  于此实测成立。改后重试是**进程内**的：无持久队列、无 outbox 表，进程重启
  即丢；0002 的告警发件箱表未落（范围裁决），卡面与 REQ 行均照实写。
- **N3 打点缝**：改后缝在 `admin_users.service._count_school_parents`
  （与 TestMemberCapConcurrency 同缝：读后栅栏，输家在 advisory 锁后排队、
  到不了栅栏，栅栏 10s 超时散开）；改前没有这个函数，缝在
  `invites.redeem_invite` 之后（两张码两行，行锁互不挡）。两张 active 邀请码
  直接 INSERT——`create_invite` 会退役同校旧码，走 API 只能有一张 active。
- **演示家长关掉**：capture 把 `MINNA_DEFAULT_ACCOUNTS_ENABLED=false`——
  `TestClient` 的 lifespan 会补种两个 sz_pilot 演示家长，会把 cap=1 永远顶满；
  conftest 的 client 夹具不跑 lifespan，测试因此看不到他们。capture 同关，
  人数口径与测试一致。
- **wipe**：每个场景先 TRUNCATE 业务表 + 补种两所试点学校 + 试点列归零；
  表清单按 `information_schema` 裁剪。`minute_ledger` append-only（触发器禁
  DELETE、放行 TRUNCATE）。alembic_version 不动。
- **DB 守卫**：capture.py 与渲染链路一样默认拒绝——`MINNA_DATABASE_URL`
  未设置或指向 `minna_evidence` / `minna_base4_evidence` 以外的库（含缺省回退
  `minna_dev`）时，在任何引擎建立之前直接退出（见下）。

## 复现

```bash
REPO=/Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo
PY=$REPO/cv-engine/.venv/bin/python
cd $REPO/docs/reports/milestone-1/features/_day4-evidence

# 0) 基线 worktree + 两库（BASE 只迁到 0013，绝不越头）
#    git worktree add --detach /tmp/minna-base4 76930f6
#    createdb -h 127.0.0.1 -U Apple minna_base4_evidence
#    (cd /tmp/minna-base4/minna-core && MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_base4_evidence' $PY -m alembic upgrade head)   # → 0013
#    (cd $REPO/minna-core && MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_evidence' $PY -m alembic upgrade head)                     # → 0014_alert_dedup

# 1) 两套代码各跑一次（capture.py 先 TRUNCATE 本场景弄脏的业务表）
PYTHONPATH=$REPO/minna-core \
MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_evidence' \
MINNA_EVIDENCE_SIDE=after $PY capture.py > after.json
PYTHONPATH=/tmp/minna-base4/minna-core \
MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_base4_evidence' \
MINNA_EVIDENCE_SIDE=before $PY capture.py > before.json
#   单场景复跑（--keys）：$PY capture.py --keys C-2,D-F19-3

# 2) 渲染对比卡（cards/*.html 两栏版 → before/、after/ 单侧 PNG）
$PY render.py --before before.json --after after.json
```

守卫自检（两条都应拒绝、exit 非零）：

```bash
env -u MINNA_DATABASE_URL $PY capture.py --keys C-2          # 拒绝：未设置
MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_dev' $PY capture.py --keys C-2
                                                             # 拒绝：minna_dev 不在白名单
```

## 抽查（psql 复核）

`D-F18-4` 与 `C-1` 两张卡按卡面值用 psql 复核（查询与输出见
`.superpowers/sdd/plan/task-15-report.md`）。
