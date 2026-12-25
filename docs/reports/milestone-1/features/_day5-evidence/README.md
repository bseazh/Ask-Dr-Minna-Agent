# Day-5 改前 / 改后证据（周五批：F25 评估导出 / reviewer 放行 / 前后测窗口与频控 / F26 上限 / F24 演练，真实运行）

七个场景键（`D-F25-1` `reviewer` `empty-export` `D-PRE-1` `D-PRE-3` `D-F26-4`
`D-F24-1`）的对比卡，全部来自真实运行，不是示意：

- **改前** = 分支点 `6440dfb`（独立 worktree `/tmp/day5-base`）+ 独立库
  `minna_base5_evidence`（该库 alembic head 停在基线自己的 `0015_users_nickname`）。
- **改后** = 本分支 `feat/m1-day5-ops-eval` 合并头 `9ffbb8a`（工作区）+ 独立库
  `minna_evidence`（迁移到 `0016_survey_updated_at`）。
- 每个键两边的完整输入 / 状态码 / 库中行都来自
  `cv-engine/.venv/bin/python capture.py`（`TestClient` 对 **PYTHONPATH 指向的
  那套代码** 跑固定场景；`D-F24-1` 是 subprocess 级，对同一代码树里的演练脚本
  真跑 bash），JSON 落盘后由 `render.py` 渲染。改后 7 键的观测值与对应测试
  断言逐条核对过（见下表）——先核对再渲染，不一致即停。
- 时区/频控缺陷与对应测试一样 monkeypatch 模块级 `service._utcnow` 到固定
  时刻（两边代码都有这条缝），不读真实墙钟；`D-F24-1` 与
  `tests/scripts/test_backup_drill.py` 同款（PG14 环境经 env 传入、损坏文件
  是脚本自造垃圾字节、跑完即删）。
- 所有手机号均为假号段（+86138/139/177xxxx 测试号）；卡面只有状态码、原因码、
  行摘要，不含对话正文、不含真实个人信息；日志不落对话正文。

## 目录

```
_day5-evidence/                          本目录：capture.py / render.py / README.md / cards/<key>.html
wp6.2c-前后测入口与评估数据/{before,after}/   D-F25-1 · reviewer · empty-export · D-PRE-1 · D-PRE-3
f26-固定话术模板核对/{before,after}/          D-F26-4
f24-备份恢复演练/{before,after}/             D-F24-1
```

7 键 × 改前/改后 = 14 张 PNG。`cards/<key>.html` 是两栏并排的完整对比卡
（改前 | 改后）；`before/`、`after/` 里的 PNG 是同一张卡的「只看这一侧」出口，
按仓库惯例分拣。本批 7 个键全部是 API/DB/subprocess 级行为；F26 话术钉制
（`tests/domains/test_fixed_copy_pins.py`，零生产改动）与 EvalDataPage 导出
防连点（前端一行修）不出卡——前者是纯测试钉、后者归 ACC-M13-02 真机人工验收。

## 逐条差异（before.json vs after.json 实测值）

| 键 | 改前（6440dfb，缺陷） | 改后（9ffbb8a，修复） | 备注 |
|---|---|---|---|
| D-F25-1 | 校名 `=HYPERLINK(...)` / `-负数开头也要转义` **原样落盘**（表格打开即按公式执行） | 同名同导出：两格都带 **`'` 中和前缀**，公式不可执行 | 修好；对应 `test_csv_escapes_formula_leading_chars`（断言同款校名对） |
| reviewer | 评估面**仅运营**：reviewer `summary=403 / export=403`（FORBIDDEN_ROLE） | reviewer **200/200**；ops 保持 200、parent 保持 403（FORBIDDEN_ROLE） | 修好（RF1 双角色）；家长/ops 既有契约原样，对应 `test_reviewer_can_read_eval_summary_and_export` |
| empty-export | 学校在零活动 → 3 行全 0；schools 清空 → 仅表头 + 审计 school_count=0 | **与改前一致**（行为钉：Task 1A 补的是测试，不是改行为） | 行为保持；对应 `test_export_empty_school_list`（新测试钉既有正确行为，卡面徽章用「行为钉/行为保持」而非缺陷/修复） |
| D-PRE-1 | 四日边界（today= 缝）两边一致 [起=T, 止=T, 前=F, 后=F]；**冻结 17:00 UTC「+8 今天开始」的窗签发=403 SURVEY_WINDOW_CLOSED**（裸 UTC 日期落后校历一天，窗开了却关着）；无 `_survey_today` 锚点 | 四边界同款结果；同一冻结时刻签发 **200 拿到参与码**；锚点 `_survey_today()`=+8 校历日 | 修好（RF2/KI-23）；对应 `test_survey_window_day_boundaries`（服务层四断言 + HTTP 冻结钟同款） |
| D-PRE-3 | 无冷却：t0+5s 再发 **200 出新码**；审计把每次都记成 `regenerated=False`（第二次明明是重生成——**谎报**），序列 [F,F,F,F]、共 4 条 | t0 首发 200（如实 F）；t0+5s **429 `REGEN_RATE_LIMITED` 且不写审计行**；t0+31s 200 新码≠首发码，审计序列 **[False, False, True]** 共 3 条 | 修好（RF5）；对应 `test_regenerate_rate_limited_and_audited_truthfully`（5s/31s 冻结钟同款）；跨 kind 不互相冷却两边一致 |
| D-F26-4 | 阈值/人数上限 **10^9 照单入库**（两个 200，schools 列里落了十亿） | 10^9 → **422 `INVALID_THRESHOLD` / `INVALID_MEMBER_CAP`**；恰 100000 两边都 200、库里只留合法值 | 修好（RF4）；对应 `test_threshold_upper_bound` / `test_member_cap_upper_bound` |
| D-F24-1 | `--restore-from` **不是旗标**：exit=2 `Unknown argument`（损坏与否根本不检查） | 672 字节垃圾文件 → exit=1、`[FAIL] dump integrity check failed (pg_restore -l)`、临时库 `minna_drill_corrupt_test` **全程未创建**；用法错误（`--bogus-flag`）exit=2 `Unknown argument`、两种文案互不混入 | 修好（RF3）；对应 `test_restore_aborts_on_corrupt_backup` / `test_corrupt_and_usage_failures_are_distinguishable`（subprocess、PG14 环境同款） |

## 口径说明（卡面之下的采集方式）

- **empty-export 是行为钉不是修复**：改前实现本就区分两种空（表头恒写、
  `school_count` 如实计数），Task 1A 补的是此前不存在的测试（含 in-body
  `DELETE FROM schools` 的 replica 会话技巧）。卡面徽章「行为钉/行为保持」，
  不冒充缺陷修复。
- **D-PRE-1 的四边界两边都绿**：`started <= today <= ends` 的窗口语义改动前后
  没变（`today=` 注入缝基线就有）；改的只是生产「今天」的推导锚点。所以服务层
  四探针两边结果一致，差异全部集中在冻结钟的 HTTP 签发半边——这正是 KI-23
  修的东西。
- **D-PRE-3 冻结钟**：`service._utcnow` 两边同名同签名；改后冷却按 0016 新列
  `updated_at` 判（UPSERT 写入），改前没有该列也没有冷却逻辑——各对各自的库
  （base5@0015 / evidence@0016），无跨 schema 访问。
- **D-F24-1 双代码树**：脚本路径从「本进程 import 的 minna 包」反推，改前跑
  `/tmp/day5-base` 的脚本、改后跑本仓的脚本；`SRC_DB=minna_e2e` 只读，损坏
  文件是 672 字节自造垃圾（tempfile，用完即删）；残留检查对 postgres 库查
  `pg_database`（与测试同款）。
- **演示家长关掉**：capture 把 `MINNA_DEFAULT_ACCOUNTS_ENABLED=false`——与
  day-4 同理，TestClient lifespan 补种的演示家长会把汇总/上限口径搅浑。
- **wipe**：每个场景先 TRUNCATE 业务表 + 补种两所试点学校 + 试点列归零；
  表清单按 `information_schema` 裁剪。`minute_ledger` append-only（触发器禁
  DELETE、放行 TRUNCATE）。alembic_version 不动。
- **DB 守卫**：capture.py 默认拒绝——`MINNA_DATABASE_URL` 未设置或指向
  `minna_evidence` / `minna_base5_evidence` 以外的库（含缺省回退 `minna_dev`）
  时，在任何引擎建立之前直接退出（复现节末附自检，两条都实测拒绝、exit=1）。

## 复现

```bash
REPO=/Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo
PY=$REPO/cv-engine/.venv/bin/python
cd $REPO/docs/reports/milestone-1/features/_day5-evidence

# 0) 基线 worktree + 两库（BASE 只迁到 0015，绝不越头）
#    git worktree add /tmp/day5-base 6440dfb
#    createdb -h 127.0.0.1 -p 5432 -U Apple minna_base5_evidence
#    (cd /tmp/day5-base/minna-core && MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_base5_evidence' PYTHONPATH=$PWD $PY -m alembic upgrade head)   # → 0015_users_nickname
#    (cd $REPO/minna-core && MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_evidence' PYTHONPATH=$PWD $PY -m alembic upgrade head)                 # → 0016_survey_updated_at

# 1) 两套代码各跑一次（capture.py 先 TRUNCATE 本场景弄脏的业务表）
PYTHONPATH=$REPO/minna-core \
MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_evidence' \
MINNA_EVIDENCE_SIDE=after $PY capture.py > after.json
PYTHONPATH=/tmp/day5-base/minna-core \
MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_base5_evidence' \
MINNA_EVIDENCE_SIDE=before $PY capture.py > before.json
#   单场景复跑（--keys）：$PY capture.py --keys D-PRE-3,D-F26-4

# 2) 渲染对比卡（cards/*.html 两栏版 → before/、after/ 单侧 PNG）
$PY render.py --before before.json --after after.json
```

守卫自检（两条都应拒绝、exit 非零；2026-12-25 实测均 exit=1）：

```bash
env -u MINNA_DATABASE_URL $PY capture.py --keys D-F25-1          # 拒绝：未设置
MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_dev' $PY capture.py --keys D-F25-1
                                                                 # 拒绝：minna_dev 不在白名单
```

## 抽查（psql 复核）

`D-PRE-3` 与 `D-F26-4` 两张卡按卡面值用 psql 复核（`--keys` 单场景重跑后对
库内实况查证；逐条查询与 psql 输出对齐的就是卡面「库里的结果」列——
`cards/D-PRE-3.html`、`cards/D-F26-4.html`）：

- D-PRE-3：`survey_participations` 行数=2（UPSERT 每 kind 一行）；
  `survey_code_issued` 审计 3 行、`regenerated` 序列 `[false,false,true]`；
  `regenerated IS NULL`（429 混入）行数=0——与卡面逐项一致。
- D-F26-4：`schools.alert_threshold=100000`、`member_cap=100000`——恰上限落库、
  10^9 未留痕，与卡面一致。
