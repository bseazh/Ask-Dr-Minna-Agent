#!/usr/bin/env bash
# SDD+TDD 统一闸门入口：本地（pre-push）与 GitHub Actions 跑同一套步骤。
# 默认=快闸（<1 分钟，无数据库依赖）；--full 追加 minna-core 数据库闸（约 5-6 分钟）。
# 任何一步失败立即非零退出——失败输出原样可见，不允许 continue-on-error。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FULL=0
[[ "${1:-}" == "--full" ]] && FULL=1

# UI 对齐约束 2 的 hex 基线（只减不增；改版页面随改随降基线，见下方 ratchet 步骤）。
# deferred pool（2026-12-24）：VoiceSessionPage 151 行 hex 全量归 token，825 → 673。
HEX_BASELINE=673

step() { echo "=== $1 ==="; shift; "$@"; }

# 0. 前置：lockfile 必须被跟踪（npm ci 才可复现；2026-12 清理曾误删）
[[ -f "$ROOT/cv-engine/frontend/package-lock.json" ]] || { echo "FATAL: frontend/package-lock.json missing"; exit 1; }

step "Go engine (vet + race tests)" bash -c "cd '$ROOT/cv-engine/server' && go vet ./... && go test -race ./internal/... ./cmd/..."
step "Inference unit tests" bash -c "cd '$ROOT/cv-engine' && .venv/bin/python -m pytest tests/unit -q -p no:cacheprovider"
if [[ -d "$ROOT/cv-engine/voice-agent/.venv" ]]; then
  step "Voice-agent tests" bash -c "cd '$ROOT/cv-engine/voice-agent' && .venv/bin/python -m pytest -q -p no:cacheprovider"
else
  echo "=== Voice-agent tests: SKIP (no .venv; CI 有独立 job；本地先按该目录 README 建 venv) ==="
fi
step "Frontend type-check + unit + build" bash -c "cd '$ROOT/cv-engine/frontend' && npm run type-check && npx vitest run && npm run build"
# UI 对齐约束 2 反回潮闸：src/pages src/components 禁止新增十六进制色字面量，
# 色值一律写进 src/styles/tokens.css（白名单=token 文件与 scripts/，均不在扫描路径内）。
# 存量按基线放行，只许减不许增（A1 时点 1205 起，逐波下降；最终修复波 2026-12-24 钉 825，
# 同日 deferred pool 将 VoiceSessionPage 全量归 token 后降至 673）。
step "Frontend hex-literal ratchet" bash -c "cd '$ROOT/cv-engine/frontend' && n=\$(grep -rEn '#[0-9a-fA-F]{6}' src/pages src/components --include='*.vue' --include='*.ts' --include='*.css' --include='*.json' | wc -l | tr -d ' ') && echo \"hex literals in src/pages+src/components (vue/ts/css/json): \$n (baseline ${HEX_BASELINE}, 只减不增)\" && [ \"\$n\" -le ${HEX_BASELINE} ]"
step "Cross-service contracts" bash -c "cd '$ROOT' && cv-engine/.venv/bin/python -m pytest tests/contract -q -p no:cacheprovider"
step "Docs index" bash -c "cd '$ROOT' && python3 -I scripts/check_docs_index.py"
step "Spec matrix" bash -c "cd '$ROOT' && python3 -I scripts/check_spec_matrix.py"

if [[ "$FULL" -eq 1 ]]; then
  # 慢闸连真库。未显式设置 MINNA_DATABASE_URL 时拒绝执行：脚本默认值连
  # postgres@ 角色，本机（brew PG）没有该角色，710 个用例会全部连库失败——
  # 宁可明确报错也不假装跑过（本机用法见 tests/integration/README.md）。
  if [[ -z "${MINNA_DATABASE_URL:-}" ]]; then
    echo "FATAL: --full 需要显式 MINNA_DATABASE_URL（本机例：postgresql+psycopg://Apple@127.0.0.1:5432/minna_test）；CI 里由 workflow 提供。"
    exit 1
  fi
  step "minna-core domain tests (slow gate)" bash -c "cd '$ROOT/minna-core' && ./scripts/run_domain_tests.sh all"
fi

echo "=== CI gate: ALL GREEN ==="
