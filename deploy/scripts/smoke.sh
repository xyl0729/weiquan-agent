#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

APP_BASE_URL="${APP_BASE_URL:-http://127.0.0.1:8001}"
PUBLIC_BASE_URL="${PUBLIC_BASE_URL:-}"
PUBLIC_SSE_PATH="${PUBLIC_SSE_PATH:-/api/trial/consult/stream}"
SMOKE_SKIP_LOCAL="${SMOKE_SKIP_LOCAL:-0}"
SMOKE_ATTEMPTS="${SMOKE_ATTEMPTS:-30}"
SMOKE_INTERVAL_SECONDS="${SMOKE_INTERVAL_SECONDS:-2}"
PYTHON_BIN="${PYTHON_BIN:-}"

fail() {
    printf 'smoke_failed category=%s\n' "$1" >&2
    exit 1
}

command -v curl >/dev/null 2>&1 || fail "curl_unavailable"

tmp_dir=""
cleanup() {
    if [[ -n "$tmp_dir" && -d "$tmp_dir" ]]; then
        rm -rf -- "$tmp_dir"
    fi
}
trap cleanup EXIT

detect_python() {
    local candidate
    for candidate in "$PYTHON_BIN" python3 python; do
        [[ -n "$candidate" ]] || continue
        if command -v "$candidate" >/dev/null 2>&1 \
            && "$candidate" -c 'import json' >/dev/null 2>&1; then
            printf '%s' "$candidate"
            return 0
        fi
    done
    return 1
}

wait_for_endpoint() {
    local path=$1
    local attempt
    for ((attempt = 1; attempt <= SMOKE_ATTEMPTS; attempt++)); do
        if curl \
            --fail \
            --silent \
            --show-error \
            --max-time 10 \
            --output /dev/null \
            "${APP_BASE_URL}${path}"; then
            return 0
        fi
        sleep "$SMOKE_INTERVAL_SECONDS"
    done
    return 1
}

header_value() {
    local header_file=$1
    local header_name=$2
    awk -v target="${header_name,,}" '
        BEGIN { IGNORECASE = 1; val = "" }
        {
            sub(/\r$/, "")
            if ($0 == "") next
            idx = index($0, ":")
            if (idx > 0) {
                k = tolower(substr($0, 1, idx - 1))
                if (k == target) {
                    v = substr($0, idx + 1)
                    sub(/^[[:space:]]+/, "", v)
                    sub(/[[:space:]]+$/, "", v)
                    val = v
                }
            }
        }
        END { printf "%s", val }
    ' "$header_file"
}

validate_runtime_config_json() {
    local body_file=$1
    local py_bin=$2
    if [[ -n "$py_bin" ]]; then
        "$py_bin" - "$body_file" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as fh:
    data = json.load(fh)
if not isinstance(data, dict):
    sys.exit(1)
if data.get("identity_mode") not in {"account", "local_full_test"}:
    sys.exit(1)
if not isinstance(data.get("anonymous_trial_enabled"), bool):
    sys.exit(1)
PY
    elif command -v jq >/dev/null 2>&1; then
        jq -e '
            type == "object"
            and (.identity_mode == "account" or .identity_mode == "local_full_test")
            and (.anonymous_trial_enabled | type == "boolean")
        ' "$body_file" >/dev/null 2>&1
    else
        return 1
    fi
}

validate_ready_json() {
    local body_file=$1
    local py_bin=$2
    if [[ -n "$py_bin" ]]; then
        "$py_bin" - "$body_file" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as fh:
    data = json.load(fh)
if not isinstance(data, dict) or data.get("status") != "ready":
    sys.exit(1)
PY
    elif command -v jq >/dev/null 2>&1; then
        jq -e 'type == "object" and .status == "ready"' "$body_file" >/dev/null 2>&1
    else
        return 1
    fi
}

run_public_smoke() {
    local public_base="${PUBLIC_BASE_URL%/}"
    if [[ ! "$public_base" =~ ^https://[A-Za-z0-9._-]+(:[0-9]+)?$ ]]; then
        fail "public_url_invalid"
    fi
    if [[ ! "$PUBLIC_SSE_PATH" =~ ^/api/[A-Za-z0-9/_-]+$ ]]; then
        fail "public_sse_path_invalid"
    fi

    local py_bin
    py_bin="$(detect_python || true)"
    if [[ -z "$py_bin" ]] && ! command -v jq >/dev/null 2>&1; then
        fail "json_parser_unavailable"
    fi

    tmp_dir="$(mktemp -d)"
    local hdr="${tmp_dir}/headers.txt"
    local body="${tmp_dir}/body.txt"
    local status_code=""
    local csp="" xcto="" xfo="" hsts="" cache_ctrl="" acao="" acam="" enc="" xab=""

    # 1. Public homepage and security headers.
    status_code="$(
        curl --silent --show-error --max-time 10 \
            --dump-header "$hdr" \
            --output "$body" \
            --write-out '%{http_code}' \
            "${public_base}/"
    )" || fail "public_home_unreachable"
    [[ "$status_code" == "200" ]] || fail "public_home_status"

    csp="$(header_value "$hdr" "content-security-policy")"
    xcto="$(header_value "$hdr" "x-content-type-options")"
    xfo="$(header_value "$hdr" "x-frame-options")"
    hsts="$(header_value "$hdr" "strict-transport-security")"
    [[ -n "$csp" ]] || fail "public_missing_csp"
    [[ "${xcto,,}" == *nosniff* ]] || fail "public_missing_x_content_type_options"
    [[ -n "$xfo" ]] || fail "public_missing_x_frame_options"
    [[ "${hsts,,}" == *max-age=* ]] || fail "public_missing_hsts"

    # 2. Public runtime-config JSON structure and cache headers.
    status_code="$(
        curl --silent --show-error --max-time 10 \
            --dump-header "$hdr" \
            --output "$body" \
            --write-out '%{http_code}' \
            "${public_base}/api/runtime-config"
    )" || fail "public_runtime_config_unreachable"
    [[ "$status_code" == "200" ]] || fail "public_runtime_config_status"
    cache_ctrl="$(header_value "$hdr" "cache-control")"
    [[ "${cache_ctrl,,}" == *no-store* ]] || fail "public_runtime_config_cache_control"
    validate_runtime_config_json "$body" "$py_bin" || fail "public_runtime_config_invalid"

    # 3. Public readiness probe and internal metrics isolation.
    status_code="$(
        curl --silent --show-error --max-time 10 \
            --dump-header "$hdr" \
            --output "$body" \
            --write-out '%{http_code}' \
            "${public_base}/ready"
    )" || fail "public_ready_unreachable"
    [[ "$status_code" == "200" ]] || fail "public_ready_status"
    validate_ready_json "$body" "$py_bin" || fail "public_ready_invalid"

    status_code="$(
        curl --silent --show-error --max-time 10 \
            --output /dev/null \
            --write-out '%{http_code}' \
            "${public_base}/internal/metrics"
    )" || fail "public_internal_check_failed"
    [[ "$status_code" == "404" ]] || fail "public_internal_exposed"

    # 4. CORS boundary: allow exact same-origin and deny untrusted origin.
    status_code="$(
        curl --silent --show-error --max-time 10 \
            --dump-header "$hdr" \
            --output /dev/null \
            --write-out '%{http_code}' \
            -H "Origin: ${public_base}" \
            "${public_base}/api/runtime-config"
    )" || fail "public_cors_same_origin_unreachable"
    [[ "$status_code" == "200" ]] || fail "public_cors_same_origin_status"
    acao="$(header_value "$hdr" "access-control-allow-origin")"
    [[ "$acao" == "$public_base" ]] || fail "public_cors_same_origin_mismatch"

    status_code="$(
        curl --silent --show-error --max-time 10 \
            --dump-header "$hdr" \
            --output /dev/null \
            --write-out '%{http_code}' \
            -H "Origin: https://untrusted.example.invalid" \
            "${public_base}/api/runtime-config"
    )" || fail "public_cors_untrusted_unreachable"
    acao="$(header_value "$hdr" "access-control-allow-origin")"
    if [[ -n "$acao" ]]; then
        fail "public_cors_untrusted_allowed"
    fi

    # 5. Read-only SSE endpoint reachability and proxy non-buffering check.
    status_code="$(
        curl --silent --show-error --max-time 10 \
            --request OPTIONS \
            --dump-header "$hdr" \
            --output /dev/null \
            --write-out '%{http_code}' \
            -H "Origin: ${public_base}" \
            -H "Access-Control-Request-Method: POST" \
            -H "Access-Control-Request-Headers: Content-Type, X-CSRF-Token" \
            "${public_base}${PUBLIC_SSE_PATH}"
    )" || fail "public_sse_unreachable"
    [[ "$status_code" == "200" ]] || fail "public_sse_status"
    acao="$(header_value "$hdr" "access-control-allow-origin")"
    acam="$(header_value "$hdr" "access-control-allow-methods")"
    enc="$(header_value "$hdr" "content-encoding")"
    xab="$(header_value "$hdr" "x-accel-buffering")"
    [[ "$acao" == "$public_base" ]] || fail "public_sse_cors_mismatch"
    [[ "${acam^^}" == *POST* ]] || fail "public_sse_methods_missing_post"
    [[ "${enc,,}" != *gzip* ]] || fail "public_sse_gzip_buffered"
    if [[ -n "$xab" && "${xab,,}" != "no" ]]; then
        fail "public_sse_buffering_enabled"
    fi
}

if [[ "$SMOKE_SKIP_LOCAL" == "1" ]]; then
    [[ -n "$PUBLIC_BASE_URL" ]] || fail "missing_target"
else
    [[ "$APP_BASE_URL" == "http://127.0.0.1:8001" ]] \
        || fail "unexpected_target"
    wait_for_endpoint "/live" || fail "live"
    wait_for_endpoint "/ready" || fail "ready"
    wait_for_endpoint "/internal/metrics" || fail "metrics"
fi

if [[ -n "$PUBLIC_BASE_URL" ]]; then
    run_public_smoke
fi

# This smoke suite is intentionally read-only and never performs a
# consultation or calls DirectMail, CAPTCHA, OSS, or a real provider.
printf 'smoke_succeeded\n'
