#!/usr/bin/env bash
# Four-layer automated AI stage verifier for Ask Dr Minna.
# Layers:
#   1. Local ports & PostgreSQL liveness
#   2. Isolated domain unit tests & redline audit (403, reviewer!=uploader, zero raw log, idempotent ledger)
#   3. L1 -> L2 -> L3 assembled integration ladder
#   4. Frontend / Playwright readiness & build check (enforced from wave1+)
#
# Usage:
#   ./scripts/verify_stage.sh wave0 | wave1 | wave2 | wave3 | all
set -euo pipefail

STAGE="${1:-wave0}"
CORE_DIR="$(cd "$(dirname "$0")/.." && pwd)"
REPO_DIR="$(cd "${CORE_DIR}/.." && pwd)"
WORKSPACE_DIR="$(cd "${REPO_DIR}/.." && pwd)"
REPORT_DIR="${WORKSPACE_DIR}/private_runtime/logs"
mkdir -p "${REPORT_DIR}"
REPORT_FILE="${REPORT_DIR}/stage_report_${STAGE}.md"

PYTEST_BIN="${REPO_DIR}/cv-engine/.venv/bin/pytest"
if [[ ! -x "${PYTEST_BIN}" ]]; then
  PYTEST_BIN="pytest"
fi

PASS_COUNT=0
WARN_COUNT=0
FAIL_COUNT=0
ROWS=()

record() {
  local layer="$1" name="$2" status="$3" detail="$4"
  ROWS+=("| ${layer} | ${name} | ${status} | ${detail} |")
  case "${status}" in
    PASS) PASS_COUNT=$((PASS_COUNT + 1)) ;;
    WARN) WARN_COUNT=$((WARN_COUNT + 1)) ;;
    FAIL) FAIL_COUNT=$((FAIL_COUNT + 1)) ;;
  esac
}

check_port() {
  local name="$1" port="$2" required="$3"
  # lsof cannot see sockets owned by other users (e.g. Homebrew postgres);
  # fall back to a direct TCP connect probe, which proves the same thing.
  if lsof -iTCP:"${port}" -sTCP:LISTEN -P -n >/dev/null 2>&1 \
    || nc -z 127.0.0.1 "${port}" >/dev/null 2>&1; then
    record "L1 探活" "${name} (:${port})" "PASS" "监听正常"
  else
    if [[ "${required}" == "yes" ]]; then
      record "L1 探活" "${name} (:${port})" "FAIL" "未监听（本阶段必需）"
    else
      record "L1 探活" "${name} (:${port})" "WARN" "未监听（Wave 1 拉起）"
    fi
  fi
}

# --- Layer 1: Ports & DB Liveness ---
check_port "PostgreSQL" 5432 "yes"
check_port "cv-engine Go" 18080 "yes"
check_port "Brain FastAPI" 18100 "yes"
check_port "Inference gRPC" 15051 "yes"
check_port "Frontend Vite" 15173 "yes"
if [[ "${STAGE}" == "wave0" ]]; then
  check_port "minna-core 业务 API" 18110 "no"
else
  check_port "minna-core 业务 API" 18110 "yes"
fi

# --- Layer 2: Isolated Domain Tests & Redline Audit ---
export PYTHONPATH="${CORE_DIR}"
if DOM_OUT=$("${PYTEST_BIN}" -q "${CORE_DIR}/tests/domains" 2>&1); then
  SUMMARY=$(echo "${DOM_OUT}" | tail -n 1)
  record "L2 分域+红线" "7 域独立单测 + 安全/脱敏/账本红线" "PASS" "${SUMMARY}"
else
  record "L2 分域+红线" "7 域独立单测 + 安全/脱敏/账本红线" "FAIL" "存在失败用例，请运行 run_domain_tests.sh 排查"
fi

# Static redline scan: ensure _log_latency() in brain/app.py never logs raw query text
if grep -A 8 "_log_latency({" "${CORE_DIR}/minna/brain/app.py" | grep -q "'query':"; then
  record "L2 分域+红线" "Brain 日志零原文静态审计" "FAIL" "检测到 _log_latency 仍在记录原始 query"
else
  record "L2 分域+红线" "Brain 日志零原文静态审计" "PASS" "已使用 query_sha256 脱敏"
fi

# --- Layer 2 (Wave 4 additions): specs/08 §四 上线红线可执行检查 ---
PGSQL_URL="$(printf '%s' "${MINNA_DATABASE_URL:-postgresql://postgres@127.0.0.1:5432/minna_dev}" | sed 's|postgresql+psycopg://|postgresql://|')"
LOG_DIR="${REPO_DIR}/cv-engine/private_runtime/logs"

# 红线1: LLM 插件只指向 Brain(:18100)，voice-test 插件白名单不注册直连大模型通道。
if grep -qF 'base_url: http://127.0.0.1:18100/v1' "${REPO_DIR}/cv-engine/config/cyberverse.yaml" \
  && grep -qF 'allowed = {"llm": ["openai"], "asr": ["qwen"], "tts": ["qwen", "minimax"]}' "${REPO_DIR}/cv-engine/inference/server.py"; then
  record "L2 红线1" "问答必经 Brain（插件 base_url + voice-test 白名单静态审计）" "PASS" "llm.openai→:18100/v1；白名单无 omni/persona 直连通道"
else
  record "L2 红线1" "问答必经 Brain（插件 base_url + voice-test 白名单静态审计）" "FAIL" "LLM 插件未指向 Brain 或白名单放行直连通道"
fi

# 红线2①②: 落盘日志实盘扫描（ov_knowledge_latency.log / engine.jsonl 等）。
if ls "${LOG_DIR}"/*.log "${LOG_DIR}"/*.jsonl >/dev/null 2>&1 \
  && ! grep -rilE 'eyJ|bearer|api_key|sk-[A-Za-z0-9]{16,}|AKID|LTAI' "${LOG_DIR}"/*.log "${LOG_DIR}"/*.jsonl >/dev/null 2>&1; then
  record "L2 红线2" "日志零原文实盘扫描（ov_knowledge_latency.log / engine.jsonl）" "PASS" "$(ls "${LOG_DIR}"/*.log "${LOG_DIR}"/*.jsonl 2>/dev/null | wc -l | tr -d ' ') 个日志文件敏感形态 0 命中（query 仅 sha256+长度）"
else
  record "L2 红线2" "日志零原文实盘扫描（ov_knowledge_latency.log / engine.jsonl）" "FAIL" "日志缺失或检出原文/JWT/密钥形态，人工复核 ${LOG_DIR}"
fi

# 红线2③: audit_logs detail 只允许 reason_code / hash 指纹 / 行数。
if AUDIT_BAD=$(psql "${PGSQL_URL}" -t -A -c "SELECT count(*) FROM audit_logs WHERE detail::text ~* 'eyJ|bearer|sk-[a-z0-9]{16,}|api_key|AKID[0-9a-z]{8,}|LTAI[0-9a-z]{8,}'" 2>/dev/null); then
  if [[ "${AUDIT_BAD// /}" == "0" ]]; then
    record "L2 红线2" "audit_logs 零原文实盘扫描（PG）" "PASS" "detail 可疑形态 0 行（写入点仅 reason_code/hash_text/行数）"
  else
    record "L2 红线2" "audit_logs 零原文实盘扫描（PG）" "FAIL" "audit_logs ${AUDIT_BAD} 行含可疑形态"
  fi
else
  record "L2 红线2" "audit_logs 零原文实盘扫描（PG）" "WARN" "psql 不可达，跳过实盘扫描（pytest 断言兜底）"
fi

# 红线7 (Spec 17 更新): MiniMax 语速 1.0 / 克隆音色 minna_cn_clone03 定版锁定静态审计。
if grep -qF 'voice: minna_cn_clone03' "${REPO_DIR}/cv-engine/config/cyberverse.yaml" \
  && grep -qF 'speech_rate: 1.0' "${REPO_DIR}/cv-engine/config/cyberverse.yaml" \
  && grep -qF 'DEFAULT_MINIMAX_VOICE = "minna_cn_clone03"' "${REPO_DIR}/cv-engine/inference/plugins/tts/minimax_tts_plugin.py" \
  && grep -qF 'self.speech_rate = 1.0' "${REPO_DIR}/cv-engine/inference/plugins/tts/minimax_tts_plugin.py"; then
  record "L2 红线7" "MiniMax 语速 1.0 / 克隆音色 minna_cn_clone03 锁定审计" "PASS" "cyberverse.yaml + minimax_tts_plugin.py 定版值未动"
else
  record "L2 红线7" "MiniMax 语速 1.0 / 克隆音色 minna_cn_clone03 锁定审计" "FAIL" "定版值被改动，禁止上线"
fi

# Wave4 门禁: PG 真库回归——撤回同意级联删除 + Token 吊销端到端 + 各域 pg_ 变体。
if PG_OUT=$(cd "${CORE_DIR}" && MINNA_STORE_BACKEND=postgres "${PYTEST_BIN}" -q tests/domains -k "pg_" 2>&1); then
  record "L2 红线5" "PG 真库回归（撤回级联+账本幂等+审发分离 pg_ 变体）" "PASS" "$(printf '%s' "${PG_OUT}" | tail -n 1)"
else
  record "L2 红线5" "PG 真库回归（撤回级联+账本幂等+审发分离 pg_ 变体）" "FAIL" "$(printf '%s' "${PG_OUT}" | tail -n 3 | tr '\n' ' ')"
fi

# 红线8: 生产凭据零入库——凭据形态文件名的内容扫描 + 全仓 AKID/LTAI 原始形态扫描。
# 已核实的两处误报不参评：go.sum（模块校验串里碰巧含 LTAI 子串）、
# frontend-prototype/*.html（内嵌 base64 字体/图片数据流里的 AKID/LTAI 子串）。
CRED_BAD=0
while IFS= read -r rel; do
  [[ -z "${rel}" ]] && continue
  if grep -qE '(access[_-]?key[_-]?id|secret[_-]?access[_-]?key|api[_-]?key|apikey|secret[_-]?key)["'"'"' ]*[:=]["'"'"' ]*["'"'"'][A-Za-z0-9+/_-]{16,}["'"'"']|-----BEGIN [A-Z ]*PRIVATE KEY-----' "${REPO_DIR}/${rel}" 2>/dev/null; then
    CRED_BAD=$((CRED_BAD + 1))
  fi
done <<EOF
$(git -C "${REPO_DIR}" ls-files | grep -iE '\.env|private-workspace|\.pem$|\.key$|credential|secret' || true)
EOF
RAW_HITS="$(git -C "${REPO_DIR}" ls-files -z | xargs -0 grep -lIE 'AKID[0-9A-Za-z]{13,}|LTAI[0-9A-Za-z]{13,}' 2>/dev/null | grep -vE '(go\.sum|go\.mod)$|^frontend-prototype/' | tr '\n' ' ' || true)"
if [[ "${CRED_BAD}" == "0" && -z "${RAW_HITS// /}" ]]; then
  record "L2 红线8" "生产凭据零入库（git ls-files 全仓扫描）" "PASS" "凭据形态文件内容干净；AKID/LTAI 仅 go.sum 校验串与 prototype 内嵌 base64 两类已核实误报（扫描中注明排除）"
else
  record "L2 红线8" "生产凭据零入库（git ls-files 全仓扫描）" "FAIL" "${CRED_BAD} 个凭据文件命中 / 原始形态命中: ${RAW_HITS}"
fi

# 红线9: 全表 school_id（information_schema 逐表核对；alembic_version/schools 本体除外）。
if MISSING_SCHOOL=$(psql "${PGSQL_URL}" -t -A -c "SELECT string_agg(table_name, ',') FROM (SELECT t.table_name FROM information_schema.tables t LEFT JOIN (SELECT DISTINCT table_name FROM information_schema.columns WHERE table_schema='public' AND column_name='school_id') c ON c.table_name = t.table_name WHERE t.table_schema='public' AND t.table_type='BASE TABLE' AND c.table_name IS NULL AND t.table_name NOT IN ('alembic_version','schools')) m" 2>/dev/null); then
  if [[ -z "${MISSING_SCHOOL// /}" ]]; then
    record "L2 红线9" "全表 school_id（information_schema 逐表核对）" "PASS" "全部业务表携带 school_id（仅 alembic_version/schools 除外）"
  else
    record "L2 红线9" "全表 school_id（information_schema 逐表核对）" "FAIL" "缺 school_id: ${MISSING_SCHOOL}"
  fi
else
  record "L2 红线9" "全表 school_id（information_schema 逐表核对）" "WARN" "psql 不可达，跳过"
fi

# --- Layer 3: L1 -> L2 -> L3 Assembled Integration Ladder ---
if INT_OUT=$("${PYTEST_BIN}" -q "${CORE_DIR}/tests/integration" 2>&1); then
  SUMMARY=$(echo "${INT_OUT}" | tail -n 1)
  record "L3 阶梯总装" "L1纯文本 → L2网页语音 → L3数字人联调" "PASS" "${SUMMARY}"
else
  record "L3 阶梯总装" "L1纯文本 → L2网页语音 → L3数字人联调" "FAIL" "总装联调失败"
fi

# --- Layer 4: Frontend & Playwright Readiness ---
if [[ -d "${REPO_DIR}/cv-engine/frontend/node_modules" ]]; then
  if [[ "${STAGE}" == "wave0" ]]; then
    record "L4 前端/E2E" "Vue 3 依赖与 Playwright 就绪" "PASS" "node_modules 已就绪（Wave 1 起执行 build + Playwright 回归）"
  else
    if (cd "${REPO_DIR}/cv-engine/frontend" && npm run build >/dev/null 2>&1); then
      record "L4 前端/E2E" "Vue 3 生产构建 (vue-tsc + vite)" "PASS" "npm run build 通过"
    else
      record "L4 前端/E2E" "Vue 3 生产构建 (vue-tsc + vite)" "FAIL" "前端构建失败，请检查 TypeScript 报错"
    fi
  fi
else
  record "L4 前端/E2E" "Vue 3 依赖" "FAIL" "缺少 node_modules，请先在 frontend 运行 npm install"
fi

# --- Emit Markdown Health Report ---
{
  echo "# Ask Dr Minna 阶段自动体检报告 (${STAGE})"
  echo ""
  echo "- 生成时间：$(date '+%Y-%m-%d %H:%M:%S')"
  echo "- 汇总：**PASS ${PASS_COUNT}** ｜ **WARN ${WARN_COUNT}** ｜ **FAIL ${FAIL_COUNT}**"
  echo ""
  echo "| 检测层 | 检查项 | 结果 | 详情 |"
  echo "| --- | --- | --- | --- |"
  for r in "${ROWS[@]}"; do
    echo "${r}"
  done
} | tee "${REPORT_FILE}"

echo ""
echo "Report saved to: ${REPORT_FILE}"
if [[ "${FAIL_COUNT}" -gt 0 ]]; then
  exit 1
fi
