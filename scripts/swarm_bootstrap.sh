#!/usr/bin/env bash
# Bootstrap the Ask Dr Minna tmux swarm (idempotent).
#
# Two shapes (auto-detected from OS, or forced with --mode):
#   full       4 windows: 0:main(cc-d) 1:worker-be(cc-d) 2:worker-fe(cc-d) 3:ops
#              Default on macOS dev hosts (haizhao).
#   cloud-lite 2 windows: 0:main(cc-d, NODE_OPTIONS capped) 1:ops
#              Default on Linux cloud hosts (Tencent 4C4G 134.175.154.244).
#              The cloud never runs a second/f third claude in parallel:
#              swarm_ctl.sh routes be/fe dispatches to window 0 serially.
#
# Usage:
#   ./scripts/swarm_bootstrap.sh                 # auto mode
#   ./scripts/swarm_bootstrap.sh --mode cloud-lite
#   ./scripts/swarm_bootstrap.sh --mode full
set -euo pipefail

SESSION="minna-swarm"
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"

# --- PATH discovery (no hardcoded /Users/haizhao) --------------------------
for cand in "$HOME/.nvm/versions/node"/*/bin /opt/homebrew/bin /usr/local/bin "$HOME/.local/bin"; do
  if [ -d "$cand" ]; then
    case ":$PATH:" in
      *":$cand:"*) ;;
      *) PATH="$cand:$PATH" ;;
    esac
  fi
done
if [ -s "$HOME/.nvm/nvm.sh" ]; then
  # shellcheck disable=SC1091
  . "$HOME/.nvm/nvm.sh" >/dev/null 2>&1 || true
fi

detect_mode() {
  if [ "$(uname -s)" = "Darwin" ]; then echo "full"; else echo "cloud-lite"; fi
}

MODE="auto"
while [ $# -gt 0 ]; do
  case "$1" in
    --mode) MODE="${2:?--mode needs full|cloud-lite}"; shift 2 ;;
    *) echo "unknown arg: $1" >&2; exit 2 ;;
  esac
done
[ "$MODE" = "auto" ] && MODE="$(detect_mode)"

CC_CMD="claude"
CC_ARGS="--dangerously-skip-permissions"
# 4C4G cloud guardrail: cap the V8 heap so a resident claude stays <~400MB.
if [ "$MODE" = "cloud-lite" ]; then
  CC_CMD="NODE_OPTIONS=--max-old-space-size=384 claude"
fi

# Linux cloud hosts have no Keychain: claude authenticates via env vars held in
# ~/.claude/minna-claude.env (chmod 600, ANTHROPIC_* only). Source it before
# launch when present so the resident cc-d gets credentials non-interactively.
ENV_PREFIX=""
if [ -f "$HOME/.claude/minna-claude.env" ]; then
  ENV_PREFIX="set -a; . $HOME/.claude/minna-claude.env; set +a; "
fi

if ! command -v tmux >/dev/null; then echo "tmux not found" >&2; exit 1; fi
if ! command -v claude >/dev/null; then echo "claude CLI not found (npm i -g @anthropic-ai/claude-code)" >&2; exit 1; fi

if tmux has-session -t "$SESSION" 2>/dev/null; then
  echo "[bootstrap] tmux session '$SESSION' already exists - keeping it (idempotent)"
else
  tmux new-session -d -s "$SESSION" -n main -c "$REPO_DIR"
  if [ "$MODE" = "full" ]; then
    tmux new-window -t "$SESSION" -n worker-be -c "$REPO_DIR"
    tmux new-window -t "$SESSION" -n worker-fe -c "$REPO_DIR"
    tmux new-window -t "$SESSION" -n ops -c "$REPO_DIR"
    tmux send-keys -t "$SESSION:0" "$CC_CMD $CC_ARGS" C-m
    tmux send-keys -t "$SESSION:1" "$CC_CMD $CC_ARGS" C-m
    tmux send-keys -t "$SESSION:2" "$CC_CMD $CC_ARGS" C-m
    tmux select-window -t "$SESSION:0"
    echo "[bootstrap] full swarm up: 0:main(cc-d) 1:worker-be(cc-d) 2:worker-fe(cc-d) 3:ops"
  else
    tmux new-window -t "$SESSION" -n ops -c "$REPO_DIR"
    tmux send-keys -t "$SESSION:0" "${ENV_PREFIX}${CC_CMD} $CC_ARGS" C-m
    tmux select-window -t "$SESSION:0"
    echo "[bootstrap] cloud-lite swarm up: 0:main(cc-d, NODE_OPTIONS=384) 1:ops"
  fi
fi

echo "[bootstrap] attach with: tmux attach -t $SESSION"
echo "[bootstrap] control with: $REPO_DIR/scripts/swarm_ctl.sh status"
