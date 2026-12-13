# WP6.1 账号与数据（授权记忆开关 / 删除导出申请 / 学校汇总阈值与导出 / school_id 索引）

## 一句话效果

家长能在「账号与数据」页自己关掉长期记忆、提交删除/导出数据的申请（运营受理后删除真正生效），运营在学校汇总页可以按学校调告警阈值并导出无 PII 的 CSV。

## 改前

- 家长侧没有任何记忆开关：长期记忆只受部署级总开关（`MINNA_LONGTERM_MEMORY_ENABLED`）控制，家长关不掉自己的；回访话术（M8）只要存了计划就一定会说，不管家长愿不愿意被记住。
- 家长要删数据只有「撤回知情同意」一条立即删的路，没有「先提交申请、运营人工受理、再执行删除」的通道；也没有数据导出。
- 学校汇总页只有固定阈值 3（不可调），没有超阈标记列，也没有 CSV 导出。
- `chat_messages` 等大表的 `school_id` 查询没有专门索引。

## 改后

- 家长端新增 `/parent/account-data` 页（头部账号菜单新增入口）：长期记忆开关读写 `GET/PUT /api/v1/memory/setting`，关闭后 G-18 裁决生效——家长版回访话术 `GET /plans/return-greeting` 与 brain 内部版 `GET /internal/plans/return-greeting` 都返回 `has_saved_plan=false`，计划本身不删，只是不再被提起；页面如实显示「平台暂未开启长期记忆功能」的部署总开关状态。
- 删除/导出申请走 G-13 状态机（`deletion_requests`，`trigger='parent_request'`）：家长提交 `submitted` → 运营受理 `accepted` → 删除类由 purge worker 只消费 `accepted` 行执行清理并写审计（`detail.trigger='parent_request'`），`submitted` 永远不被消费；导出类停在 `accepted` 等运营下载，payload 只有账户身份、同意历史、计数，不含对话正文；同类型已有 open（submitted/accepted）申请时再提交返回 409 `REQUEST_ALREADY_OPEN`；旧的撤回同意路径（`trigger='withdraw_consent'`）不受影响。
- 学校汇总：`schools.alert_threshold`（NULL=默认 3，超阈判定为严格大于），运营可 PATCH 修改/置空恢复默认；页面新增「告警阈值」输入列（留空提交=恢复默认）与「超阈」标记列；「导出 CSV」下载 9 列无 PII 汇总。
- 数据库迁移 `0007` 给 19 张业务表的 `school_id` 补索引（`ix_<table>_school`）。

## 怎么验证的

- 后端单测（minna_test 库）：`test_memory_setting_api.py` 6 例、`test_parent_requests.py` 6 例、`test_school_summary_threshold.py` 5 例、`test_school_id_indexes.py` 3 例，共 20 例新增；全量 `./scripts/run_domain_tests.sh all` 803 passed / 4 skipped / 0 failed（基线 783，净增 20）。
- 变异检查三例均红→还原→复绿：A）`fetch_accepted_delete_requests` 去掉 `accepted` 过滤 → 删除全链用例红（证明 `submitted` 确实不被 worker 消费）；B）删掉两个回访话术的记忆开关门 → 两个 G-18 用例红；C）超阈判定 `>` 改 `>=` → 默认阈值用例红。
- 前端：`npm run type-check` 0 错；E2E 新增 `wp6-account-data.spec.ts` 4 例，全量 E2E 84 passed / 4 skipped / 0 failed（基线 80，净增 4）。E2E 还抓出并修掉一个真实 bug：学校阈值输入是 `type=number`，v-model 返回 number，`Record<string,string>` + `.trim()` 直接抛异常导致保存按钮完全无响应——类型改为 `string | number` 并用 `String()` 包裹。
- 截图（真实运行采集，家长为 18118 真实注册+同意的账号，运营为 ops 真实登录）：before 用 HEAD 版前端（临时副本跑 5220），after 用工作区（5210），375 视口家长页 / 1280 视口后台页，见本目录 `before/`、`after/`。

## 提交号

`bcb5484`（feat(m1-wp6.1)，2026-12-13 推 main）

## 没做的已知问题

- 申请提交的防重是「先查后插」，不是数据库唯一约束：并发双击理论上存在竞态窗口，可能产生两条同类型 open 申请。量级低（家长手动点击），先不加唯一索引（同一行还得兼容旧的 withdraw 路径）。
- 导出申请受理后由运营手动下载交付，页面/通知里还没有「导出文件已就绪」的家长侧提示；家长只能看到状态从「待受理」变「已受理」。
- 阈值修改没有操作审计（谁在何时把阈值从 3 改成几），现只在页面 note 里即时反馈。
- 索引迁移只加索引不改结构，旧库回滚无需删除（迁移文件本身不可回退，符合「只加不改」约定）。
