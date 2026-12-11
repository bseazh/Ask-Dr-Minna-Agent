#!/usr/bin/env bash
# Run isolated domain tests or full L1->L2->L3 assembled integration tests.
# Usage:
#   ./scripts/run_domain_tests.sh all
#   ./scripts/run_domain_tests.sh auth_consent | catalog | knowledge | sessions_ledger | plans_reports | safety_admin | brain | integration
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PYTEST_BIN="${PYTEST_BIN:-${ROOT_DIR}/../cv-engine/.venv/bin/pytest}"
if [[ ! -x "$PYTEST_BIN" ]]; then
  PYTEST_BIN="pytest"
fi

TARGET="${1:-all}"
export PYTHONPATH="${ROOT_DIR}"
# Phase 4 / FR-016: there is no in-memory backend any more, so every run needs
# the test database. Override MINNA_DATABASE_URL to point somewhere else.
export MINNA_DATABASE_URL="${MINNA_DATABASE_URL:-postgresql+psycopg://localhost:5432/minna_test}"

case "$TARGET" in
  brain)           "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_brain_context_assembler.py" \
    "${ROOT_DIR}/tests/domains/test_brain_guardrails.py" \
    "${ROOT_DIR}/tests/domains/test_brain_guideline_router.py" \
    "${ROOT_DIR}/tests/domains/test_brain_knowledge_deep.py" \
    "${ROOT_DIR}/tests/domains/test_brain_leak_redline.py" \
    "${ROOT_DIR}/tests/domains/test_brain_memory.py" \
    "${ROOT_DIR}/tests/domains/test_brain_state_machine.py" \
    "${ROOT_DIR}/tests/domains/test_brain_summary_channel.py" ;;
  auth_consent)    "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_auth_consent.py" ;;
  catalog)         "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_catalog.py" ;;
  knowledge)       "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_knowledge.py" ;;
  sessions_ledger) "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_sessions_ledger.py" ;;
  plans_reports)   "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_plans_reports.py" ;;
  safety_admin)    "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_safety_admin.py" ;;
  integration)     "$PYTEST_BIN" -v "${ROOT_DIR}/tests/integration/test_e2e_ladder.py" ;;
  all)
    echo "=== Step 1: Isolated Domain Tests (7 domains) ==="
    "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains"
    echo "=== Step 2: Assembled L1 -> L2 -> L3 Integration Ladder ==="
    "$PYTEST_BIN" -v "${ROOT_DIR}/tests/integration"
    ;;
  *)
    echo "Unknown target: $TARGET" >&2
    exit 2
    ;;
esac
