# 测试矩阵（auth-consent）

| AC | 验证点 | 测试 | 层 | 状态 |
|---|---|---|---|---|
| AC-AU-01 | 邀请码注册 | `test_invites.py`（全部） | unit(minna-core) | PASS |
| AC-AU-02 | 未同意 403 | `test_unconsented_parent_blocked_with_403` | unit(minna-core) | PASS |
| AC-AU-03 | 版本升级重同意 | `test_wp7_version_bump_forces_reconsent` | unit(minna-core) | PASS |
| AC-AU-03 | 同意书三卡分组+降级 | `test_consent_latest_groups_into_three_cards` | unit(minna-core) | PASS |
| AC-AU-04 | 密码规则 | `isWeakPassword`（前端）+ 登录不校验：`parentPasswordLogin`（前端） | unit | PASS |
| AC-AU-05 | 登录失败不跳转 | `parentPasswordLogin tests` | unit(前端) | PASS |
| AC-AU-06 | 入口加固/IDOR | `tests/security/`（94 条全绿） | security | PASS |
| AC-AU-06 | 无固定 OTP/默认密码 | `test_dev_scripts_provision_accounts_instead_of_fixed_otp` | scripts 闸 | PASS |
| AC-AU-02/03 | 同意门端到端 | `e2e/02-consent-gate.spec.ts`、`03-consent-accept.spec.ts` | e2e | PASS |
| AC-AU-07 | PUT 只收严格布尔 | `test_put_rejects_non_boolean`、`test_put_rejected_truthy_string_keeps_stored_false` | unit(minna-core) | PASS |
| AC-AU-07 | 关闭期结束的会话不入库 | `test_finish_while_switch_off_leaves_no_commit_job` | unit(minna-core) | PASS |
| AC-AU-07 | 重开不补提交（对照：重开后结束的仍可补） | `test_reopen_does_not_backfill_closed_period_sessions`、`test_off_period_boundaries_decide_backfill_eligibility` | unit(minna-core) | PASS |
| AC-AU-07 | 并发关开关不留待处理任务 | `test_concurrent_switch_off_and_finish_leaves_no_pending_job` | unit(minna-core) | PASS |
| AC-AU-08 | 并发同类型只成一条 | `test_concurrent_same_type_requests_yield_one_row` | unit(minna-core) | PASS |
| AC-AU-08 | 受理后家长全拒（对照：未受理/导出不受影响） | `test_accepted_delete_blocks_new_writes` | unit(minna-core) | PASS |
| AC-AU-08 | 硬删二次确认+三条登录路被拒+审计+上游记忆删除 | `test_hard_delete_requires_confirm_then_blocks_login`、`test_execute_delete_is_single_shot_and_retry_safe`、`test_execute_delete_queues_upstream_memory_purge` | unit(minna-core) | PASS |
| AC-AU-08 | 后台受理/执行删除端到端 | `e2e/wp6-data-requests.spec.ts` | e2e | PASS |
| AC-AU-09 | 访客开关默认关闭（未设置 → 404 GUEST_ENTRY_DISABLED，不建数据） | `test_guest_entry_disabled_by_default` | unit(minna-core) | PASS |
| AC-AU-09 | 开关是显式 opt-in（1/true/on/yes，其余一律关闭） | `test_guest_entry_switch_is_explicit_opt_in`、`test_guest_entry_switch_unset_means_disabled` | unit(minna-core) | PASS |
| AC-AU-09 | 独立无手机号家长账号 + 访客标记 + 1200 秒欢迎额度 + 两个访客数据隔离 | `test_guest_entry_enabled_creates_isolated_guest_parent` | unit(minna-core) | PASS |
| AC-AU-09 | 角色/学校不从请求取（请求体被忽略） | `test_guest_entry_ignores_role_and_school_in_request` | unit(minna-core) | PASS |
| AC-AU-09 | 访客走同意门（未同意 403 CONSENT_REQUIRED，同意后放行） | `test_guest_is_gated_by_consent_until_accepted` | unit(minna-core) | PASS |
| AC-AU-09 | 每日上限到顶 429 GUEST_DAILY_LIMIT_REACHED 且不建数据 | `test_guest_daily_limit_reached` | unit(minna-core) | PASS |
| AC-AU-09 | 上限按 UTC+8 自然日统计（昨天的访客不占今天名额） | `test_guest_daily_limit_counts_only_today_utc_plus_8`、`test_guest_day_window_is_utc_plus_8_natural_day` | unit(minna-core) | PASS |
| AC-AU-09 | 上限值解析（非负整数照用，非法值回退 100） | `test_guest_daily_limit_env_parsing`、`test_guest_daily_limit_defaults_to_100_when_unset` | unit(minna-core) | PASS |
| AC-AU-09 | 并发进入不超发（上限 3，20 路恰好 3 个成功） | `test_concurrent_guest_entry_never_oversubscribes_daily_limit` | unit(minna-core) | PASS |
| AC-AU-09 | /auth/me 访客标记（普通账号与试点账号为 false） | `test_regular_parent_is_not_marked_guest` | unit(minna-core) | PASS |
