#!/usr/bin/env bash
# Discover the instance with TCCLI, then transfer the committed revision over SSH.
set -euo pipefail
repo_dir="$(cd "$(dirname "$0")/.." && pwd)"
identity="${MINNA_SSH_IDENTITY:-$repo_dir/../private-workspace/tencent-deploy}"
if [ -n "$(git -C "$repo_dir" status --porcelain)" ]; then
  echo 'Commit local changes before syncing.' >&2; exit 1
fi
server_ip="$(tccli lighthouse DescribeInstances --region ap-guangzhou --endpoint lighthouse.ap-guangzhou.tencentcloudapi.com --InstanceIds '["lhins-gc453gub"]' --output json | python3 -c 'import json,sys; d=json.load(sys.stdin); i=d["InstanceSet"][0]; assert i["InstanceState"]=="RUNNING"; print(i["PublicAddresses"][0])')"
mkdir -p "$repo_dir/.deploy-cache"
chmod 700 "$repo_dir/.deploy-cache"
git -C "$repo_dir" bundle create "$repo_dir/.deploy-cache/source.bundle" main
scp -q -i "$identity" "$repo_dir/.deploy-cache/source.bundle" "ubuntu@$server_ip:/home/ubuntu/Project/Ask-Dr-Minna-Agent-private/source.bundle"
ssh -i "$identity" "ubuntu@$server_ip" 'set -eu
cd /home/ubuntu/Project/Ask-Dr-Minna-Agent-code
test -z "$(git status --porcelain)" || { echo "Remote worktree has changes; refusing overwrite." >&2; exit 1; }
git fetch /home/ubuntu/Project/Ask-Dr-Minna-Agent-private/source.bundle main
git merge --ff-only FETCH_HEAD
git rev-parse HEAD'
# Sync intentionally does not restart services or overwrite private credentials.
