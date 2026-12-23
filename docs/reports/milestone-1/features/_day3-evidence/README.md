# Day-3 改前 / 改后证据（F11 / F14 / F22，真实运行）

九条缺陷键（`D-F11-1` `D-F11-5` `D-F11-4` `D-F14-1` `D-F14-2` `C-3` `D-F22-1`
`D-F22-2` `D-F22-3`）的对比卡与两张页面截图，全部来自真实运行，不是示意：

- **改前** = 基线提交 `24c9a80`（独立 worktree `/tmp/minna-base`）+ 独立库
  `minna_base_evidence`（该库 alembic head 停在基线自己的 `0010`）。
- **改后** = 本分支 `feat/m1-day3-memory-privacy` 提交 `61386df`（工作区）+ 独立库
  `minna_evidence`（迁移到 `0013`）。
- 每个键两边的完整输入 / 状态码 / 库中行都来自
  `cv-engine/.venv/bin/python capture.py`（`TestClient(create_app())` 对
  **PYTHONPATH 指向的那套代码** 跑固定场景），JSON 落盘后由 `render.py` 渲染。
  并发缺陷（D-F11-4、D-F14-1）与对应单测一样，用事件/栅栏把两个操作卡在出事的
  时间点上——不是靠概率碰运气。
- 所有手机号均为假号段（+86138/139/177xxxx 测试号），卡面不含真实个人信息；
  日志不落对话正文。

## 目录

```
_day3-evidence/            本目录：capture.py / shots.py / render.py / README.md / cards/<key>.html
f11-记忆开关边界修复/{before,after}/   D-F11-5 · D-F11-1 · D-F11-4 三张卡
f14-删除申请硬删与拦截/{before,after}/ D-F14-1 · D-F14-2 · C-3 三张卡 + C-3/D-F14-2 页面截图
f22-入库遮蔽规则与AI标识/{before,after}/ D-F22-1 · D-F22-2 · D-F22-3 三张卡
```

`cards/<key>.html` 是两栏并排的完整对比卡（改前 | 改后）；`before/`、`after/`
里的 PNG 是同一张卡的「只看这一侧」出口，按仓库惯例分拣。

## 逐条差异（before.json vs after.json 实测值）

| 键 | 改前（24c9a80，缺陷） | 改后（61386df，修复） | 备注 |
|---|---|---|---|
| D-F11-5 | PUT `"false"` → **200**，开关被写成 `false` | → **422**，原值不变（`true`） | 修好 |
| D-F11-1 | 重开后补提交把关闭期会话 **1 条**补进长期记忆（`pending` 任务） | 重开后 **0 条**；对照（重开后才结束的会话）仍补 1 条，安全网完好 | 修好；对照本来就对 |
| D-F11-4 | 结束读完开关后插任务 ← 并发关开关 → 留下 **1 条 pending** | advisory 锁串行化，**0 条** active | 修好 |
| D-F14-1 | 两路并发双提交 → **[201, 201]，库里 2 行** | → **[201, 409]，库里 1 行**（部分唯一索引兜底） | 修好 |
| D-F14-2 | 受理后：GET /requests/me=200，POST /plans=200（存进 1 条计划），OTP 登录=200（新 token） | 受理后：三路全拒（**401/401/403 `ACCOUNT_DELETING`**）；只提交未受理、只受理导出两个对照组不受影响 | 修好；对照组两边本来就 200 |
| C-3 | execute 接口 **不存在（404）**；受理后清理任务**自动**清空（无人确认）；账号行仍 `active`，旧 token 继续 200，OTP 登录 200；审计无 actor/confirmed | 未受理 execute=409；`confirm=false` → **409 `CONFIRM_REQUIRED`** 且数据不动；`confirm="true"` → 422；正式 execute=200；受理后清理任务**不再**自动清（accepted 原样）；执行后账号成 `deleted` 墓碑：旧 token 401 `ACCOUNT_DELETED`、OTP 403；审计记下执行运营 + `confirmed=true` | 修好；改前的「受理即自动清理」路径随 C-3 下线 |
| D-F22-1 | `138-1234-5678`、`138 1234 5678`、`+86 138 1234 5678` **原样入库**（5 行里 3 行漏） | 5 行全部 `[已脱敏]` | 修好；不带分隔符的 11 位两边本来就脱敏（防改坏对照） |
| D-F22-2 | 学号/订单号 **3/3 被误伤**成 `[已脱敏]`；`+853 6123 4567`、`香港 +852 9123 4567` **漏脱敏** | 学号/订单号 0/3 误伤（原样保留）；卡号 16/19 位、澳门手机/固话、带 +852/+853 号码 7/7 全脱敏 | 修好；注意改前澳门 8 位号码靠「≥7 位全脱敏」这条唯一防线**碰巧**被挡住——这正是不能直接删规则的原因 |
| D-F22-3 | `put_memory` 的嵌套 facts/summary **原样落 `session_memory`**（三个手机号明文） | facts 递归脱敏；非隐私值（`孩子5岁`）原样、数字值（`turn_count=3`）不动 | 修好 |

## 页面截图（f14 目录，Playwright + 系统 Chrome，真实两套栈）

改后栈 = 主工作区前端（vite 5298，代理 → 18118 API，minna_e2e）；改前栈 =
`/tmp/minna-base` 前端（vite 5299，代理 → 18138 API，minna_base_evidence）。
同一份 `shots.py` 两边各跑一次，视口：后台 1280×720，家长 375×812。

| 文件 | 内容 |
|---|---|
| `f14-…/after/c3-admin-requests-confirm-dialog.png` | 后台 `/admin/requests`「数据申请」工作列表（侧边栏有入口，行已受理），**执行删除弹出的二次确认弹窗**：「将删除该家长的对话、计划、报告与记忆，并把账号标记为已删除。此操作不可撤销。」取消 / 确认执行 |
| `f14-…/after/df14-2-parent-locked-out.png` | 家长（假号 +8617700138031）删除申请被受理后访问 `/parent/account-data` → **401 `ACCOUNT_DELETING` 弹回 `/login`**，记忆卡不再渲染（`memory_card_visible=false`） |
| `f14-…/before/c3-admin-no-data-requests-entry.png` | 改前后台 `/admin/users`：侧边栏 11 个入口里**没有「数据申请」**（`has_data_requests_entry=false`，见同目录 `shots-before.json`）；受理只能调接口 |
| `f14-…/before/df14-2-parent-page-still-loads.png` | 改前同一家长页面在受理后**照常渲染**：长期记忆卡可见，且「申请删除我的数据 已受理」之后家长仍能正常使用（旧文案还写着「删除会在受理后清除你的个人数据」——即当时受理即自动清理） |

## 复现

```bash
REPO=/Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo
PY=$REPO/cv-engine/.venv/bin/python
cd $REPO/docs/reports/milestone-1/features/_day3-evidence

# 1) API 卡片：两套代码各跑一次（capture.py 会先 TRUNCATE 本场景弄脏的业务表）
PYTHONPATH=$REPO/minna-core \
MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_evidence' \
MINNA_EVIDENCE_SIDE=after $PY capture.py > after.json
PYTHONPATH=/tmp/minna-base/minna-core \
MINNA_DATABASE_URL='postgresql+psycopg://Apple@127.0.0.1:5432/minna_base_evidence' \
MINNA_EVIDENCE_SIDE=before $PY capture.py > before.json
#   单场景复跑（--keys）：python capture.py --keys C-3,D-F22-1

# 2) 页面截图：起 BASE 栈 + 两个 vite，跑 shots.py（详见 shots.py 文件头）
#    /tmp/minna_wed/e2e_stack.sh start 18138 minna_base_evidence /tmp/minna-base/minna-core
#    MINNA_CORE_PROXY_TARGET=http://127.0.0.1:18138 <BASE frontend> vite --port 5299
#    $PY shots.py --side after --api 18118 --fe http://127.0.0.1:5298 --db minna_e2e \
#         --out "../f14-删除申请硬删与拦截/after"
#    $PY shots.py --side before --api 18138 --fe http://127.0.0.1:5299 --db minna_base_evidence \
#         --out "../f14-删除申请硬删与拦截/before"

# 3) 渲染对比卡（cards/*.html 两栏版 → before/、after/ 单侧 PNG）
$PY render.py --before before.json --after after.json
```

后台/家长截图用的运营账号由 `minna-core/scripts/bootstrap_staff.py`
幂等播种（假号 +8613800138021）；密码凭据不入库——先
`export MINNA_EVIDENCE_OPS_PASSWORD=…` 再跑 bootstrap 与 `shots.py`，
两处用同一个值。

## 口径说明

- 卡面上的行号计数（如 `action_plans 行数（该家长）`）一律按家长/会话过滤——
  开发模式下 `create_app()` 启动会惰性补种四个试点账号（含示例计划），不属
  证据场景数据，计数时已排除。
- `minute_ledger` 是 append-only（触发器禁 DELETE、放行 TRUNCATE），截图脚本
  的清理只删可删的行、家长账号行复用，不影响证据。
- 改前库 `minna_base_evidence` 停在迁移 `0010`（`parent_memory_off_periods`
  等三张分支新表不存在）——卡面上该行标 `n/a`，本身就是「改前没有这张表」的
  证据。
- 抽查：`D-F22-1` 改前卡与 `C-3` 改后卡已按卡面值用 `psql` 复核（本报告
  task-14-report.md 里附查询与输出）。
