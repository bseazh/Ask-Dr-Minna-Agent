#!/usr/bin/env bash
# Wave 5 M7 · daily minute_ledger reconciliation runner (cron / systemd timer friendly).
#
# Wraps minna-core/scripts/reconcile_ledger.py (Spec 10 M2 tool, M7 daily reuse):
#   - runs one read-only reconciliation pass against the configured backend;
#   - tees the structured JSON report to stdout AND to a timestamped file
#     deploy/logs/reconcile-<UTC stamp>.json (deploy/logs/ and *.log are
#     gitignored, so reports never enter the repo);
#   - keeps only the newest --keep reports, pruning older ones;
#   - passes the tool's exit code straight through:
#       0 = ledger consistent | 1 = violations found | 2 = operational error.
#
# Backend comes from MINNA_STORE_BACKEND (memory default) or --backend.
# postgres mode needs MINNA_DATABASE_URL (falls back to the module default).
# Credentials stay in the environment / /etc/minna/env — never on the command line.
#
# Usage:
#   ./daily_reconcile.sh                      # MINNA_STORE_BACKEND or memory
#   ./daily_reconcile.sh --backend postgres
#   ./daily_reconcile.sh --dry-run            # print the plan, run nothing
#   ./daily_reconcile.sh --keep 14
set -euo pipefail

BACKEND="${MINNA_STORE_BACKEND:-memory}"
BACKEND_FROM_ENV=1
DRY_RUN=0
KEEP=30

while [ $# -gt 0 ]; do
  case "$1" in
    --backend) BACKEND="${2:?--backend needs a value}"; BACKEND_FROM_ENV=0; shift ;;
    --keep) KEEP="${2:?--keep needs a value}"; shift ;;
    --dry-run) DRY_RUN=1 ;;
    --help|-h) sed -n '2,26p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option: $1 (see --help)" >&2; exit 2 ;;
  esac
  shift
done

case "$BACKEND" in
  memory|postgres) ;;
  *) echo "invalid --backend '$BACKEND' (memory|postgres)" >&2; exit 2 ;;
esac
case "$KEEP" in
  ''|*[!0-9]*) echo "invalid --keep '$KEEP' (positive integer)" >&2; exit 2 ;;
esac

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RECONCILE="$REPO_DIR/minna-core/scripts/reconcile_ledger.py"
VENV_PY="$REPO_DIR/minna-core/.venv/bin/python"
LOG_DIR="$REPO_DIR/deploy/logs"
STAMP="$(date -u +%Y%m%d-%H%M%S)"
LOG_FILE="$LOG_DIR/reconcile-$STAMP.json"

if [ -x "$VENV_PY" ]; then PYTHON_BIN="$VENV_PY"; else PYTHON_BIN="$(command -v python3 || true)"; fi

failfast() { echo "[daily_reconcile] $1" >&2; exit 2; }

[ -f "$RECONCILE" ] || failfast "reconcile tool not found: $RECONCILE"
[ -n "$PYTHON_BIN" ] || failfast "no python3 available"
[ -x "$PYTHON_BIN" ] || failfast "python not executable: $PYTHON_BIN"

CMD_ENV="MINNA_STORE_BACKEND=$BACKEND"
CMD="$PYTHON_BIN $RECONCILE --backend $BACKEND"

if [ "$DRY_RUN" = "1" ]; then
  cat <<EOF
[DRY-RUN] daily_reconcile plan — nothing will be executed:
  script    : ${RECONCILE#$REPO_DIR/} (exists)
  python    : $PYTHON_BIN
  backend   : $BACKEND ($([ "$BACKEND_FROM_ENV" = 1 ] && echo "from MINNA_STORE_BACKEND" || echo "from --backend"))
  postgres  : MINNA_DATABASE_URL $([ -n "${MINNA_DATABASE_URL:-}" ] && echo "set in env" || echo "not set (module default DSN applies)")
  log file  : ${LOG_FILE#$REPO_DIR/} (dir $([ -d "$LOG_DIR" ] && echo exists || echo "missing -> will be created"))
  retention : keep newest $KEEP report(s) in ${LOG_DIR#$REPO_DIR/}
  command   : cd ${REPO_DIR}/minna-core && $CMD_ENV $CMD
  exit codes: 0=consistent 1=violations 2=operational error
[DRY-RUN] plan ok. Exit code 0 (= nothing ran, nothing failed).
EOF
  exit 0
fi

mkdir -p "$LOG_DIR"

# The tool imports the `minna` package: run with minna-core as cwd AND on
# PYTHONPATH (sys.path[0] is the script's own dir, not the project root).
# The tool already prints one structured JSON report on stdout (violations /
# operational errors included), so tee captures the full report either way.
set +e
cd "$REPO_DIR/minna-core"
PYTHONPATH="$REPO_DIR/minna-core${PYTHONPATH:+:$PYTHONPATH}" \
  MINNA_STORE_BACKEND="$BACKEND" "$PYTHON_BIN" "$RECONCILE" --backend "$BACKEND" 2>&1 | tee "$LOG_FILE"
RC=${PIPESTATUS[0]}
set -e

# Retention: keep the newest $KEEP reports, prune older ones.
ls -1t "$LOG_DIR"/reconcile-*.json 2>/dev/null | tail -n +$((KEEP + 1)) | while IFS= read -r old; do
  rm -f "$old"
done

if [ "$RC" -eq 0 ]; then
  echo "[daily_reconcile] consistent -> report: ${LOG_FILE#$REPO_DIR/}"
else
  echo "[daily_reconcile] FAILED rc=$RC -> report: ${LOG_FILE#$REPO_DIR/}" >&2
fi
exit "$RC"
