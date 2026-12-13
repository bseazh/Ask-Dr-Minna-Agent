#!/usr/bin/env bash
# FR-007: release redline gate. Every check is machine-readable and exits
# non-zero when any redline is violated. Secret values are never printed.
#
# Usage:
#   ./scripts/preflight_redlines.sh
#   ./scripts/preflight_redlines.sh --env-file /etc/minna/env
set -uo pipefail

usage() {
  echo "Usage: $0 [--env-file PATH] [--help]"
}

ENV_FILE=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --env-file)
      ENV_FILE="${2:-}"
      [[ -n "$ENV_FILE" ]] || { echo "--env-file needs a path" >&2; exit 2; }
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
CADDY_FILE="${ROOT_DIR}/deploy/call-minna.caddy"

if [[ -n "$ENV_FILE" ]]; then
  if [[ ! -f "$ENV_FILE" ]]; then
    echo "env file not found: $ENV_FILE" >&2
    exit 2
  fi
  # Parse KEY=VALUE without executing the file. Values stay in memory only.
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line#"${line%%[![:space:]]*}"}"
    [[ -z "$line" || "$line" == \#* ]] && continue
    line="${line#export }"
    [[ "$line" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]] || continue
    key="${line%%=*}"
    value="${line#*=}"
    value="${value%\"}"
    value="${value#\"}"
    value="${value%\'}"
    value="${value#\'}"
    export "$key=$value"
  done < "$ENV_FILE"
fi

PASS_COUNT=0
FAIL_COUNT=0
RESULTS=()

report() {
  local code="$1" name="$2" status="$3" detail="$4"
  RESULTS+=("| ${code} | ${name} | ${status} | ${detail} |")
  if [[ "$status" == "PASS" ]]; then
    PASS_COUNT=$((PASS_COUNT + 1))
  else
    FAIL_COUNT=$((FAIL_COUNT + 1))
  fi
}

# RL-1: the gateway must not expose internal services, and internal endpoints
# must answer 404 from the public side.
if [[ ! -f "$CADDY_FILE" ]]; then
  report RL-1 "网关不直通内部服务" FAIL "缺少 ${CADDY_FILE}"
elif grep -Eq 'reverse_proxy[[:space:]]+(127\.0\.0\.1|localhost):(1933|18100|15051)([^0-9]|$)' "$CADDY_FILE"; then
  report RL-1 "网关不直通内部服务" FAIL "检测到知识库/大脑/推理服务的公网 reverse_proxy"
elif ! grep -A 2 -F 'handle /business-api/api/v1/internal/*' "$CADDY_FILE" | grep -q 'respond 404'; then
  report RL-1 "网关不直通内部服务" FAIL "内部接口缺少公网 404 拦截"
else
  report RL-1 "网关不直通内部服务" PASS "内部服务不反代；内部接口公网 404"
fi

# RL-2: production must disable engine-local transcript persistence.
if [[ "${MINNA_PERSISTENCE_DISABLED:-}" == "true" ]]; then
  report RL-2 "引擎存档开关已关闭" PASS "MINNA_PERSISTENCE_DISABLED=true"
else
  report RL-2 "引擎存档开关已关闭" FAIL "MINNA_PERSISTENCE_DISABLED 未设为 true"
fi

# RL-3: production must not fall back to the built-in dev JWT secret.
DEV_SECRET="dev-secret-ask-dr-minna-0123456789abcdef"
SECRET="${MINNA_JWT_SECRET:-}"
if [[ "${MINNA_ENV:-}" != "production" ]]; then
  report RL-3 "登录密钥非默认值" FAIL "MINNA_ENV 未设为 production"
elif [[ -z "$SECRET" ]]; then
  report RL-3 "登录密钥非默认值" FAIL "MINNA_JWT_SECRET 未设置"
elif [[ "$SECRET" == "$DEV_SECRET" ]]; then
  report RL-3 "登录密钥非默认值" FAIL "MINNA_JWT_SECRET 使用代码内置默认值"
else
  report RL-3 "登录密钥非默认值" PASS "生产环境密钥已覆盖默认值"
fi

# RL-4: the four bootstrap accounts must be switched off in production.
case "${MINNA_DEFAULT_ACCOUNTS_ENABLED:-}" in
  false|0|no|off)
    report RL-4 "默认账号开关已关闭" PASS "MINNA_DEFAULT_ACCOUNTS_ENABLED=${MINNA_DEFAULT_ACCOUNTS_ENABLED:-}"
    ;;
  *)
    report RL-4 "默认账号开关已关闭" FAIL "MINNA_DEFAULT_ACCOUNTS_ENABLED 未设为 false"
    ;;
esac

# RL-5: service-to-service calls need an internal token.
if [[ -n "${MINNA_CORE_INTERNAL_TOKEN:-}" ]]; then
  report RL-5 "内部令牌已配置" PASS "MINNA_CORE_INTERNAL_TOKEN 非空（值不输出）"
else
  report RL-5 "内部令牌已配置" FAIL "MINNA_CORE_INTERNAL_TOKEN 未设置"
fi

# RL-6 (A11): the fixed dev OTP codes must be switched off before release.
# The code side additionally forces them off in production regardless of the
# env; the gate still demands the explicit declaration so a config drift is
# caught at preflight instead of at runtime. Same value set as the code's
# _FALSEY frozenset ({"0", "false", "off", "no"}).
case "${MINNA_FIXED_OTP_ENABLED:-}" in
  false|0|no|off)
    report RL-6 "固定验证码开关已关闭" PASS "MINNA_FIXED_OTP_ENABLED=${MINNA_FIXED_OTP_ENABLED:-}"
    ;;
  *)
    report RL-6 "固定验证码开关已关闭" FAIL "MINNA_FIXED_OTP_ENABLED 未显式设为 false"
    ;;
esac

echo "=== 发布红线检查 ==="
printf '| 红线 | 检查项 | 结果 | 说明 |\n| --- | --- | --- | --- |\n'
for row in "${RESULTS[@]}"; do
  echo "$row"
done
echo "=== 汇总: PASS ${PASS_COUNT} / FAIL ${FAIL_COUNT} ==="

if [[ "$FAIL_COUNT" -gt 0 ]]; then
  exit 1
fi
exit 0
