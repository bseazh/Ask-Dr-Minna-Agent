#!/usr/bin/env bash
# Bootstrap the Ask Dr Minna tmux swarm (idempotent, supports --recreate).
#
# Two shapes (auto-detected from OS, or forced with --mode):
#   full       4 independent cc-d Agents (default on macOS dev host haizhao):
#              0:main      (Pure Coordinator cc-d — NEVER writes business code or runs deploys)
#              1:worker-be (Backend + OpenViking + Media Transcribe cc-d)
#              2:worker-fe (Frontend + UI + Playwright E2E cc-d)
#              3:ops       (DevOps / Deploy / Watchdog / Feishu Report cc-d)
#   cloud-lite 2 windows (default on Linux 4C4G cloud host 134.175.154.244):
#              0:main      (Resident cc-d, NODE_OPTIONS capped at 384MB)
#              1:ops       (Zero-overhead ops shell)
#
# Usage:
#   ./scripts/swarm_bootstrap.sh                      # auto mode, idempotent
#   ./scripts/swarm_bootstrap.sh --recreate           # kill old session & launch fresh 4 Agents
#   ./scripts/swarm_bootstrap.sh --mode cloud-lite
#   ./scripts/swarm_bootstrap.sh --mode full --recreate
set -euo pipefail

SESSION="minna-swarm"
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
WT_ROOT="$(cd "$REPO_DIR/.." && pwd)/worktrees"

# --- PATH discovery (adaptive across Mac haizhao and Linux cloud) ----------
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
RECREATE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --mode) MODE="${2:?--mode needs full|cloud-lite}"; shift 2 ;;
    --recreate) RECREATE=1; shift ;;
    *) echo "unknown arg: $1" >&2; exit 2 ;;
  esac
done
[ "$MODE" = "auto" ] && MODE="$(detect_mode)"

CC_BIN="claude"
CC_ARGS="--dangerously-skip-permissions"
if [ "$MODE" = "cloud-lite" ]; then
  CC_CMD="NODE_OPTIONS=--max-old-space-size=384 ${CC_BIN}"
else
  CC_CMD="ANTHROPIC_DEFAULT_OPUS_MODEL=claude-opus-4-6 ${CC_BIN}"
fi

# Non-interactive credentials on headless Linux hosts (chmod 600, outside git).
ENV_PREFIX=""
if [ -f "$HOME/.claude/minna-claude.env" ]; then
  ENV_PREFIX="set -a; . $HOME/.claude/minna-claude.env; set +a; "
fi

if ! command -v tmux >/dev/null; then echo "tmux not found" >&2; exit 1; fi
if ! command -v claude >/dev/null; then echo "claude CLI not found (npm i -g @anthropic-ai/claude-code)" >&2; exit 1; fi

if [ "$RECREATE" = "1" ] && tmux has-session -t "$SESSION" 2>/dev/null; then
  echo "[bootstrap] --recreate: killing existing tmux session '$SESSION'"
  tmux kill-session -t "$SESSION"
  sleep 1
fi

if tmux has-session -t "$SESSION" 2>/dev/null; then
  echo "[bootstrap] tmux session '$SESSION' already exists - keeping it (use --recreate to reset)"
else
  tmux new-session -d -s "$SESSION" -n main -c "$REPO_DIR"
  if [ "$MODE" = "full" ]; then
    BE_DIR="$REPO_DIR"
    FE_DIR="$REPO_DIR"
    [ -d "$WT_ROOT/worker-be" ] && BE_DIR="$WT_ROOT/worker-be"
    [ -d "$WT_ROOT/worker-fe" ] && FE_DIR="$WT_ROOT/worker-fe"

    tmux new-window -t "$SESSION" -n worker-be -c "$BE_DIR"
    tmux new-window -t "$SESSION" -n worker-fe -c "$FE_DIR"
    tmux new-window -t "$SESSION" -n ops -c "$REPO_DIR"

    tmux send-keys -t "$SESSION:0" "${ENV_PREFIX}${CC_CMD} $CC_ARGS" C-m
    tmux send-keys -t "$SESSION:1" "${ENV_PREFIX}${CC_CMD} $CC_ARGS" C-m
    tmux send-keys -t "$SESSION:2" "${ENV_PREFIX}${CC_CMD} $CC_ARGS" C-m
    tmux send-keys -t "$SESSION:3" "${ENV_PREFIX}${CC_CMD} $CC_ARGS" C-m
    tmux select-window -t "$SESSION:0"
    echo "[bootstrap] TRUE 4-Agent full swarm up: 0:main(cc-d) 1:worker-be(cc-d) 2:worker-fe(cc-d) 3:ops(cc-d)"
  else
    tmux new-window -t "$SESSION" -n ops -c "$REPO_DIR"
    tmux send-keys -t "$SESSION:0" "${ENV_PREFIX}${CC_CMD} $CC_ARGS" C-m
    tmux select-window -t "$SESSION:0"
    echo "[bootstrap] cloud-lite swarm up: 0:main(cc-d, NODE_OPTIONS=384) 1:ops(shell)"
  fi
fi

echo "[bootstrap] attach with: tmux attach -t $SESSION"
echo "[bootstrap] control with: $REPO_DIR/scripts/swarm_ctl.sh status"
