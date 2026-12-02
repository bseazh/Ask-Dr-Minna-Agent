#!/usr/bin/env bash
# Unified tmux + cc-d Swarm Controller for Ask Dr Minna.
#
# Two swarm shapes:
#   full       (macOS dev hosts): 0:main 1:worker-be 2:worker-fe 3:ops
#   cloud-lite (Linux 4C4G hosts):   0:main 1:ops
#              be/fe dispatches are routed to window 0 serially - the cloud
#              never runs three claude processes in parallel.
#
# Usage (local):
#   ./scripts/swarm_ctl.sh status
#   ./scripts/swarm_ctl.sh dispatch <main|be|fe|ops> "<prompt>"
#   ./scripts/swarm_ctl.sh broadcast "<prompt>"
#   ./scripts/swarm_ctl.sh clear <main|be|fe|all>
#   ./scripts/swarm_ctl.sh verify [wave0|wave1|wave2|wave3|all]
# Usage (cloud passthrough - runs the same script on 134.175.154.244):
#   ./scripts/swarm_ctl.sh --cloud status
#   ./scripts/swarm_ctl.sh --cloud dispatch main "<prompt>"
#   ./scripts/swarm_ctl.sh --cloud bootstrap
#
# Environment:
#   SWARM_MODE   full|cloud-lite  (default: Darwin -> full, Linux -> cloud-lite)
#   MINNA_CLOUD  user@host        (default: ubuntu@134.175.154.244)
#   MINNA_CLOUD_KEY                   ssh key path (default: repo-adjacent
#                                     private-workspace/tencent-deploy)
set -euo pipefail

SESSION="minna-swarm"
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"

# --- PATH discovery (adaptive across Mac haizhao and Linux cloud) ----------
shopt -s nullglob
for cand in "$HOME"/.nvm/versions/node/*/bin /opt/homebrew/bin /usr/local/bin "$HOME/.local/bin"; do
  case ":$PATH:" in
    *":$cand:"*) ;;
    *) PATH="$cand:$PATH" ;;
  esac
done
shopt -u nullglob
# `for` over globs that may not match: re-enable strict mode untouched.
if [ -s "$HOME/.nvm/nvm.sh" ]; then
  # shellcheck disable=SC1091
  . "$HOME/.nvm/nvm.sh" >/dev/null 2>&1 || true
fi

swarm_mode() {
  if [ -n "${SWARM_MODE:-}" ]; then echo "$SWARM_MODE"; return; fi
  if [ "$(uname -s)" = "Darwin" ]; then echo "full"; else echo "cloud-lite"; fi
}

MODE="$(swarm_mode)"

# --- cloud passthrough ------------------------------------------------------
CLOUD="${MINNA_CLOUD:-ubuntu@134.175.154.244}"
CLOUD_KEY="${MINNA_CLOUD_KEY:-}"
if [ -z "$CLOUD_KEY" ]; then
  for cand in "$REPO_DIR/../private-workspace/tencent-deploy" "$HOME/project/minna/private-workspace/tencent-deploy" "$REPO_DIR/private-workspace/tencent-deploy"; do
    [ -f "$cand" ] && CLOUD_KEY="$cand" && break
  done
fi

run_cloud() {
  shift # drop --cloud
  local ssh_opts=(-o BatchMode=yes)
  [ -n "$CLOUD_KEY" ] && ssh_opts+=(-i "$CLOUD_KEY")
  local remote_cmd="cd /home/ubuntu/Project/Ask-Dr-Minna-Agent-code && ./scripts/swarm_ctl.sh"
  exec ssh "${ssh_opts[@]}" -t "$CLOUD" "$remote_cmd $*"
}

if [ "${1:-}" = "--cloud" ]; then
  run_cloud "$@"
fi

window_for() {
  local target="$1"
  if [ "$MODE" = "cloud-lite" ]; then
    # cloud-lite: route heavy workers to the single main window (serial safe).
    case "$target" in
      main|0)          echo "0" ;;
      ops|1)           echo "1" ;;
      be|backend|fe|frontend) echo "0" ;;
      *) echo "Unknown target: $target (use main|be|fe|ops)" >&2; exit 2 ;;
    esac
    return
  fi
  case "$target" in
    main|0)          echo "0" ;;
    be|backend|1)    echo "1" ;;
    fe|frontend|2)   echo "2" ;;
    ops|3)           echo "3" ;;
    *) echo "Unknown target: $target (use main|be|fe|ops)" >&2; exit 2 ;;
  esac
}

send_prompt() {
  local win="$1"
  local msg="$2"
  printf '%s' "$msg" | tmux load-buffer -
  # -p = bracketed paste: long/CJK prompts arrive intact in claude's Ink TUI;
  # plain paste truncated mid-string on the cloud host.
  tmux paste-buffer -p -t "${SESSION}:${win}"
  sleep 1
  tmux send-keys -t "${SESSION}:${win}" C-m
  echo "[dispatched] ${SESSION}:${win} <- ${msg:0:80}..."
}

CMD="${1:-status}"
shift || true

case "$CMD" in
  status)
    echo "=== SWARM MODE: ${MODE} ==="
    if [ "$MODE" = "full" ]; then
      echo "=== GITHUB OPEN PRS ==="
      (cd "$REPO_DIR" && gh pr list --state open --limit 15 2>&1 || true)
      echo ""
      echo "=== GITHUB OPEN ISSUES ==="
      (cd "$REPO_DIR" && gh issue list --state open --limit 10 2>&1 || true)
      echo ""
      echo "=== TMUX SWARM (${SESSION}: 0=main, 1=worker-be, 2=worker-fe, 3=ops) ==="
      for w in 0 1 2 3; do
        wname=$(tmux display-message -p -t "${SESSION}:${w}" "#{window_name}" 2>/dev/null || echo "missing")
        echo "--- [${w}: ${wname}] ---"
        tmux capture-pane -t "${SESSION}:${w}" -p 2>/dev/null | grep -v "^$" | tail -n 4 || true
      done
    else
      echo "=== TMUX SWARM (${SESSION}: 0=main, 1=ops) ==="
      for w in 0 1; do
        wname=$(tmux display-message -p -t "${SESSION}:${w}" "#{window_name}" 2>/dev/null || echo "missing")
        echo "--- [${w}: ${wname}] ---"
        tmux capture-pane -t "${SESSION}:${w}" -p 2>/dev/null | grep -v "^$" | tail -n 4 || true
      done
      echo "=== HOST MEMORY ==="
      free -h 2>/dev/null | head -2 || true
    fi
    ;;

  dispatch)
    TARGET="${1:?missing target (main|be|fe|ops)}"
    PROMPT="${2:?missing prompt text}"
    WIN="$(window_for "$TARGET")"
    send_prompt "$WIN" "$PROMPT"
    ;;

  broadcast)
    PROMPT="${1:?missing prompt text}"
    if [ "$MODE" = "cloud-lite" ]; then
      # Serial safety: a broadcast becomes one main-window dispatch.
      send_prompt 0 "$PROMPT"
    else
      for w in 1 2; do
        send_prompt "$w" "$PROMPT"
      done
    fi
    ;;

  clear)
    TARGET="${1:-all}"
    if [ "$MODE" = "cloud-lite" ]; then
      send_prompt 0 "/clear"
    elif [[ "$TARGET" == "all" ]]; then
      for w in 1 2; do
        send_prompt "$w" "/clear"
      done
    else
      WIN="$(window_for "$TARGET")"
      send_prompt "$WIN" "/clear"
    fi
    ;;

  bootstrap)
    exec "${REPO_DIR}/scripts/swarm_bootstrap.sh" --mode "$MODE"
    ;;

  verify)
    STAGE="${1:-all}"
    "${REPO_DIR}/minna-core/scripts/verify_stage.sh" "$STAGE"
    ;;

  *)
    echo "Usage: $0 [--cloud] {status|dispatch <main|be|fe|ops> <prompt>|broadcast <prompt>|clear <main|be|fe|all>|verify [stage]|bootstrap}" >&2
    exit 2
    ;;
esac
