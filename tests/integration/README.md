# 集成层索引

- 业务栈真库集成与安全回归：`minna-core/tests/{integration,security}/`（走 `run_domain_tests.sh`，慢闸）
- 引擎 api 包测试（httptest 内存栈）：`cv-engine/server/internal/api/*_test.go`
- 需要完整栈的冒烟入口待建（见 CI e2e job）
