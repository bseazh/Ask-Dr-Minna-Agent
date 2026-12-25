#!/usr/bin/env bash
# Wave5-M4 backup/restore drill: prove that a pg_dump of minna_dev can be
# restored into a scratch database with identical per-table row counts, then
# drop the scratch database and verify it is really gone.
#
# Usage:
#   ./pg_backup_restore_drill.sh                 # real drill (dump -> restore -> compare -> cleanup)
#   ./pg_backup_restore_drill.sh --dry-run       # read-only preflight, no dump file, no scratch DB
#   ./pg_backup_restore_drill.sh --report FILE   # additionally write a Markdown per-table report
#   ./pg_backup_restore_drill.sh --restore-from FILE
#                                                # skip the dump stage: restore the given dump file
#                                                # (integrity prechecked with `pg_restore -l` first)
#
# Environment overrides (defaults match the local dev stack):
#   PG_BIN=/opt/homebrew/opt/postgresql@16/bin
#   PG_HOST=127.0.0.1 PG_PORT=5432 PG_USER=postgres
#   SRC_DB=minna_dev TEST_DB=minna_restore_test
set -euo pipefail

PG_BIN="${PG_BIN:-/opt/homebrew/opt/postgresql@16/bin}"
PG_HOST="${PG_HOST:-127.0.0.1}"
PG_PORT="${PG_PORT:-5432}"
PG_USER="${PG_USER:-postgres}"
SRC_DB="${SRC_DB:-minna_dev}"
TEST_DB="${TEST_DB:-minna_restore_test}"

export PGHOST="${PG_HOST}" PGPORT="${PG_PORT}" PGUSER="${PG_USER}"

DRY_RUN=false
REPORT_FILE=""
RESTORE_FROM=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN=true ;;
    --report)
      [[ $# -ge 2 ]] || { echo "--report requires a file argument" >&2; exit 2; }
      REPORT_FILE="$2"; shift ;;
    --report=*) REPORT_FILE="${1#--report=}" ;;
    --restore-from)
      [[ $# -ge 2 ]] || { echo "--restore-from requires a file argument" >&2; exit 2; }
      RESTORE_FROM="$2"; shift ;;
    --restore-from=*) RESTORE_FROM="${1#--restore-from=}" ;;
    *) echo "Unknown argument: ${1} (supported: --dry-run, --report FILE, --restore-from FILE)" >&2; exit 2 ;;
  esac
  shift
done

# DUMP_FILE is what the restore stage reads. With --restore-from it is the
# caller's file and must NEVER be deleted by the trap; without it, it is our
# own mktemp dump, which the trap cleans up.
TMP_DUMP_FILE="$(mktemp -t minna_drill.XXXXXX)"
DUMP_FILE="${TMP_DUMP_FILE}"
if [[ -n "${RESTORE_FROM}" ]]; then DUMP_FILE="${RESTORE_FROM}"; fi
trap 'rm -f "${TMP_DUMP_FILE}"; if [[ "${DB_CREATED:-false}" == "true" ]]; then "${PG_BIN}/dropdb" --if-exists "${TEST_DB}" >/dev/null 2>&1 || true; fi' EXIT

PSQL=("${PG_BIN}/psql")
TABLES=()
PASS_COUNT=0
FAIL_COUNT=0
REPORT_ROWS=()

fail() { echo "[FAIL] $*" >&2; exit 1; }

sql_scalar() { # sql_scalar <db> <sql>
  "${PSQL[@]}" -d "$1" -At -c "$2"
}

preflight() {
  echo "=== [1/7] Preflight ==="
  local tool
  for tool in pg_dump pg_restore psql createdb dropdb; do
    [[ -x "${PG_BIN}/${tool}" ]] || fail "missing ${tool} in ${PG_BIN}"
  done
  echo "tools: pg_dump/pg_restore/psql/createdb/dropdb OK (${PG_BIN})"

  local server_version
  server_version="$(sql_scalar "${SRC_DB}" "SHOW server_version")" \
    || fail "cannot connect to source DB ${SRC_DB} at ${PG_HOST}:${PG_PORT} as ${PG_USER}"
  echo "source DB ${SRC_DB}: server_version=${server_version}"

  local dump_version
  dump_version="$("${PG_BIN}/pg_dump" --version | awk '{print $3}')"
  echo "pg_dump version=${dump_version}"

  local exists
  exists="$(sql_scalar postgres "SELECT count(*) FROM pg_database WHERE datname='${TEST_DB}'")"
  if [[ "${exists}" != "0" ]]; then
    echo "note: leftover scratch DB ${TEST_DB} exists; it will be dropped before restore"
  fi
}

collect_source_tables() {
  echo "=== [2/7] Source table inventory ==="
  local list
  list="$(sql_scalar "${SRC_DB}" "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")" \
    || fail "cannot list tables in ${SRC_DB}"
  # bash 3.2 (macOS default) has no mapfile; the read loop is equivalent.
  while IFS= read -r line; do TABLES+=("${line}"); done <<< "${list}"
  echo "public tables in ${SRC_DB}: ${#TABLES[@]}"
}

emit_report_row() { # emit_report_row <table> <src_rows> <dst_rows-or-dash> <verdict>
  REPORT_ROWS+=("| $1 | $2 | $3 | $4 |")
}

dry_run_only() {
  echo ""
  echo "=== DRY RUN (no dump written, no scratch DB created) ==="
  echo "would execute:"
  echo "  1. ${PG_BIN}/pg_dump -Fc -h ${PG_HOST} -p ${PG_PORT} -U ${PG_USER} -d ${SRC_DB} -f <tmpdump>"
  echo "  2. ${PG_BIN}/dropdb --if-exists ${TEST_DB}   # leftover defense"
  echo "  3. ${PG_BIN}/createdb -h ${PG_HOST} -p ${PG_PORT} -U ${PG_USER} ${TEST_DB}"
  echo "  4. ${PG_BIN}/pg_restore -h ${PG_HOST} -p ${PG_PORT} -U ${PG_USER} -d ${TEST_DB} --no-owner <tmpdump>"
  echo "  5. per-table row-count comparison (${#TABLES[@]} tables listed above)"
  echo "  6. ${PG_BIN}/dropdb --if-exists ${TEST_DB} + pg_database recheck"
  echo ""
  echo "--- source row counts that would be compared ---"
  printf '| %-24s | %10s |\n' "table" "src_rows"
  local t r
  for t in "${TABLES[@]}"; do
    r="$(sql_scalar "${SRC_DB}" "SELECT count(*) FROM \"${t}\"")"
    printf '| %-24s | %10s |\n' "${t}" "${r}"
  done
  echo "dry-run OK"
}

main() {
  preflight
  collect_source_tables

  if [[ "${DRY_RUN}" == "true" ]]; then
    dry_run_only
    return 0
  fi

  echo "=== [3/7] Dump stage ==="
  local dump_start dump_end dump_secs dump_bytes
  dump_start=$(date +%s)
  if [[ -n "${RESTORE_FROM}" ]]; then
    # D-F24-1: restore-from flow. Integrity-precheck the provided file BEFORE
    # any restore attempt (and before the scratch DB is created) so a corrupt
    # backup is rejected with its own wording instead of a mid-restore failure.
    echo "restore source (--restore-from): ${DUMP_FILE} (dump stage skipped)"
    "${PG_BIN}/pg_restore" -l "${DUMP_FILE}" >/dev/null 2>&1 \
      || fail "dump integrity check failed (pg_restore -l)"
    echo "dump integrity OK (pg_restore -l)"
    dump_secs=0
  else
    echo "pg_dump ${SRC_DB} (custom format)"
    "${PG_BIN}/pg_dump" -Fc -h "${PG_HOST}" -p "${PG_PORT}" -U "${PG_USER}" -d "${SRC_DB}" -f "${DUMP_FILE}" \
      || fail "pg_dump failed"
    dump_end=$(date +%s)
    dump_secs=$((dump_end - dump_start))
  fi
  dump_bytes=$(wc -c < "${DUMP_FILE}" | tr -d ' ')
  echo "dump OK: ${DUMP_FILE} (${dump_bytes} bytes, ${dump_secs}s)"

  echo "=== [4/7] Recreate scratch DB ${TEST_DB} ==="
  "${PG_BIN}/dropdb" --if-exists -h "${PG_HOST}" -p "${PG_PORT}" -U "${PG_USER}" "${TEST_DB}"
  "${PG_BIN}/createdb" -h "${PG_HOST}" -p "${PG_PORT}" -U "${PG_USER}" -T template0 "${TEST_DB}" \
    || fail "createdb ${TEST_DB} failed"
  DB_CREATED=true
  echo "scratch DB ${TEST_DB} created"

  echo "=== [5/7] pg_restore into ${TEST_DB} ==="
  "${PG_BIN}/pg_restore" -h "${PG_HOST}" -p "${PG_PORT}" -U "${PG_USER}" -d "${TEST_DB}" --no-owner "${DUMP_FILE}" \
    || fail "pg_restore failed"
  echo "restore OK"

  echo "=== [6/7] Per-table row-count comparison ==="
  local t src_rows dst_rows verdict
  local restored_tables
  restored_tables="$(sql_scalar "${TEST_DB}" "SELECT count(*) FROM pg_tables WHERE schemaname='public'")"
  printf '| %-24s | %10s | %10s | %-6s |\n' "table" "src_rows" "rest_rows" "result"
  printf '| %-24s | %10s | %10s | %-6s |\n' "------------------------" "----------" "----------" "------"
  for t in "${TABLES[@]}"; do
    src_rows="$(sql_scalar "${SRC_DB}" "SELECT count(*) FROM \"${t}\"")"
    dst_rows="$(sql_scalar "${TEST_DB}" "SELECT count(*) FROM \"${t}\"")" \
      || { emit_report_row "${t}" "${src_rows}" "ERROR" "FAIL"; FAIL_COUNT=$((FAIL_COUNT + 1)); continue; }
    if [[ "${src_rows}" == "${dst_rows}" ]]; then
      verdict=PASS
      PASS_COUNT=$((PASS_COUNT + 1))
    else
      verdict=FAIL
      FAIL_COUNT=$((FAIL_COUNT + 1))
    fi
    printf '| %-24s | %10s | %10s | %-6s |\n' "${t}" "${src_rows}" "${dst_rows}" "${verdict}"
    emit_report_row "${t}" "${src_rows}" "${dst_rows}" "${verdict}"
  done
  echo "restored public table count: ${restored_tables} (source: ${#TABLES[@]})"
  [[ "${restored_tables}" == "${#TABLES[@]}" ]] \
    || fail "table count mismatch: restored ${restored_tables} vs source ${#TABLES[@]}"

  echo "=== [7/7] Drop scratch DB and recheck ==="
  "${PG_BIN}/dropdb" -h "${PG_HOST}" -p "${PG_PORT}" -U "${PG_USER}" "${TEST_DB}" \
    || fail "dropdb ${TEST_DB} failed"
  DB_CREATED=false
  local remain
  remain="$(sql_scalar postgres "SELECT count(*) FROM pg_database WHERE datname='${TEST_DB}'")"
  if [[ "${remain}" == "0" ]]; then
    echo "scratch DB ${TEST_DB} dropped and confirmed absent (pg_database count=0)"
  else
    fail "scratch DB ${TEST_DB} still exists after dropdb"
  fi

  echo ""
  echo "=== Drill summary ==="
  echo "tables compared : ${#TABLES[@]}"
  echo "row-count PASS  : ${PASS_COUNT}"
  echo "row-count FAIL  : ${FAIL_COUNT}"
  echo "table count eq  : ${restored_tables} == ${#TABLES[@]}"
  echo "cleanup         : ${TEST_DB} absent"
  echo "dump size       : ${dump_bytes} bytes (${dump_secs}s dump time)"

  if [[ -n "${REPORT_FILE}" ]]; then
    write_report "${dump_bytes}" "${dump_secs}" "${restored_tables}"
    echo "report written  : ${REPORT_FILE}"
  fi

  [[ "${FAIL_COUNT}" == "0" ]] || fail "${FAIL_COUNT} table(s) row count mismatch"
  echo "RESULT: PASS"
}

write_report() { # write_report <dump_bytes> <dump_secs> <restored_tables>
  {
    echo "# M4 备份恢复演练（pg_backup_restore_drill.sh）"
    echo ""
    echo "- 执行时间：$(date '+%Y-%m-%d %H:%M:%S')"
    echo "- 源库：${SRC_DB} @ ${PG_HOST}:${PG_PORT}（服务器版本见 preflight 输出）"
    echo "- dump 格式：pg_dump -Fc（custom），大小 ${1} bytes，耗时 ${2}s"
    echo "- 还原库：${TEST_DB}（临时库，已 dropdb 清理并复查不存在）"
    echo "- 还原表数：${3}（源 ${#TABLES[@]}）"
    echo ""
    echo "| 表名 | 源库行数 | 还原库行数 | 结果 |"
    echo "| --- | --- | --- | --- |"
    for r in "${REPORT_ROWS[@]}"; do echo "${r}"; done
    echo ""
    echo "汇总：**PASS ${PASS_COUNT} / FAIL ${FAIL_COUNT}**（共 ${#TABLES[@]} 表）"
  } > "${REPORT_FILE}"
}

main
