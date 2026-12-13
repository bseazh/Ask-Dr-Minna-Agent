#!/usr/bin/env bash
# FR-008: one command that runs every check and leaves a timestamped report.
# It always runs to the end; a failed step is recorded as FAIL, never hidden.
set -uo pipefail

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
CORE_DIR="${REPO_DIR}/minna-core"
FRONTEND_DIR="${REPO_DIR}/cv-engine/frontend"
REPORT_DIR="${REPO_DIR}/docs/reports/checks"
PYTHON_BIN="${PYTHON_BIN:-python3}"
STAMP="$(date '+%Y%m%d-%H%M%S')"
mkdir -p "$REPORT_DIR"
REPORT_FILE="${REPORT_DIR}/check_${STAMP}.md"

PASS_COUNT=0
FAIL_COUNT=0
SKIP_COUNT=0
ROWS=()
DETAILS=()

count_from() {
  local output="$1" pattern="$2"
  printf '%s\n' "$output" | grep -oE "[0-9]+ ${pattern}" | tail -n 1 | grep -oE '[0-9]+' || true
}

record() {
  local name="$1" status="$2" passed="$3" skipped="$4" failed="$5" seconds="$6" detail="$7"
  ROWS+=("| ${name} | ${status} | ${passed} | ${skipped} | ${failed} | ${seconds}s | ${detail} |")
  case "$status" in
    PASS) PASS_COUNT=$((PASS_COUNT + 1)) ;;
    FAIL) FAIL_COUNT=$((FAIL_COUNT + 1)) ;;
    SKIP) SKIP_COUNT=$((SKIP_COUNT + 1)) ;;
  esac
}

run_step() {
  local name="$1"
  shift
  local started finished rc passed skipped failed status output
  started="$(date +%s)"
  output="$("$@" 2>&1)"
  rc=$?
  finished="$(date +%s)"
  passed="$(count_from "$output" passed)"
  skipped="$(count_from "$output" skipped)"
  failed="$(count_from "$output" failed)"
  [[ -z "$passed" ]] && passed=0
  [[ -z "$skipped" ]] && skipped=0
  [[ -z "$failed" ]] && failed=0
  if [[ "$rc" -eq 0 ]]; then status=PASS; else status=FAIL; fi
  record "$name" "$status" "$passed" "$skipped" "$failed" "$((finished - started))" "exit=${rc}"
  DETAILS+=("### ${name} (exit ${rc})" "" '```text')
  while IFS= read -r line; do
    DETAILS+=("$line")
  done < <(printf '%s\n' "$output" | tail -n 25)
  DETAILS+=('```' "")
}

echo "=== FR-008 一键体检 → ${REPORT_FILE} ==="

run_step "重新生成协议代码" make -C "${REPO_DIR}/cv-engine" proto
run_step "引擎与前端构建" make -C "${REPO_DIR}/cv-engine" build
run_step "引擎与推理服务测试" make -C "${REPO_DIR}/cv-engine" test

# Phase 4 / FR-016: PostgreSQL is the only store backend, so the test database
# must be reachable before this step can run. An unset variable no longer skips
# the step silently (that read as green): fall back to the dedicated test
# database so an unreachable/missing test database records a real FAIL and the
# script exits non-zero.
export MINNA_DATABASE_URL="${MINNA_DATABASE_URL:-postgresql+psycopg://postgres@127.0.0.1:5432/minna_test}"
run_step "业务与大脑测试（数据库后端）" env PYTEST_BIN="${PYTEST_BIN:-}" \
  bash "${CORE_DIR}/scripts/run_domain_tests.sh" all

if [[ -n "${DOMAIN_PYTEST_BIN:-${PYTEST_BIN:-}}" ]]; then
  run_step "发布检查脚本测试" env PYTHONPATH="${CORE_DIR}" \
    "${DOMAIN_PYTEST_BIN:-${PYTEST_BIN}}" -q "${CORE_DIR}/tests/scripts"
else
  run_step "发布检查脚本测试" env PYTHONPATH="${CORE_DIR}" \
    "${REPO_DIR}/cv-engine/.venv/bin/pytest" -q "${CORE_DIR}/tests/scripts"
fi
run_step "语音接待程序测试" bash -c \
  "cd '${REPO_DIR}/cv-engine' && '${PYTHON_BIN}' -m pytest -q voice-agent/tests"
run_step "前端类型检查" bash -c "cd '${FRONTEND_DIR}' && npm run type-check"
run_step "前端构建" bash -c "cd '${FRONTEND_DIR}' && npm run build"

if [[ -n "${MINNA_PREFLIGHT_ENV_FILE:-}" ]]; then
  run_step "发布红线检查" bash "${REPO_DIR}/scripts/preflight_redlines.sh" \
    --env-file "${MINNA_PREFLIGHT_ENV_FILE}"
else
  skip_step "发布红线检查" "MINNA_PREFLIGHT_ENV_FILE 未设置；未提供预发环境配置"
fi

{
  echo "# 一键体检报告 (${STAMP})"
  echo ""
  echo "- 生成时间：$(date '+%Y-%m-%d %H:%M:%S')"
  echo "- 汇总：**PASS ${PASS_COUNT}** ｜ **FAIL ${FAIL_COUNT}** ｜ **SKIP ${SKIP_COUNT}**"
  echo "- 说明：数据库后端固定指向测试库（可用 MINNA_DATABASE_URL 覆盖）；测试库不可达时该步记 FAIL，脚本退出非 0。"
  echo ""
  echo "| 步骤 | 状态 | 通过 | 跳过 | 失败 | 耗时 | 说明 |"
  echo "| --- | --- | --- | --- | --- | --- | --- |"
  for row in "${ROWS[@]}"; do echo "$row"; done
  echo ""
  echo "## 输出摘要"
  echo ""
  for block in "${DETAILS[@]}"; do echo "$block"; done
} > "$REPORT_FILE"

echo "=== 汇总: PASS ${PASS_COUNT} / FAIL ${FAIL_COUNT} / SKIP ${SKIP_COUNT} ==="
echo "报告: ${REPORT_FILE}"
if [[ "$FAIL_COUNT" -gt 0 ]]; then
  exit 1
fi
exit 0
