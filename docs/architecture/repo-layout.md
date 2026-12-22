# 仓库布局（2026-12 清理后）

```
github-repo/
├── AGENTS.md                 # 开发入口 + 约定红线 + TDD 强制流程
├── docs/                     # 00–22 编号文档 + reports/ plans/ diagrams/ + requirements/ specifications/ architecture/
├── specs/                    # 旧波次规格（01–09、17–19，冻结）+ <feature>/ 模块四件套
├── intent/                   # 治理：intent → spec → plan（accepted 后执行）
├── tests/                    # 跨层测试编排：contract/ fixtures/ e2e/ 入口 + baseline.json + 测试地图
├── scripts/                  # 仓级工具：check_all.sh、check_docs_index.py、check_spec_matrix.py、ci.sh
├── deploy/                   # Caddy 网关、部署脚本、systemd 单元、tencent-voice.yaml（配置真源）
├── cv-engine/
│   ├── server/               # Go 引擎（:18080，房间 + WS 中继；模块 github.com/cyberverse/server）
│   ├── inference/            # Python gRPC 健康检查壳（:15051；不再加插件）
│   ├── voice-agent/          # 语音接待（:8082，生产识别+合成+账本钩子；独立 venv）
│   ├── frontend/             # Vue3 家长端+后台；tests/unit/ 为 vitest 单测；e2e/ 为 Playwright
│   ├── tests/unit/           # 推理壳 pytest
│   └── scripts/              # minna_run.py 启动器、minna_log.py 脱敏监督器、e2e 验收脚本
├── minna-core/               # FastAPI 业务层(:18110) + brain(:18100) + worker；alembic 迁移
├── archive/                  # 退役代码/文档归档（index.md 索引；tag pre-cleanup-20261222 可找回）
└── 000-Assets/ private-workspace/   # 红线：只读
```

运行端口：engine 18080 / inference 15051 / voice-agent 8082 / brain 18100 / business 18110 / 前端 dev 5173（e2e 用 18118 业务 API + 5199 vite）。
