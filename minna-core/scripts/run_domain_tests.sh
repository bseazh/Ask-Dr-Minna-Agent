#!/usr/bin/env bash
# Run isolated domain tests or full L1->L2->L3 assembled integration tests.
# Usage:
#   ./scripts/run_domain_tests.sh all
#   ./scripts/run_domain_tests.sh auth_consent | catalog | knowledge | sessions_ledger | plans_reports |
#       safety_admin | brain | integration | admin_users | memory_commit | parent_requests |
#       session_center | survey_eval
#   ./scripts/run_domain_tests.sh accounts   # 账号包回归（WP2 落地后自动生效）
# `all` covers domains + integration + security + scripts: the full gate.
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
export MINNA_DATABASE_URL="${MINNA_DATABASE_URL:-postgresql+psycopg://postgres@127.0.0.1:5432/minna_test}"
if [[ "${MINNA_DATABASE_URL}" == *"/minna_dev"* ]]; then
  echo "Refusing to run tests against minna_dev: fixtures wipe all business tables." >&2
  exit 2
fi

case "$TARGET" in
  brain)           "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_brain_context_assembler.py" \
    "${ROOT_DIR}/tests/domains/test_brain_guardrails.py" \
    "${ROOT_DIR}/tests/domains/test_brain_guideline_router.py" \
    "${ROOT_DIR}/tests/domains/test_brain_knowledge_deep.py" \
    "${ROOT_DIR}/tests/domains/test_brain_lang_and_degrade.py" \
    "${ROOT_DIR}/tests/domains/test_brain_leak_redline.py" \
    "${ROOT_DIR}/tests/domains/test_brain_memory.py" \
    "${ROOT_DIR}/tests/domains/test_brain_return_visit.py" \
    "${ROOT_DIR}/tests/domains/test_brain_state_machine.py" \
    "${ROOT_DIR}/tests/domains/test_brain_summary_channel.py" ;;
  auth_consent)    "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_auth_consent.py" ;;
  catalog)         "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_catalog.py" ;;
  knowledge)       "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_knowledge.py" ;;
  sessions_ledger) "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_sessions_ledger.py" ;;
  plans_reports)   "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_plans_reports.py" ;;
  safety_admin)    "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_safety_admin.py" ;;
  admin_users)     "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_admin_users_and_video_upload.py" ;;
  memory_commit)   "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_memory_commit.py" ;;
  parent_requests) "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_parent_requests.py" ;;
  session_center)  "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_session_center.py" ;;
  survey_eval)     "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains/test_survey_eval.py" ;;
  integration)     "$PYTEST_BIN" -v "${ROOT_DIR}/tests/integration/test_e2e_ladder.py" ;;
  accounts)
    # Account-package regression (WP2). Files land with the work; only existing
    # ones are collected so the target is runnable before WP2 merges.
    ACCOUNT_FILES=()
    for f in \
      "${ROOT_DIR}/tests/security/test_auth_entry_hardening.py" \
      "${ROOT_DIR}/tests/domains/test_invites.py" \
      "${ROOT_DIR}/tests/domains/test_auth_consent.py"; do
      [[ -f "$f" ]] && ACCOUNT_FILES+=("$f")
    done
    if [[ "${#ACCOUNT_FILES[@]}" -eq 0 ]]; then
      echo "No account-package test files exist yet (WP2 not merged)." >&2
      exit 3
    fi
    "$PYTEST_BIN" -v "${ACCOUNT_FILES[@]}" ;;
  all)
    echo "=== Step 1: Isolated Domain Tests (7 domains) ==="
    "$PYTEST_BIN" -v "${ROOT_DIR}/tests/domains"
    echo "=== Step 2: Assembled L1 -> L2 -> L3 Integration Ladder ==="
    "$PYTEST_BIN" -v "${ROOT_DIR}/tests/integration"
    echo "=== Step 3: Security Regression (A11: security tests in the default gate) ==="
    "$PYTEST_BIN" -v "${ROOT_DIR}/tests/security"
    echo "=== Step 4: Release & Gate Script Tests ==="
    "$PYTEST_BIN" -v "${ROOT_DIR}/tests/scripts"
    ;;
  *)
    echo "Unknown target: $TARGET" >&2
    exit 2
    ;;
esac
