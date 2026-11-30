#!/usr/bin/env bash
# Unified 4-window tmux + cc-d Swarm Controller for Ask Dr Minna.
# Windows in tmux session `minna-swarm`:
#   0: main       (Coordinator cc-d)
#   1: worker-be  (Backend / Engine cc-d)
#   2: worker-fe  (Frontend / E2E cc-d)
#   3: ops        (Services & Verification shell)
#
# Usage:
#   ./scripts/swarm_ctl.sh status
#   ./scripts/swarm_ctl.sh dispatch <main|be|fe> "<prompt>"
#   ./scripts/swarm_ctl.sh broadcast "<prompt>"
#   ./scripts/swarm_ctl.sh clear <main|be|fe|all>
#   ./scripts/swarm_ctl.sh verify [wave0|wave1|wave2|wave3|all]
set -euo pipefail

export PATH="/Users/haizhao/.nvm/versions/node/v24.14.0/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
SESSION="minna-swarm"
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"

window_for() {
  case "$1" in
    main|0)          echo "0" ;;
    be|backend|1)    echo "1" ;;
    fe|frontend|2)   echo "2" ;;
    ops|3)           echo "3" ;;
    *) echo "Unknown target: $1 (use main|be|fe|ops)" >&2; exit 2 ;;
  esac
}

send_prompt() {
  local win="$1"
  local msg="$2"
  printf '%s' "$msg" | tmux load-buffer -
  tmux paste-buffer -t "${SESSION}:${win}"
  sleep 0.3
  tmux send-keys -t "${SESSION}:${win}" C-m
  echo "[dispatched] ${SESSION}:${win} <- ${msg:0:80}..."
}

CMD="${1:-status}"
shift || true

case "$CMD" in
  status)
    echo "=== GITHUB OPEN PRS ==="
    (cd "$REPO_DIR" && gh pr list --state open --limit 15 2>&1 || true)
    echo ""
    echo "=== GITHUB OPEN ISSUES ==="
    (cd "$REPO_DIR" && gh issue list --state open --limit 10 2>&1 || true)
    echo ""
    echo "=== TMUX SWARM (${SESSION}: 0=main, 1=worker-be, 2=worker-fe, 3=ops) ==="
    for w in 0 1 2; do
      wname=$(tmux display-message -p -t "${SESSION}:${w}" "#{window_name}" 2>/dev/null || echo "missing")
      echo "--- [${w}: ${wname}] ---"
      tmux capture-pane -t "${SESSION}:${w}" -p 2>/dev/null | grep -v "^$" | tail -n 4 || true
    done
    ;;

  dispatch)
    TARGET="${1:?missing target (main|be|fe)}"
    PROMPT="${2:?missing prompt text}"
    WIN="$(window_for "$TARGET")"
    send_prompt "$WIN" "$PROMPT"
    ;;

  broadcast)
    PROMPT="${1:?missing prompt text}"
    for w in 1 2; do
      send_prompt "$w" "$PROMPT"
    done
    ;;

  clear)
    TARGET="${1:-all}"
    if [[ "$TARGET" == "all" ]]; then
      for w in 1 2; do
        send_prompt "$w" "/clear"
      done
    else
      WIN="$(window_for "$TARGET")"
      send_prompt "$WIN" "/clear"
    fi
    ;;

  verify)
    STAGE="${1:-all}"
    "${REPO_DIR}/minna-core/scripts/verify_stage.sh" "$STAGE"
    ;;

  *)
    echo "Usage: $0 {status|dispatch <main|be|fe> <prompt>|broadcast <prompt>|clear <main|be|fe|all>|verify [stage]}" >&2
    exit 2
    ;;
esac
