#!/usr/bin/env bash
# Four-layer automated AI stage verifier for Ask Dr Minna.
# Layers:
#   1. Local ports & PostgreSQL liveness
#   2. Isolated domain unit tests & redline audit (403, reviewer!=uploader, zero raw log, idempotent ledger)
#   3. L1 -> L2 -> L3 assembled integration ladder
#   4. Frontend / Playwright readiness & build check (enforced from wave1+)
#
# Usage:
#   ./scripts/verify_stage.sh wave0 | wave1 | wave2 | wave3 | all
set -euo pipefail

STAGE="${1:-wave0}"
CORE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
REPO_DIR="$(cd "${CORE_DIR}/.." && pwd)"
WORKSPACE_DIR="$(cd "${REPO_DIR}/.." && pwd)"
REPORT_DIR="${WORKSPACE_DIR}/private_runtime/logs"
mkdir -p "${REPORT_DIR}"
REPORT_FILE="${REPORT_DIR}/stage_report_${STAGE}.md"

PYTEST_BIN="${REPO_DIR}/cv-engine/.venv/bin/pytest"
if [[ ! -x "${PYTEST_BIN}" ]]; then
  PYTEST_BIN="pytest"
fi

PASS_COUNT=0
WARN_COUNT=0
FAIL_COUNT=0
ROWS=()

record() {
  local layer="$1" name="$2" status="$3" detail="$4"
  ROWS+=("| ${layer} | ${name} | ${status} | ${detail} |")
  case "${status}" in
    PASS) PASS_COUNT=$((PASS_COUNT + 1)) ;;
    WARN) WARN_COUNT=$((WARN_COUNT + 1)) ;;
    FAIL) FAIL_COUNT=$((FAIL_COUNT + 1)) ;;
  esac
}

check_port() {
  local name="$1" port="$2" required="$3"
  # lsof cannot see sockets owned by other users (e.g. Homebrew postgres);
  # fall back to a direct TCP connect probe, which proves the same thing.
  if lsof -iTCP:"${port}" -sTCP:LISTEN -P -n >/dev/null 2>&1 \
    || nc -z 127.0.0.1 "${port}" >/dev/null 2>&1; then
    record "L1 探活" "${name} (:${port})" "PASS" "监听正常"
  else
    if [[ "${required}" == "yes" ]]; then
      record "L1 探活" "${name} (:${port})" "FAIL" "未监听（本阶段必需）"
    else
      record "L1 探活" "${name} (:${port})" "WARN" "未监听（Wave 1 拉起）"
    fi
  fi
}

# --- Layer 1: Ports & DB Liveness ---
check_port "PostgreSQL" 5432 "yes"
check_port "cv-engine Go" 18080 "yes"
check_port "Brain FastAPI" 18100 "yes"
check_port "Inference gRPC" 15051 "yes"
check_port "Frontend Vite" 15173 "yes"
if [[ "${STAGE}" == "wave0" ]]; then
  check_port "minna-core 业务 API" 18110 "no"
else
  check_port "minna-core 业务 API" 18110 "yes"
fi

# --- Layer 2: Isolated Domain Tests & Redline Audit ---
export PYTHONPATH="${CORE_DIR}"
if DOM_OUT=$("${PYTEST_BIN}" -q "${CORE_DIR}/tests/domains" 2>&1); then
  SUMMARY=$(echo "${DOM_OUT}" | tail -n 1)
  record "L2 分域+红线" "7 域独立单测 + 安全/脱敏/账本红线" "PASS" "${SUMMARY}"
else
  record "L2 分域+红线" "7 域独立单测 + 安全/脱敏/账本红线" "FAIL" "存在失败用例，请运行 run_domain_tests.sh 排查"
fi

# Static redline scan: ensure _log_latency() in brain/app.py never logs raw query text
if grep -A 8 "_log_latency({" "${CORE_DIR}/minna/brain/app.py" | grep -q "'query':"; then
  record "L2 分域+红线" "Brain 日志零原文静态审计" "FAIL" "检测到 _log_latency 仍在记录原始 query"
else
  record "L2 分域+红线" "Brain 日志零原文静态审计" "PASS" "已使用 query_sha256 脱敏"
fi

# --- Layer 3: L1 -> L2 -> L3 Assembled Integration Ladder ---
if INT_OUT=$("${PYTEST_BIN}" -q "${CORE_DIR}/tests/integration" 2>&1); then
  SUMMARY=$(echo "${INT_OUT}" | tail -n 1)
  record "L3 阶梯总装" "L1纯文本 → L2网页语音 → L3数字人联调" "PASS" "${SUMMARY}"
else
  record "L3 阶梯总装" "L1纯文本 → L2网页语音 → L3数字人联调" "FAIL" "总装联调失败"
fi

# --- Layer 4: Frontend & Playwright Readiness ---
if [[ -d "${REPO_DIR}/cv-engine/frontend/node_modules" ]]; then
  if [[ "${STAGE}" == "wave0" ]]; then
    record "L4 前端/E2E" "Vue 3 依赖与 Playwright 就绪" "PASS" "node_modules 已就绪（Wave 1 起执行 build + Playwright 回归）"
  else
    if (cd "${REPO_DIR}/cv-engine/frontend" && npm run build >/dev/null 2>&1); then
      record "L4 前端/E2E" "Vue 3 生产构建 (vue-tsc + vite)" "PASS" "npm run build 通过"
    else
      record "L4 前端/E2E" "Vue 3 生产构建 (vue-tsc + vite)" "FAIL" "前端构建失败，请检查 TypeScript 报错"
    fi
  fi
else
  record "L4 前端/E2E" "Vue 3 依赖" "FAIL" "缺少 node_modules，请先在 frontend 运行 npm install"
fi

# --- Emit Markdown Health Report ---
{
  echo "# Ask Dr Minna 阶段自动体检报告 (${STAGE})"
  echo ""
  echo "- 生成时间：$(date '+%Y-%m-%d %H:%M:%S')"
  echo "- 汇总：**PASS ${PASS_COUNT}** ｜ **WARN ${WARN_COUNT}** ｜ **FAIL ${FAIL_COUNT}**"
  echo ""
  echo "| 检测层 | 检查项 | 结果 | 详情 |"
  echo "| --- | --- | --- | --- |"
  for r in "${ROWS[@]}"; do
    echo "${r}"
  done
} | tee "${REPORT_FILE}"

echo ""
echo "Report saved to: ${REPORT_FILE}"
if [[ "${FAIL_COUNT}" -gt 0 ]]; then
  exit 1
fi
