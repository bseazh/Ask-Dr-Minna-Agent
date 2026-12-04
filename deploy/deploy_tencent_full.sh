#!/usr/bin/env bash
# Wave 6 Spec 11 轨 2 · Ask Dr Minna 腾讯云生产一键部署与回滚 (deploy_tencent_full.sh)
#
# 后端真实技术栈: Python 3 / FastAPI (minna-core, uvicorn :18110), 不是 Go —
# Spec 11 里的 `go build -p 2` 已过时, 本脚本按真实栈封装。
#
# 用法:
#   ./deploy_tencent_full.sh --dry-run      # 打印完整部署计划(本地+远端命令), 不做任何变更
#   ./deploy_tencent_full.sh [--yes]        # 完整部署: bundle 同步 → 依赖 → 迁移 → 重启 → 探活
#   ./deploy_tencent_full.sh --rollback     # 回滚代码到上一个部署前版本并重启 + 探活
#   ./deploy_tencent_full.sh --skip-health  # 跳过探活/自动回滚 (逃生舱, 不建议)
#   ./deploy_tencent_full.sh --help
#
# 部署流程 (每步失败即中止; 第 5 步探活失败自动回滚):
#   1. sync       : 本地 `git bundle` 打包 MINNA_DEPLOY_REF → scp 到服务器私有目录
#                   → 远端 `git fetch <bundle>` + `git merge --ff-only FETCH_HEAD`
#                   (首次部署需远端已 clone 同一历史线, 否则 ff-only 会拒绝)
#   2. deps       : 远端 venv (默认 cv-engine/.venv, systemd 单元同款) 缺失则创建,
#                   `pip install -r minna-core/requirements.txt`
#                   + deploy/requirements-engine.txt (cv-engine 推理依赖, Spec 13)
#   2.5 frontend  : 发版机本地构建 cv-engine/frontend (VITE_WS_BASE=wss://...)
#                   → dist/ 打包 scp → 远端原子同步 /srv/minna-test
#                   (严禁在 4C4G 远端跑 npm run build! SKIP_FRONTEND_BUILD=1 跳过;
#                    回滚只回代码, 静态产物不随 --rollback 回退)
#   2.6 proto     : 远端 venv grpcio-tools 再生成 cv-engine/inference/generated Python pb2
#                   (该目录 git-ignored, git bundle 不携带生成物; 漏再生成 = 新 proto 字段
#                    在生产 AttributeError, Wave 12 Bug 3 教训: LLMConfig.language=5)。
#                   与 cv-engine/scripts/generate_proto.sh 的 Python 段同参 (protoc 旗标 +
#                   import 改写) + 契约自检; Go 段不在服务器执行 — 服务器无 pinned protoc
#                   5.29.3, 生产不构建 Go, server/internal/pb 完全不受影响。
#                   回滚后同样再生成, 保证 pb2 与回滚后代码的 proto 精确同步。
#   3. migrate    : 远端 `sudo bash -c 'source /etc/minna/env && alembic upgrade head'`
#                   (URL 由 MINNA_DATABASE_URL 注入, 见 minna-core/alembic/env.py)
#   4. services   : systemd 重启 minna-api + minna-worker (deploy/minna-*.service),
#                   拉起/确认自建 openviking (127.0.0.1:1933), Caddy reload
#   5. health     : 远端跑 deploy/health_watchdog.sh --json; 有 FAIL → 自动 --rollback
#   6. record     : 成功后写远端 .deploy-history/last-good.ref 与部署日志
#
# 回滚语义 (--rollback):
#   - 每次部署开始时把「上一个 last-good(否则当前 HEAD)」写入远端
#     <CODE>/.deploy-history/previous-release.ref 作为回滚锚点;
#   - --rollback 读取该文件, `git reset --hard <anchor>` → 重装依赖 → 重启服务 → 再探活;
#   - 数据库不自动降级: alembic downgrade 可能丢数据, 回滚只回代码。若确需降级,
#     手工执行 `alembic downgrade <rev>`(部署纪律要求迁移向后兼容, 回滚旧代码配新
#     schema 是安全的);
#   - 第 5 步探活失败触发的自动回滚遵循同一语义, 并记入 .deploy-history/history.log。
#
# 服务器 / 变量占位 (全部可用环境变量覆盖, 默认值与 deploy/sync-tencent.sh 一致):
#   MINNA_SERVER_IP        服务器公网 IP; 缺省用 tccli lighthouse 发现 (lhins-gc453gub)
#   MINNA_SERVER_USER      SSH 用户, 默认 ubuntu
#   MINNA_SSH_IDENTITY     SSH 私钥路径, 默认 <repo>/../private-workspace/tencent-deploy
#   MINNA_DEPLOY_REF       要部署的本地 ref (分支/tag/sha), 默认当前分支 (fallback main)
#   MINNA_REMOTE_CODE_DIR  远端代码目录, 默认 /home/ubuntu/Project/Ask-Dr-Minna-Agent-code
#   MINNA_REMOTE_PRIVATE_DIR 远端私有凭据目录, 默认 .../Ask-Dr-Minna-Agent-private
#   MINNA_VENV             远端 venv 路径, 默认 <CODE>/cv-engine/.venv
#   MINNA_SERVICES         要重启的 systemd 服务列表, 默认含 minna-tencent@* 模板单元
#                          (brain/engine/inference 代码热加载不存在, 漏重启 = 新代码不上线)
#   MINNA_HEALTH_CMD       远端探活命令, 默认 "deploy/health_watchdog.sh --json"
#   MINNA_HEALTH_TIMEOUT   探活整体预算秒数, 默认 120
#   MINNA_STATIC_ROOT      远端前端静态根目录, 默认 /srv/minna-test
#   MINNA_FRONTEND_WS_BASE 前端构建注入的 WS 基址, 默认 wss://call-minna.hehaizhao.site
#   SKIP_FRONTEND_BUILD    设 1 跳过前端构建与静态同步 (远端保留现有产物)
#   PIP_INDEX_URL          可选, 远端 pip 镜像源 (如 https://mirrors.cloud.tencent.com/pypi/simple)
#
# 前提: 本地改动已 commit; ubuntu 用户具备 NOPASSWD sudo (systemctl/caddy/读 /etc/minna/env)。
set -euo pipefail

# --- CLI --------------------------------------------------------------------
# MODE 是动作 (deploy|rollback), DRYRUN 是预演开关 — 二者正交, 可 `--rollback --dry-run`。
MODE="deploy"; DRYRUN=0; SKIP_HEALTH=0; ASSUME_YES=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRYRUN=1 ;;
    --rollback) MODE="rollback" ;;
    --skip-health) SKIP_HEALTH=1 ;;
    --yes|-y) ASSUME_YES=1 ;;
    --help|-h) sed -n '2,64p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option: $1 (see --help)" >&2; exit 2 ;;
  esac
  shift
done

# --- 变量与路径 ---------------------------------------------------------------
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
CODE_DIR="${MINNA_REMOTE_CODE_DIR:-/home/ubuntu/Project/Ask-Dr-Minna-Agent-code}"
PRIVATE_DIR="${MINNA_REMOTE_PRIVATE_DIR:-/home/ubuntu/Project/Ask-Dr-Minna-Agent-private}"
VENV_DIR="${MINNA_VENV:-$CODE_DIR/cv-engine/.venv}"
SERVICES="${MINNA_SERVICES:-minna-api minna-worker minna-tencent@brain minna-tencent@engine minna-tencent@inference minna-voice-agent}"
API_PORT="${MINNA_API_PORT:-18110}"
HEALTH_CMD="${MINNA_HEALTH_CMD:-deploy/health_watchdog.sh --json}"
HEALTH_BUDGET="${MINNA_HEALTH_TIMEOUT:-120}"
HISTORY_DIR="$CODE_DIR/.deploy-history"
IDENTITY="${MINNA_SSH_IDENTITY:-$REPO_DIR/../private-workspace/tencent-deploy}"
SERVER_USER="${MINNA_SERVER_USER:-ubuntu}"
BUNDLE_LOCAL="$REPO_DIR/.deploy-cache/deploy-full.bundle"
BUNDLE_REMOTE="$PRIVATE_DIR/deploy-full.bundle"
STAMP="$(date -u +%Y%m%d-%H%M%S)"
LOG_DIR="$REPO_DIR/deploy/logs"
LOG_FILE="$LOG_DIR/deploy-$STAMP.log"
STATIC_ROOT="${MINNA_STATIC_ROOT:-/srv/minna-test}"
FRONTEND_DIR="$REPO_DIR/cv-engine/frontend"
FRONTEND_WS_BASE="${MINNA_FRONTEND_WS_BASE:-wss://call-minna.hehaizhao.site}"
SKIP_FRONTEND_BUILD="${SKIP_FRONTEND_BUILD:-0}"
FRONTEND_DIST_LOCAL="$REPO_DIR/.deploy-cache/frontend-dist-$STAMP.tgz"
FRONTEND_DIST_REMOTE="/tmp/minna-frontend-$STAMP.tgz"

REF="${MINNA_DEPLOY_REF:-$(git -C "$REPO_DIR" branch --show-current)}"
if [ -z "$REF" ]; then REF="main"; fi

have() { command -v "$1" >/dev/null 2>&1; }
say()  { printf '[deploy] %s\n' "$1"; }
warn() { printf '[deploy][WARN] %s\n' "$1" >&2; }
die()  { printf '[deploy][FAIL] %s\n' "$1" >&2; exit 1; }

# --- 服务器发现 (只读; dry-run 下发现失败不阻塞, 用占位继续打印计划) -------------
discover_ip() {
  if [ -n "${MINNA_SERVER_IP:-}" ]; then printf '%s' "$MINNA_SERVER_IP"; return 0; fi
  local ip=""
  if have tccli; then
    ip="$(tccli lighthouse DescribeInstances --region ap-guangzhou \
        --endpoint lighthouse.ap-guangzhou.tencentcloudapi.com \
        --InstanceIds '["lhins-gc453gub"]' --output json 2>/dev/null \
      | python3 -c 'import json,sys; d=json.load(sys.stdin); i=d["InstanceSet"][0]; assert i["InstanceState"]=="RUNNING"; print(i["PublicAddresses"][0])' 2>/dev/null || true)"
  fi
  if [ -n "$ip" ]; then printf '%s' "$ip"; return 0; fi
  if [ "$DRYRUN" = "1" ]; then
    warn "无法发现服务器 IP (未设 MINNA_SERVER_IP 且 tccli 不可用) — dry-run 用占位继续"
    printf '<MINNA_SERVER_IP 未设置>'
    return 0
  fi
  die "MINNA_SERVER_IP 未设置且 tccli 发现失败, 无法定位服务器"
}
SERVER_IP="$(discover_ip)"
SSH_BASE=(ssh -i "$IDENTITY" -o ConnectTimeout=10 -o BatchMode=yes "$SERVER_USER@$SERVER_IP")
SCP_BASE=(scp -q -i "$IDENTITY" -o ConnectTimeout=10)

# --- dry-run 打印与执行工具 ----------------------------------------------------
announce() { printf '    [%-4s] %s\n' "$1" "$2"; }

# 远端脚本统一入口: dry-run 打印脚本全文(缩进), 实际执行 `ssh bash -s` 并落日志。
# 返回 ssh 的退出码; 调用方若要容忍失败, 用 set +e / rc=$? 包裹。
run_remote_script() { # run_remote_script <描述> <<'EOF' ... EOF
  local desc="$1" rc script
  script="$(cat)"
  announce "远端" "$desc"
  if [ "$DRYRUN" = "1" ]; then
    printf '%s\n' "$script" | sed 's/^/        | /'
    return 0
  fi
  printf '%s\n' "$script" | "${SSH_BASE[@]}" 'bash -s' 2>&1 | tee -a "$LOG_FILE"
  # PIPESTATUS 索引: [0]=printf, [1]=ssh, [2]=tee。此前误取 [0] (恒 0), 远端任何
  # 失败 (脏工作区拒绝/迁移失败/探活 FAIL) 都不中止部署也不触发自动回滚 —
  # Wave 12 Bug 3 复验时探活 11/12 却照常记 last-good 即此因。
  rc="${PIPESTATUS[1]}"
  return "$rc"
}

run_local() { # run_local <描述> <cmd...>
  local desc="$1" rc; shift
  announce "本地" "$desc: $*"
  if [ "$DRYRUN" = "1" ]; then return 0; fi
  "$@" 2>&1 | tee -a "$LOG_FILE"
  rc="${PIPESTATUS[0]}"
  return "$rc"
}

plan() { printf '\n[%s] == %s ==\n' "$([ "$DRYRUN" = "1" ] && echo "DRY-RUN·$MODE" || echo "$MODE")" "$1"; }

# --- 前置检查 ----------------------------------------------------------------
require_local_clean() {
  announce "本地" "preflight: git -C repo status --porcelain 必须为空 (deploy 只同步已提交的 $REF)"
  if [ "$DRYRUN" = "1" ]; then return 0; fi
  # 回滚只用远端锚点, 不要求本地工作区干净
  if [ "$MODE" = "deploy" ]; then
    if [ -n "$(git -C "$REPO_DIR" status --porcelain)" ]; then
      die "本地工作区有未提交改动; 请先 commit 再部署。"
    fi
    git -C "$REPO_DIR" rev-parse --verify "$REF^{commit}" >/dev/null 2>&1 \
      || die "ref 不存在: $REF"
  fi
  [ -f "$IDENTITY" ] || die "SSH 私钥不存在: $IDENTITY (用 MINNA_SSH_IDENTITY 覆盖)"
  mkdir -p "$REPO_DIR/.deploy-cache" "$LOG_DIR"
  chmod 700 "$REPO_DIR/.deploy-cache"
  : > "$LOG_FILE"
}

check_reachability() {
  announce "本地" "连通性: ssh $SERVER_USER@$SERVER_IP 'echo ok' (expect ok)"
  if [ "$DRYRUN" = "1" ]; then return 0; fi
  local out
  out="$("${SSH_BASE[@]}" 'echo ok' 2>&1)" || die "SSH 不可达: $out"
  if [ "$out" != "ok" ]; then die "SSH 输出异常: $out"; fi
}

# --- 共享远端片段 (双引号赋值: \$ 转义留给远端展开; 裸 $ 由本地展开) ---------------
PIP_LINE=""
if [ -n "${PIP_INDEX_URL:-}" ]; then PIP_LINE="export PIP_INDEX_URL='$PIP_INDEX_URL'"; fi

DEPS_SNIPPET="if [ ! -x $VENV_DIR/bin/python ]; then
  echo \"[remote] venv 缺失, 创建: $VENV_DIR\"
  python3 -m venv $VENV_DIR
fi
$VENV_DIR/bin/python -m pip install --upgrade pip --quiet
$PIP_LINE
$VENV_DIR/bin/python -m pip install --quiet -r $CODE_DIR/minna-core/requirements.txt
if [ -f $CODE_DIR/deploy/requirements-engine.txt ]; then
  $VENV_DIR/bin/python -m pip install --quiet -r $CODE_DIR/deploy/requirements-engine.txt
else
  echo '[remote][WARN] deploy/requirements-engine.txt 不存在, 跳过 engine 依赖 (旧 bundle?)'
fi
if [ -f $CODE_DIR/cv-engine/voice-agent/requirements.txt ]; then
  if [ ! -x $CODE_DIR/cv-engine/voice-agent/.venv/bin/python ]; then
    python3 -m venv $CODE_DIR/cv-engine/voice-agent/.venv
  fi
  $CODE_DIR/cv-engine/voice-agent/.venv/bin/python -m pip install --quiet -i https://mirrors.aliyun.com/pypi/simple/ -r $CODE_DIR/cv-engine/voice-agent/requirements.txt
  echo '[remote] voice-agent venv ready'
fi
if [ -d $CODE_DIR/cv-engine/server ]; then
  ( cd $CODE_DIR/cv-engine/server && go build -o ../bin/cyberverse-server ./cmd/cyberverse-server )
  echo '[remote] cyberverse-server rebuilt'
fi
$VENV_DIR/bin/python -c 'import fastapi, uvicorn, alembic, sqlalchemy; print(\"[remote] deps ok: fastapi\", fastapi.__version__)'"

# Python-only pb2 regen, run on the REMOTE (Wave 12 Bug 3: inference/generated/
# *_pb2*.py is git-ignored, so the bundle sync never ships generated stubs and the
# server kept a stale llm_pb2.py without LLMConfig.language=5 -> AttributeError in
# llm_service.py killed the prod voice LLM). Mirrors the Python half of
# cv-engine/scripts/generate_proto.sh (identical protoc flags + import rewrite);
# that script cannot run as-is here: its Go half hard-fails without the pinned
# protoc 5.29.3, and prod builds no Go binary, so server/internal/pb is untouched.
# grpcio-tools is installed into the SAME venv as the protobuf runtime
# (deploy/requirements-engine.txt), keeping gencode/runtime versions matched by
# construction. Idempotent: protoc overwrites in place; safe on every deploy and
# after --rollback (regenerates from the rolled-back proto, so stubs always match
# the checked-out code). Contract self-check fails the deploy before any restart.
PROTO_SNIPPET="cd $CODE_DIR/cv-engine
mkdir -p inference/generated
echo '[remote] proto regen (Python only): grpc_tools.protoc -> inference/generated'
$VENV_DIR/bin/python -m grpc_tools.protoc \
  -I proto \
  --python_out=inference/generated \
  --grpc_python_out=inference/generated \
  proto/*.proto
for f in inference/generated/*_pb2_grpc.py inference/generated/*_pb2.py; do
  sed -i 's/^import \([a-z_]*\)_pb2/from inference.generated import \1_pb2/' \"\$f\"
done
$VENV_DIR/bin/python -c 'from inference.generated import llm_pb2, llm_pb2_grpc; c = llm_pb2.LLMConfig(language=\"zh\"); assert c.language == \"zh\"; print(\"[remote] proto self-check ok: llm_pb2/llm_pb2_grpc import clean, LLMConfig.language present\")'
echo '[remote] proto regen complete'"

RESTART_SNIPPET="if [ -f $CODE_DIR/deploy/minna-voice-agent.service ]; then
  sudo cp $CODE_DIR/deploy/minna-voice-agent.service /etc/systemd/system/minna-voice-agent.service
  sudo systemctl daemon-reload
  sudo systemctl enable minna-voice-agent >/dev/null 2>&1 || true
fi
for svc in $SERVICES; do
  echo \"[remote] systemctl restart \$svc\"
  sudo systemctl restart \"\$svc\"
done
# systemd restart returns before uvicorn finishes binding; wait for the API
# port so the watchdog does not race a half-started server (w8).
for i in \$(seq 1 30); do
  if ss -ltn 2>/dev/null | grep -q \"${API_PORT} \"; then
    echo \"[remote] minna-api ${API_PORT} listening (waited \${i}s)\"
    break
  fi
  sleep 1
  [ \"\$i\" = 30 ] && { echo \"[remote][FAIL] minna-api ${API_PORT} never came up\" >&2; exit 1; }
done
if systemctl list-unit-files openviking.service >/dev/null 2>&1; then
  if ! systemctl is-active --quiet openviking; then
    echo '[remote] openviking 未运行, 拉起'
    sudo systemctl start openviking
  fi
  if systemctl is-active --quiet openviking; then
    echo '[remote] openviking: active (127.0.0.1:1933)'
  else
    echo '[remote][FAIL] openviking 拉起失败' >&2
    exit 1
  fi
else
  echo '[remote][WARN] 无 openviking systemd 单元, 跳过'
fi
if systemctl is-active --quiet caddy; then
  sudo systemctl reload caddy && echo '[remote] caddy reloaded (call-minna.hehaizhao.site)'
else
  echo '[remote][WARN] caddy 未运行, 跳过 reload'
fi"

HEALTH_SNIPPET="cd $CODE_DIR
# inference 的 Python 栈 (numpy/scipy/grpc) 在 4C4G 上加载慢, restart 后 :15051
# 就绪晚于探活起跑 — Wave 12 复验部署曾因此误报 FAIL (探活与进程启动同秒)。
# 探活前先等它监听, 最多 45s, 超时交由探活本身判定。
for i in \$(seq 1 45); do
  if ss -ltn 2>/dev/null | grep -q ':15051 '; then
    echo \"[remote] inference :15051 listening (waited \${i}s)\"
    break
  fi
  sleep 1
  [ \"\$i\" = 45 ] && echo '[remote][WARN] inference :15051 45s 内未监听, 交由探活判定' >&2
done
echo \"[remote] health probe: $HEALTH_CMD (预算 ${HEALTH_BUDGET}s)\"
if ! timeout $HEALTH_BUDGET bash -c '$HEALTH_CMD'; then
  echo '[remote][FAIL] 探活未通过 -> 触发自动回滚'
  exit 1
fi
echo '[remote] 探活通过'"

RECORD_SNIPPET="head=\$(git -C $CODE_DIR rev-parse HEAD)
echo \"\$head\" > $HISTORY_DIR/last-good.ref
echo \"\$(date -u +%Y-%m-%dT%H:%M:%SZ) \$head deployed\" >> $HISTORY_DIR/history.log
rm -f $BUNDLE_REMOTE
echo \"[remote] 部署完成 last-good=\$head\""

# --- 部署各阶段 ----------------------------------------------------------------
do_sync() {
  plan "1/5 sync · git bundle 增量同步 ($REF)"
  run_local "打包" git -C "$REPO_DIR" bundle create "$BUNDLE_LOCAL" "$REF"
  run_local "传输" "${SCP_BASE[@]}" "$BUNDLE_LOCAL" "$SERVER_USER@$SERVER_IP:$BUNDLE_REMOTE"
  run_remote_script "远端拉 bundle 更新工作区 (拒绝脏工作区, ff-only)" <<EOF
set -eu
cd $CODE_DIR
# The script itself creates .deploy-history/ in the repo dir on every run;
# register it as clone-local exclude BEFORE the dirty check or the second
# deploy would refuse to run against its own marker directory.
if ! grep -qxF '$HISTORY_DIR/' .git/info/exclude 2>/dev/null; then
  mkdir -p .git/info
  echo '$HISTORY_DIR/' >> .git/info/exclude
fi
test -z "\$(git status --porcelain)" || { echo "[remote][FAIL] 远端工作区有改动, 拒绝覆盖" >&2; exit 1; }
mkdir -p $HISTORY_DIR
prev_head=\$(git rev-parse HEAD)
prev_good=\$(cat $HISTORY_DIR/last-good.ref 2>/dev/null || true)
anchor=\${prev_good:-\$prev_head}
echo "\$anchor" > $HISTORY_DIR/previous-release.ref
echo "\$prev_head" > $HISTORY_DIR/attempted.ref
echo "[remote] 部署前 HEAD=\$prev_head  回滚锚点=\$anchor"
git fetch "$BUNDLE_REMOTE" "$REF"
git merge --ff-only FETCH_HEAD
echo "[remote] 更新后 HEAD=\$(git rev-parse --short HEAD)"
EOF
}

do_deps() {
  plan "2/5 deps · Python 依赖安装 (venv + requirements.txt + requirements-engine.txt)"
  run_remote_script "远端 venv + pip install" <<EOF
set -eu
$DEPS_SNIPPET
EOF
}

do_proto() {
  # Wave 12 Bug 3: pb2 stubs are git-ignored, so they must be rebuilt from the
  # freshly synced proto BEFORE any service restart reads them. Runs after deps
  # (needs grpcio-tools in the venv), before services/migrate; a failed
  # self-check aborts the deploy before anything is restarted.
  plan "2.6/5 proto · 远端再生成 Python pb2 (inference/generated, 生成物不随 bundle 同步)"
  run_remote_script "远端 pb2 再生成 + 契约自检 (Python 段, 不动 Go)" <<EOF
set -eu
$PROTO_SNIPPET
EOF
}

do_frontend() {
  # Spec 13 T1.3 #3: build the SPA on the release machine, ship dist/, swap
  # atomically on the remote. Never run `npm run build` on the 4C4G host —
  # extraction lands in a staging dir first so a failure cannot hurt the old
  # version. --rollback is code-only and never touches $STATIC_ROOT.
  if [ "$SKIP_FRONTEND_BUILD" = "1" ]; then
    warn "SKIP_FRONTEND_BUILD=1: 跳过前端构建与静态同步 ($STATIC_ROOT 保留现有产物)"
    return 0
  fi
  plan "2.5/5 frontend · 发版机构建 dist → 远端原子同步 $STATIC_ROOT"
  if [ "$DRYRUN" != "1" ]; then
    have npm || die "发版机无 npm, 无法构建前端 (或设 SKIP_FRONTEND_BUILD=1 跳过本阶段)"
    [ -d "$FRONTEND_DIR" ] || die "前端目录不存在: $FRONTEND_DIR"
  fi
  run_local "前端构建" bash -c "cd '$FRONTEND_DIR' && VITE_WS_BASE='$FRONTEND_WS_BASE' npm run build"
  run_local "打包 dist" bash -c "tar -C '$FRONTEND_DIR/dist' -czf '$FRONTEND_DIST_LOCAL' ."
  run_local "传输" "${SCP_BASE[@]}" "$FRONTEND_DIST_LOCAL" "$SERVER_USER@$SERVER_IP:$FRONTEND_DIST_REMOTE"
  run_remote_script "远端原子同步静态产物 → $STATIC_ROOT (先解 staging, 再换名, 失败不破坏旧版)" <<EOF
set -eu
# staging/prev live one level ABOVE $STATIC_ROOT (inside /srv, root-owned),
# so writability of $STATIC_ROOT itself proves nothing — only /srv counts.
as_root() { if [ -w /srv ]; then "\$@"; else sudo -n "\$@"; fi }
staging=$STATIC_ROOT.staging
prev=$STATIC_ROOT.prev
as_root mkdir -p $STATIC_ROOT "\$staging"
as_root rm -rf "\$staging"/* "\$staging"/.[!.]* 2>/dev/null || true
as_root tar -xzf $FRONTEND_DIST_REMOTE -C "\$staging"
test -f "\$staging/index.html" || { echo '[remote][FAIL] dist 缺 index.html, 放弃同步, 旧版本未动' >&2; exit 1; }
if [ -d $STATIC_ROOT ]; then as_root mv $STATIC_ROOT "\$prev"; fi
as_root mv "\$staging" $STATIC_ROOT
as_root rm -rf "\$prev" $FRONTEND_DIST_REMOTE
echo "[remote] 静态产物已同步: $STATIC_ROOT (\$(du -sh $STATIC_ROOT 2>/dev/null | cut -f1))"
EOF
}

do_migrate() {
  plan "3/5 migrate · Alembic upgrade head (URL 来自 /etc/minna/env)"
  run_remote_script "远端数据库迁移" <<EOF
set -eu
sudo bash -c 'set -a; . /etc/minna/env; set +a; cd $CODE_DIR/minna-core && $VENV_DIR/bin/python -m alembic upgrade head && echo "[remote] alembic upgrade head ok"'
EOF
}

do_services() {
  plan "4/5 services · systemd 重启 + openviking + Caddy reload"
  run_remote_script "远端服务编排" <<EOF
set -eu
$RESTART_SNIPPET
EOF
}

do_record() {
  run_remote_script "记录 last-good.ref + 清理 bundle" <<EOF
set -eu
$RECORD_SNIPPET
EOF
}

do_deploy() {
  do_sync
  do_deps
  do_proto
  do_frontend
  do_migrate
  do_services

  if [ "$SKIP_HEALTH" = "1" ]; then
    warn "--skip-health: 跳过探活与自动回滚 (生产不建议)"
  else
    plan "5/5 health · health_watchdog.sh 探活 (失败自动回滚)"
    set +e
    run_remote_script "远端探活" <<EOF
set -eu
$HEALTH_SNIPPET
EOF
    health_rc=$?
    set -e
    if [ "$health_rc" -ne 0 ]; then
      warn "探活失败 (rc=$health_rc) → 自动回滚到 previous-release.ref"
      do_rollback "auto"
      die "部署失败已回滚; 详情见 ${LOG_FILE#$REPO_DIR/}"
    fi
  fi
  do_record
  if [ "$DRYRUN" != "1" ]; then
    say "部署成功 ✓  日志: ${LOG_FILE#$REPO_DIR/}"
  fi
}

do_rollback() { # do_rollback [auto|manual]
  local trigger="${1:-manual}"
  plan "回滚 ($trigger) · reset 到 previous-release.ref → 依赖 → 重启 → 探活"
  if [ "$MODE" = "dry-run" ]; then
    run_remote_script "远端回滚预演 (数据库不降级, alembic 需手工)" <<EOF
set -eu
cd $CODE_DIR
anchor=\$(cat $HISTORY_DIR/previous-release.ref 2>/dev/null) || { echo '[remote][FAIL] 无回滚锚点(从未部署过?)' >&2; exit 1; }
echo "[remote] git reset --hard \$anchor"
git reset --hard "\$anchor"
$DEPS_SNIPPET
# Rollback is code-only (git reset), but pb2 stubs live OUTSIDE git (ignored):
# regenerate them from the rolled-back proto or stub/code pairing drifts.
$PROTO_SNIPPET
$RESTART_SNIPPET
if $HEALTH_CMD; then
  echo "\$(date -u +%Y-%m-%dT%H:%M:%SZ) \$(git rev-parse --short HEAD) rolled-back ($trigger)" >> $HISTORY_DIR/history.log
else
  echo '[remote][FAIL] 回滚后探活仍失败 — 人工介入 (journalctl -u minna-api -n 100)' >&2
  exit 1
fi
echo "[remote] 回滚完成 -> \$(git rev-parse --short HEAD)"
EOF
    return 0
  fi
  set +e
  run_remote_script "远端回滚" <<EOF
set -eu
cd $CODE_DIR
anchor=\$(cat $HISTORY_DIR/previous-release.ref 2>/dev/null) || { echo '[remote][FAIL] 无回滚锚点(从未部署过?)' >&2; exit 1; }
test -z "\$(git status --porcelain)" || { echo '[remote][FAIL] 远端工作区有改动, 拒绝 reset' >&2; exit 1; }
echo "[remote] 回滚 ($trigger): git reset --hard \$anchor"
git reset --hard "\$anchor"
$DEPS_SNIPPET
# Rollback is code-only (git reset), but pb2 stubs live OUTSIDE git (ignored):
# regenerate them from the rolled-back proto or stub/code pairing drifts.
$PROTO_SNIPPET
$RESTART_SNIPPET
if $HEALTH_CMD; then
  echo "\$(date -u +%Y-%m-%dT%H:%M:%SZ) \$(git rev-parse --short HEAD) rolled-back ($trigger)" >> $HISTORY_DIR/history.log
else
  echo '[remote][FAIL] 回滚后探活仍失败 — 人工介入 (journalctl -u minna-api -n 100)' >&2
  exit 1
fi
echo "[remote] 回滚完成 -> \$(git rev-parse --short HEAD)"
EOF
  rb_rc=$?
  set -e
  if [ "$rb_rc" -ne 0 ]; then
    die "回滚执行失败 (rc=$rb_rc) — 服务器可能仍处于坏版本, 请按 docs/21 §六 故障排查表人工处理"
  fi
  say "回滚完成 ✓ (数据库未降级; 如需 alembic downgrade 请手工执行)"
}

# --- 入口 ---------------------------------------------------------------------
require_local_clean
printf '[deploy] target: %s@%s  code=%s  ref=%s  mode=%s\n' "$SERVER_USER" "$SERVER_IP" "$CODE_DIR" "$REF" "$MODE"
printf '[deploy] services: %s  venv: %s  health: %s\n' "$SERVICES" "$VENV_DIR" "$HEALTH_CMD"
check_reachability

case "$MODE" in
  rollback) do_rollback "manual" ;;
  deploy)
    if [ "$DRYRUN" = "1" ]; then
      do_deploy
      printf '\n[DRY-RUN] 以上为完整部署计划 — 未做任何变更 (本地 bundle、远端工作区、服务、Caddy 均未动)。\n'
    else
      if [ "$ASSUME_YES" != "1" ]; then
        printf '[deploy] 即将对生产 %s 执行部署 (ref=%s)。5 秒内 Ctrl-C 取消, 或加 --yes 跳过确认。\n' "$SERVER_IP" "$REF"
        sleep 5
      fi
      do_deploy
    fi
    ;;
esac
