#!/usr/bin/env bash
# Unified tmux + cc-d Swarm Controller for Ask Dr Minna.
# Works directly on headless server (haizhao) inside /Users/haizhao/project/Ask-Dr-Minna-Agent.
#
# Usage:
#   ./scripts/swarm_ctl.sh status
#   ./scripts/swarm_ctl.sh dispatch <main|b|c|d|e|f> "<prompt>"
#   ./scripts/swarm_ctl.sh broadcast "<prompt>"
#   ./scripts/swarm_ctl.sh clear <main|b|c|d|e|f|all>
#   ./scripts/swarm_ctl.sh verify [wave0|wave1|wave2|wave3|all]
set -euo pipefail

export PATH="/Users/haizhao/.nvm/versions/node/v24.14.0/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
SESSION="minna-swarm"
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"

window_for() {
  case "$1" in
    main|a|0) echo "0" ;;
    b|kb|3)   echo "3" ;;
    c|auth|4) echo "4" ;;
    d|call|5) echo "5" ;;
    e|plan|6) echo "6" ;;
    f|safe|7) echo "7" ;;
    *) echo "Unknown target: $1 (use main|b|c|d|e|f)" >&2; exit 2 ;;
  esac
}

send_prompt() {
  local win="$1"
  local msg="$2"
  # Use tmux load-buffer + paste-buffer to handle multi-line & Chinese text cleanly.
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
    echo "=== TMUX SWARM AGENTS (${SESSION}) ==="
    for w in 0 3 4 5 6 7; do
      wname=$(tmux display-message -p -t "${SESSION}:${w}" "#{window_name}" 2>/dev/null || echo "missing")
      echo "--- [${w}: ${wname}] ---"
      tmux capture-pane -t "${SESSION}:${w}" -p 2>/dev/null | grep -v "^$" | tail -n 5 || true
    done
    ;;

  dispatch)
    TARGET="${1:?missing target (main|b|c|d|e|f)}"
    PROMPT="${2:?missing prompt text}"
    WIN="$(window_for "$TARGET")"
    send_prompt "$WIN" "$PROMPT"
    ;;

  broadcast)
    PROMPT="${1:?missing prompt text}"
    for w in 3 4 5 6 7; do
      send_prompt "$w" "$PROMPT"
    done
    ;;

  clear)
    TARGET="${1:-all}"
    if [[ "$TARGET" == "all" ]]; then
      for w in 3 4 5 6 7; do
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
    echo "Usage: $0 {status|dispatch <target> <prompt>|broadcast <prompt>|clear <target|all>|verify [stage]}" >&2
    exit 2
    ;;
esac
