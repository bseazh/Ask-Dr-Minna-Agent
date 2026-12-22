# 需求层（docs/requirements/）

需求条目按模块编号，**每条必须带出处**。出处分三级：

| 级别 | 含义 | 标注 |
|---|---|---|
| A | 客户确认 / 已签核 spec（`frontend-prototype/requirements/Confirmed-decisions-exact.md`、`specs/01–07`、`intent/*/spec.md` accepted） | 无标注 |
| B | 现有测试钉住的行为（测试名） | `[测试:名字]` |
| C | 从代码反推、无产品确认 | **`[待确认]`** |

## 文件

- `REQ-calls-and-ledger.md` 通话准入与分钟账本（L3 付费通话）
- `REQ-voice-trunk.md` 语音主干（LiveKit + voice-agent + 百度曦灵 H5）
- `REQ-auth-consent.md` 登录、邀请码与知情同意
- `REQ-brain.md` 大脑问答（状态机 / 记忆 / 知识检索）
- `REQ-safety-alerts.md` 安全告警与分级
- `sources/milestone-1-boundary-checklist.md` 里程碑一边界测试清单（飞书只读快照，87 条 Given-When-Then）
- `open-questions.md` 全部 `[待确认]` 的汇总

## 规则

1. 新需求先进对应 REQ 文件，编号递增；跨模块的挂 `open-questions.md`。
2. C 级条目被产品确认后升 A 并删除 `[待确认]`；被否决的直接删行（历史在 git）。
3. 需求变化必须同步对应 `specs/<feature>/acceptance-criteria.md`，否则矩阵闸（`scripts/check_spec_matrix.py`）不认。
