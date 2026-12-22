# 跨组件共享夹具

现阶段的共享契约样例其实都在各组件内（e2e fixtures、conftest、Go fake）。这里放跨组件复用的样例：
- WS 消息样例（与 tests/contract 的契约表同源）——需要时从 contract 测试的常量生成
- openapi 快照：`docs/api/openapi.json`（唯一真源，勿在测试里复制）
