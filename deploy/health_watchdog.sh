#!/usr/bin/env bash
# Wave 5 M7 · production health watchdog (read-only patrol, safe to run on prod).
#
# Checks (docs/08 §三之二 port table + docs/17 dual-route layout):
#   1. Six service ports via nc: postgres 5432, engine 18080, brain 18100,
#      inference(gRPC) 15051, frontend 15173, minna-core business API 18110.
#   2. /api/v1/health business health on :18110 (status==ok) plus the engine
#      and brain liveness endpoints on :18080 / :18100.
#   3. Brain latency-log zero-raw-text audit: OV_LATENCY_LOG (brain redline 2)
#      must only ever carry query_sha256/query_len — no raw utterance keys,
#      no CJK text, no malformed lines. Violations are reported by line
#      number + type only, never the matched content itself.
#   4. Self-hosted OpenViking :1933 (systemd unit `openviking`) via the same
#      POST /api/v1/search/search path brain's selfhost ladder uses.
#
# Frontend check (Spec 13 T1.3 #4) adapts to the hosting mode:
#   - production static hosting: when $STATIC_ROOT/index.html exists, the
#     check is "index.html non-empty + local Caddy/static service answers",
#     and the dev vite port :15173 is no longer required (the prod machine
#     disables minna-tencent@frontend to save ~232MB).
#   - dev mode (no $STATIC_ROOT): keep the existing :15173 vite check.
#
# Usage:
#   ./health_watchdog.sh                 # human-readable report
#   ./health_watchdog.sh --json          # structured JSON only
#   ./health_watchdog.sh --dry-run       # print the checks that would run
#   ./health_watchdog.sh --host H --timeout S
#
# Exit codes: 0 = no FAIL, 1 = at least one FAIL, 2 = usage error.
set -u
set -o pipefail

HOST="127.0.0.1"
TIMEOUT=5
JSON_MODE=0
DRY_RUN=0
STATIC_ROOT="${MINNA_STATIC_ROOT:-/srv/minna-test}"

while [ $# -gt 0 ]; do
  case "$1" in
    --json) JSON_MODE=1 ;;
    --dry-run) DRY_RUN=1 ;;
    --host) HOST="${2:?--host needs a value}"; shift ;;
    --timeout) TIMEOUT="${2:?--timeout needs a value}"; shift ;;
    --help|-h) sed -n '2,29p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option: $1 (see --help)" >&2; exit 2 ;;
  esac
  shift
done

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TS="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

# Production static-hosting mode: Caddy serves $STATIC_ROOT, no dev vite needed.
PROD_STATIC=0
if [ -f "$STATIC_ROOT/index.html" ]; then PROD_STATIC=1; fi

# --- result store (index arrays: bash 3.2 has no associative arrays) --------
NAMES=(); KINDS=(); TARGETS=(); STATUSES=(); DETAILS=()
COUNT_PASS=0; COUNT_WARN=0; COUNT_FAIL=0

record() { # record <name> <kind> <target> <status> <detail>
  NAMES+=("$1"); KINDS+=("$2"); TARGETS+=("$3"); STATUSES+=("$4"); DETAILS+=("$5")
  case "$4" in
    PASS) COUNT_PASS=$((COUNT_PASS + 1)) ;;
    WARN) COUNT_WARN=$((COUNT_WARN + 1)) ;;
    *) COUNT_FAIL=$((COUNT_FAIL + 1)) ;;
  esac
}

json_escape() { # escape for JSON string output
  printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' | tr '\n\r' '  '
}

have() { command -v "$1" >/dev/null 2>&1; }

port_open() { # port_open <port> -> 0 open / 1 closed; nc first, /dev/tcp fallback
  local port="$1"
  if have nc; then
    nc -z -w "$TIMEOUT" "$HOST" "$port" >/dev/null 2>&1
  else
    (exec 3<>"/dev/tcp/$HOST/$port") >/dev/null 2>&1 && { exec 3>&- 3<&-; return 0; } || return 1
  fi
}

http_code() { # http_code <method> <url> <body-json-or-empty> -> numeric code ("000" = no connection)
  local method="$1" url="$2" body="$3" out
  if ! have curl; then echo "curl_missing"; return 0; fi
  if [ -n "$body" ]; then
    out="$(curl -sS -o /dev/null -w '%{http_code}' -X "$method" \
      -H 'Content-Type: application/json' -d "$body" \
      --connect-timeout "$TIMEOUT" --max-time "$TIMEOUT" "$url" 2>/dev/null)"
  else
    out="$(curl -sS -o /dev/null -w '%{http_code}' -X "$method" \
      --connect-timeout "$TIMEOUT" --max-time "$TIMEOUT" "$url" 2>/dev/null)"
  fi
  case "$out" in ''|*[!0-9]*) echo "curl_missing" ;; *) echo "$out" ;; esac
}

# --- check plans ------------------------------------------------------------

plan_port()   { echo "port probe $HOST:$1 (nc -z -w $TIMEOUT)"; }
plan_http()   { echo "HTTP $1 $2 (curl, expect $3)"; }
plan_brainlog() {
  echo "zero-raw-text audit: OV_LATENCY_LOG=${OV_LATENCY_LOG:-<unset>}, private_runtime/logs/, /tmp/ (grep raw keys / CJK / non-whitelist lines)"
}
plan_ov()     { echo "selfhost OpenViking $HOST:1933 (nc + POST /api/v1/search/search, expect HTTP 200)"; }

check_port() { # check_port <name> <port> <critical:yes|no>
  local name="$1" port="$2" critical="$3" label
  label="$HOST:$port"
  if port_open "$port"; then
    record "$name" "port" "$label" "PASS" "tcp connect ok"
  else
    if [ "$critical" = "yes" ]; then
      record "$name" "port" "$label" "FAIL" "port closed / unreachable"
    else
      record "$name" "port" "$label" "WARN" "port closed / unreachable (non-critical)"
    fi
  fi
}

check_http() { # check_http <name> <method> <url> <body> <must-be-200:yes|no> <expect-json-status:empty|value>
  local name="$1" method="$2" url="$3" body="$4" need200="$5" want_status="$6"
  local code detail
  code="$(http_code "$method" "$url" "$body")"
  case "$code" in
    curl_missing)
      record "$name" "http" "$url" "WARN" "curl not available; only nc-level probe ran" ;;
    curl_error:*)
      record "$name" "http" "$url" "FAIL" "${code#curl_error:}" ;;
    200)
      detail="HTTP 200"
      if [ -n "$want_status" ]; then
        # GET-with-status only (health endpoints carry no request body).
        local body_text got
        body_text="$(curl -sS --connect-timeout "$TIMEOUT" --max-time "$TIMEOUT" \
          -X "$method" "$url" 2>/dev/null)"
        got="$(printf '%s' "$body_text" | sed -n 's/.*"status"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -n1)"
        if [ "$got" = "$want_status" ]; then
          detail="HTTP 200, status=$got"
          record "$name" "http" "$url" "PASS" "$detail"
          return 0
        fi
        record "$name" "http" "$url" "FAIL" "HTTP 200 but status='$got' (expected '$want_status')"
        return 0
      fi
      record "$name" "http" "$url" "PASS" "$detail" ;;
    *)
      if [ "$need200" = "yes" ]; then
        record "$name" "http" "$url" "FAIL" "HTTP $code (expected 200)"
      else
        record "$name" "http" "$url" "WARN" "HTTP $code (degraded, non-critical)"
      fi ;;
  esac
}

# Brain redline 2: latency log carries only query_sha256/query_len, never raw
# utterance text. Reports line numbers and violation TYPES only.
check_brain_log() {
  local files=() f raw_keys bad_lines cjk bad_sha total_lines
  [ -n "${OV_LATENCY_LOG:-}" ] && [ -f "$OV_LATENCY_LOG" ] && files+=("$OV_LATENCY_LOG")
  [ -f "$REPO_DIR/cv-engine/private_runtime/logs/ov_knowledge_latency.log" ] \
    && files+=("$REPO_DIR/cv-engine/private_runtime/logs/ov_knowledge_latency.log")
  [ -f /tmp/ov_knowledge_latency.log ] && files+=(/tmp/ov_knowledge_latency.log)

  if [ "${#files[@]}" -eq 0 ]; then
    record "brain-log-zero-raw" "log_audit" "ov_knowledge_latency.log" "PASS" \
      "no latency log present (nothing to leak)"
    return 0
  fi

  for f in "${files[@]}"; do
    # (a) raw-utterance JSON keys — the exact redline shape.
    raw_keys="$(LC_ALL=C grep -nE '"(query|message|utterance|text|content|answer|prompt)"[[:space:]]*:' "$f" 2>/dev/null || true)"
    if [ -n "$raw_keys" ]; then
      record "brain-log-zero-raw" "log_audit" "$f" "FAIL" \
        "raw-utterance key at line(s): $(printf '%s' "$raw_keys" | cut -d: -f1 | tr '\n' ',' | sed 's/,$//')"
      return 0
    fi
    # (b) non-whitelist lines: every non-empty JSONL line must carry query_sha256.
    bad_lines="$(LC_ALL=C grep -nvE '"query_sha256"' "$f" 2>/dev/null | LC_ALL=C grep -vE '^[0-9]+:[[:space:]]*$' || true)"
    if [ -n "$bad_lines" ]; then
      record "brain-log-zero-raw" "log_audit" "$f" "FAIL" \
        "non-whitelist JSONL line(s) (no query_sha256): $(printf '%s' "$bad_lines" | cut -d: -f1 | tr '\n' ',' | sed 's/,$//')"
      return 0
    fi
    # (c) CJK / non-ASCII text = raw utterance shape (bash grep cannot express
    #     unicode ranges portably; python3 byte-level check covers it).
    if have python3; then
      cjk="$(python3 - "$f" <<'PYEOF' 2>/dev/null || true
import sys, re
pat = re.compile(rb'[\xe4-\xe9][\x80-\xbf]{2}|[\xe3\xea\xeb][\x80-\xbf]{2}')
hits = []
with open(sys.argv[1], 'rb') as fh:
    for i, line in enumerate(fh, 1):
        if pat.search(line):
            hits.append(str(i))
print(','.join(hits))
PYEOF
)"
      if [ -n "$cjk" ]; then
        record "brain-log-zero-raw" "log_audit" "$f" "FAIL" \
          "non-ASCII (possible raw CJK utterance) at line(s): $cjk"
        return 0
      fi
    fi
    # (d) sha256 shape: brain writes hexdigest()[:16] — anything else is suspect.
    bad_sha="$(LC_ALL=C grep -nE '"query_sha256"' "$f" 2>/dev/null \
      | LC_ALL=C grep -vE '"query_sha256"[[:space:]]*:[[:space:]]*"[0-9a-f]{16}"' || true)"
    if [ -n "$bad_sha" ]; then
      record "brain-log-zero-raw" "log_audit" "$f" "WARN" \
        "query_sha256 not 16-hex at line(s): $(printf '%s' "$bad_sha" | cut -d: -f1 | tr '\n' ',' | sed 's/,$//')"
      return 0
    fi
  done

  total_lines=0
  for f in "${files[@]}"; do
    total_lines=$((total_lines + "$(wc -l < "$f" | tr -d ' ')"))
  done
  targets_display="$(printf '%s; ' "${files[@]}")"; targets_display="${targets_display%; }"
  record "brain-log-zero-raw" "log_audit" "$targets_display" "PASS" \
    "${#files[@]} file(s), $total_lines line(s), zero raw utterance (keys/sha-shape/CJK all clean)"
}

check_openviking() {
  local port=1933 code
  if ! port_open "$port"; then
    record "openviking-selfhost" "search" "$HOST:$port" "FAIL" "port closed / unreachable"
    return 0
  fi
  code="$(http_code POST "http://$HOST:$port/api/v1/search/search" '{"query":"health probe","limit":1}')"
  case "$code" in
    curl_missing) record "openviking-selfhost" "search" "$HOST:$port" "WARN" "port open; curl missing, search not probed" ;;
    curl_error:*) record "openviking-selfhost" "search" "$HOST:$port" "FAIL" "search probe failed: ${code#curl_error:}" ;;
    200) record "openviking-selfhost" "search" "$HOST:$port" "PASS" "port open, POST /api/v1/search/search -> HTTP 200" ;;
    *) record "openviking-selfhost" "search" "$HOST:$port" "FAIL" "search probe -> HTTP $code (expected 200)" ;;
  esac
}

check_static_frontend() {
  # Production mode: index.html non-empty + local static hosting reachable.
  # Any HTTP answer counts — the site-level Basic auth may legitimately 401.
  local index="$STATIC_ROOT/index.html" size code
  if [ ! -f "$index" ]; then
    record "frontend-static-index" "static" "$index" "FAIL" "index.html missing"
  else
    size="$(wc -c < "$index" | tr -d ' ')"
    if [ "$size" -le 0 ]; then
      record "frontend-static-index" "static" "$index" "FAIL" "index.html is empty"
    else
      record "frontend-static-index" "static" "$index" "PASS" "index.html present (${size} bytes)"
    fi
  fi

  if ! have curl; then
    record "caddy-static" "http" "$HOST:443" "WARN" "curl missing; only the index file check ran"
    return 0
  fi
  code="$(curl -sk -o /dev/null -w '%{http_code}' --connect-timeout "$TIMEOUT" --max-time "$TIMEOUT" "https://$HOST/" 2>/dev/null)"
  case "$code" in
    ''|000) code="$(curl -s -o /dev/null -w '%{http_code}' --connect-timeout "$TIMEOUT" --max-time "$TIMEOUT" "http://$HOST/" 2>/dev/null)" ;;
  esac
  case "$code" in
    ''|000) record "caddy-static" "http" "$HOST:443" "FAIL" "no HTTP answer from local static hosting" ;;
    *) record "caddy-static" "http" "$HOST:443" "PASS" "HTTP $code from local static hosting (401 = Basic auth wall, still serving)" ;;
  esac
}

# --- dry-run mode: print the plan, execute nothing --------------------------

if [ "$DRY_RUN" = "1" ]; then
  if [ "$PROD_STATIC" = "1" ]; then
    frontend_spec="static|frontend-static|prod mode: $STATIC_ROOT/index.html non-empty + local Caddy/static reachable (no :15173 requirement)"
  else
    frontend_spec="port|frontend:15173|$(plan_port 15173)"
  fi
  cat <<EOF
[DRY-RUN] health_watchdog plan against $HOST (timeout ${TIMEOUT}s) — nothing will be probed:
EOF
  i=1
  for spec in \
    "port|postgres:5432|$(plan_port 5432)" \
    "port|engine:18080|$(plan_port 18080)" \
    "port|brain:18100|$(plan_port 18100)" \
    "port|inference-gRPC:15051|$(plan_port 15051)" \
    "$frontend_spec" \
    "port|minna-api:18110|$(plan_port 18110)" \
    "http|engine-health|$(plan_http GET "http://$HOST:18080/api/v1/health" 200)" \
    "http|brain-health|$(plan_http GET "http://$HOST:18100/health" 200)" \
    "http|business-health|$(plan_http GET "http://$HOST:18110/api/v1/health" 200)" \
    "log_audit|brain-log-zero-raw|$(plan_brainlog)" \
    "search|openviking-selfhost|$(plan_ov)" ; do
    kind="${spec%%|*}"; rest="${spec#*|}"; name="${rest%%|*}"; what="${rest#*|}"
    printf ' %2d. [%-9s] %-22s %s\n' "$i" "$kind" "$name" "$what"
    i=$((i + 1))
  done
  echo "[DRY-RUN] $((i - 1)) checks planned. Exit code would be 0 (= no probe ran, no failure)."
  exit 0
fi

# --- execute ----------------------------------------------------------------

check_port "postgres"            5432  "yes"
check_port "engine"              18080 "yes"
check_port "brain"               18100 "yes"
check_port "inference-gRPC"      15051 "yes"
if [ "$PROD_STATIC" = "1" ]; then
  # Production static hosting: no dev vite (:15173) required.
  check_static_frontend
else
  check_port "frontend"            15173 "yes"
fi
check_port "minna-api"           18110 "yes"

check_http "engine-health"  GET "http://$HOST:18080/api/v1/health" "" "yes" ""
check_http "brain-health"   GET "http://$HOST:18100/health"        "" "yes" "ok"
check_http "business-health" GET "http://$HOST:18110/api/v1/health" "" "yes" "ok"

check_brain_log
check_openviking

# --- report -----------------------------------------------------------------

TOTAL="${#NAMES[@]}"
OK=0; [ "$COUNT_FAIL" -eq 0 ] && OK=1

if [ "$JSON_MODE" = "1" ]; then
  out='{"tool":"health_watchdog","generated_at":"'"$TS"'","host":"'"$HOST"'","checks":['
  for i in "${!NAMES[@]}"; do
    [ "$i" -gt 0 ] && out="$out,"
    out="$out{\"name\":\"$(json_escape "${NAMES[$i]}")\",\"kind\":\"${KINDS[$i]}\",\"target\":\"$(json_escape "${TARGETS[$i]}")\",\"status\":\"${STATUSES[$i]}\",\"detail\":\"$(json_escape "${DETAILS[$i]}")\"}"
  done
  out="$out],\"summary\":{\"total\":$TOTAL,\"pass\":$COUNT_PASS,\"warn\":$COUNT_WARN,\"fail\":$COUNT_FAIL,\"ok\":$OK}}"
  printf '%s\n' "$out"
  exit $((1 - OK))
fi

echo "health_watchdog @ $TS host=$HOST"
echo "--------------------------------------------------------------"
for i in "${!NAMES[@]}"; do
  printf '[%-4s] %-22s %-9s %s\n' "${STATUSES[$i]}" "${NAMES[$i]}" "${KINDS[$i]}" "${DETAILS[$i]}"
done
echo "--------------------------------------------------------------"
printf 'summary: total=%d pass=%d warn=%d fail=%d -> %s\n' \
  "$TOTAL" "$COUNT_PASS" "$COUNT_WARN" "$COUNT_FAIL" \
  "$([ "$OK" = 1 ] && echo HEALTHY || echo UNHEALTHY)"
exit $((1 - OK))
