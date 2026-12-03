#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

# Content-free systemd OnFailure alert dispatcher.
# Reads optional runtime webhook config from environment (/etc/weiquan/alert.env),
# never hardcodes or prints secrets, and degrades safely to syslog/stderr without
# triggering alert loops.

raw_unit="${1:-unknown}"
failed_unit="$(printf '%s' "$raw_unit" | tr -cd 'A-Za-z0-9@._:-')"
if [[ -z "$failed_unit" ]]; then
    failed_unit="unknown"
fi

# Anti-loop guard: never alert recursively for the alert unit itself.
case "$failed_unit" in
    weiquan-alert@*|weiquan-alert.service)
        exit 0
        ;;
esac

ALERT_WEBHOOK_URL="${ALERT_WEBHOOK_URL:-}"
ALERT_WEBHOOK_TOKEN="${ALERT_WEBHOOK_TOKEN:-}"
ALERT_TIMEOUT_SECONDS="${ALERT_TIMEOUT_SECONDS:-10}"
ALERT_ALLOW_HTTP_LOCAL="${ALERT_ALLOW_HTTP_LOCAL:-0}"

host_name="$(hostname -s 2>/dev/null || hostname 2>/dev/null || printf 'unknown')"
host_name="$(printf '%s' "$host_name" | tr -cd 'A-Za-z0-9._-')"
[[ -n "$host_name" ]] || host_name="unknown"
timestamp="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

log_degraded() {
    local reason=$1
    local msg="alert_degraded unit=${failed_unit} host=${host_name} reason=${reason}"
    if command -v logger >/dev/null 2>&1; then
        logger -t weiquan-alert -p user.err -- "$msg" 2>/dev/null || true
    fi
    printf '%s\n' "$msg" >&2
}

if [[ -z "$ALERT_WEBHOOK_URL" ]]; then
    log_degraded "webhook_unconfigured"
    exit 0
fi

case "$ALERT_WEBHOOK_URL" in
    https://*)
        ;;
    http://127.0.0.1:*|http://localhost:*)
        if [[ "$ALERT_ALLOW_HTTP_LOCAL" != "1" ]]; then
            log_degraded "webhook_scheme_rejected"
            exit 0
        fi
        ;;
    *)
        log_degraded "webhook_scheme_rejected"
        exit 0
        ;;
esac

if ! command -v curl >/dev/null 2>&1; then
    log_degraded "curl_unavailable"
    exit 0
fi

payload="$(printf '{"event":"systemd_unit_failed","unit":"%s","host":"%s","timestamp":"%s"}' \
    "$failed_unit" "$host_name" "$timestamp")"

# Pass credentials and URL through a private temporary curl config file so neither
# the webhook URL nor bearer token appears in process arguments or logs.
tmp_dir="$(mktemp -d)"
cleanup() {
    rm -rf -- "$tmp_dir"
}
trap cleanup EXIT

cfg_file="${tmp_dir}/curl.cfg"
escaped_url="${ALERT_WEBHOOK_URL//\\/\\\\}"
escaped_url="${escaped_url//\"/\\\"}"
{
    printf 'url = "%s"\n' "$escaped_url"
    printf 'header = "Content-Type: application/json"\n'
    if [[ -n "$ALERT_WEBHOOK_TOKEN" ]]; then
        escaped_token="${ALERT_WEBHOOK_TOKEN//\\/\\\\}"
        escaped_token="${escaped_token//\"/\\\"}"
        printf 'header = "Authorization: Bearer %s"\n' "$escaped_token"
    fi
} >"$cfg_file"
chmod 600 "$cfg_file"

if curl \
    --fail \
    --silent \
    --max-time "$ALERT_TIMEOUT_SECONDS" \
    --output /dev/null \
    --config "$cfg_file" \
    --data "$payload"; then
    if command -v logger >/dev/null 2>&1; then
        logger -t weiquan-alert -p user.notice -- \
            "alert_sent unit=${failed_unit} host=${host_name}" 2>/dev/null || true
    fi
    printf 'alert_sent unit=%s\n' "$failed_unit"
    exit 0
fi

log_degraded "webhook_delivery_failed"
exit 0
