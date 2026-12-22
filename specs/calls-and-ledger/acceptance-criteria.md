# 验收标准（calls-and-ledger）

格式：Given/When/Then 缩写为 断言句；每条标需求号与出处。里程碑一边界清单的对应条目沿用其编号（T05-*）。

- **AC-CL-01**（CL-1, specs/05）额度不足或并发满时，admit 返回 queued 且带队列位；降级音频可准入。
- **AC-CL-02**（CL-2, T05-01）计费时钟在第一次 utterance 起跳；admit 与排队期间不计费。
- **AC-CL-03**（CL-3, T05-02/T05-02b）剩余 2 分钟提醒恰好一次；余额先行归零的场景同样提醒过。
- **AC-CL-04**（CL-4, T05-03）重复 finish 只扣一次费并返回同一账本条目。
- **AC-CL-05**（CL-5, 清理 C3）账本 5 个钩子路径与 `X-Internal-Token` 头两侧一致；引擎不再计费。
- **AC-CL-06**（CL-6, FR-027）工具箱 pause/resume 经引擎 WS 中继到达 agent；引擎不自动恢复。
- **AC-CL-07**（CL-7, FR-019）conversation id 从 admit 一路带到房间 metadata 与文字通道会话键。
