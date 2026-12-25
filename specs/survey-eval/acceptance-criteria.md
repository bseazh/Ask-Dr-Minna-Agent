# 验收标准（survey-eval）

- **AC-SE-01**（P5/Q-4 基础契约，2026-12-13 交付）试点窗内家长可生成/重新生成前后测匿名参与码（12 位随机码避开易混字符），明文只在生成时返回一次、库里只存 SHA-256；窗外/未配置学校 403 `SURVEY_WINDOW_CLOSED`；status 端点永不回明文；kind 非法 422、无令牌 401/403。
- **AC-SE-02**（Q-12 评估数据基础契约，2026-12-13 交付）`/admin/eval-data` 回各校计数汇总（家长数/会话数/计费秒数/告警数/问卷参与数，不含原话）；`/export` 导出去标识化 CSV（列=school_id/school_name/5 计数，无 user_id/手机号/原文/哈希），每次导出写一条 `eval_data_export` 审计（detail 只含 school_count）。
- **AC-SE-03**（F25 CSV 公式注入转义，2026-12-25 实现）导出的**每一格**（含表头）先过共享 helper `escape_csv_cell`：学校名/编号以 `=`/`+`/`-`/`@`/Tab/CR 开头时落盘带 `'` 中和前缀；整数与中文原样、None/空串落空串（helper 单元钉死；同一 helper 也守学校汇总导出，见 AC-SA-09）。
- **AC-SE-04**（RF1 reviewer 放行，2026-12-25 实现）`/admin/eval-data` 与 `/export` 角色依赖 OPS → **OPS+REVIEWER**（对齐全库后台双角色惯例）；既有契约原样钉住：家长 403、ops 200。
- **AC-SE-05**（空导出区分，2026-12-25 钉住）「学校都在但零活动」回每校一行全 0；「schools 表被清空」回仅表头 + 审计 `school_count == 0`——两种空必须可区分。
- **AC-SE-06**（RF2/KI-23 问卷窗锚点与边界，2026-12-25 实现）窗口语义 `started <= today <= ends`（起止当日都含、前一日/后一日都拦），经 `today=` 注入缝锚点无关地钉死；生产「今天」从裸 UTC 改为 **UTC+8 校历日**（`_survey_today`，与试点门同锚）——UTC 16:00–24:00 之间窗内首日不再被误关。
- **AC-SE-07**（RF5 重生成频控与真实审计，2026-12-25 实现，迁移 0016）同 (家长, kind) 在 30 秒冷却内重复生成 → 429 `REGEN_RATE_LIMITED`，**首次发放豁免**（无行不判冷却）、跨 kind 不互相冷却；UPSERT 写 `updated_at` 作为冷却时钟；审计 `regenerated` 改为真实值（`RETURNING (xmax = 0)` 判插入/更新——首发生成记 False、冷却后重生成记 True），429 不写审计行；明文参与码永不入审计。
