#!/bin/zsh
set -eu
PROJECT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
python3 "$PROJECT_DIR/cv-engine-work/scripts/minna_run.py" start
open 'http://127.0.0.1:15173/minna'
