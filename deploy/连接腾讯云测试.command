#!/bin/zsh
set -eu
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
IDENTITY="${MINNA_SSH_IDENTITY:-$REPO_DIR/../private-workspace/tencent-deploy}"
ssh -i "$IDENTITY" -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -fN \
  -L 127.0.0.1:25173:127.0.0.1:15173 -L 127.0.0.1:28443:127.0.0.1:28443 ubuntu@134.175.154.244
open 'http://127.0.0.1:25173/minna'
