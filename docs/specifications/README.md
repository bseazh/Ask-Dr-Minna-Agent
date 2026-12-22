# 规格层（docs/specifications/）

按模块描述**现状行为**（不是愿望单）：接口、数据、跨服务契约。与 `specs/` 根目录的旧波次规格（01–09、17–19，已冻结）互补：那边是历史规格，这里是一句话就能查到的现状。

- `cross-service-contracts.md` 跨服务契约总表（被 `tests/contract/` 钉住）
- 每模块一份：`calls-and-ledger.md`、`voice-trunk.md`、`auth-consent.md`、`brain.md`、`safety-alerts.md`

写法约定：每个断言尽量带「谁钉住它」（测试名 / 契约测试文件）。改行为先改这里再改代码（TDD：先改测试）。
