# 规格：安全告警与分级（现状）

- 触发：brain 护栏报告（自伤/虐待等）或用户主动 SOS（`POST /emergency/trigger`，可带 session_id）。
- 铁律：送达前绝不声称已通知（`test_emergency_alert_never_claims_notified_before_delivery`）。
- 分级：护栏报告=urgent；手工 bodily-safety 码=urgent；其余=followup；列表 urgent 置顶（`test_alert_tiers.py`）。
- 处理：后台 ops 更新状态 + 处理备注（`test_safety_admin.py`，14 条）；家长角色被拒。
- 通知通道当前为记录+人工跟进（试点期口径：告警先记录、每天人工看——架构 17 条决定）。
