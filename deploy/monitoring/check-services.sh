#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

APP_BASE_URL="${APP_BASE_URL:-http://127.0.0.1:8001}"
APP_CONTAINER="${APP_CONTAINER:-weiquan-app}"
POSTGRES_CONTAINER="${POSTGRES_CONTAINER:-weiquan-postgres}"
DISK_PATH="${DISK_PATH:-/}"
DISK_MAX_USED_PERCENT="${DISK_MAX_USED_PERCENT:-80}"
MEM_MIN_AVAILABLE_PERCENT="${MEM_MIN_AVAILABLE_PERCENT:-10}"
SWAP_MAX_USED_PERCENT="${SWAP_MAX_USED_PERCENT:-20}"
LOAD_MAX_PER_CPU="${LOAD_MAX_PER_CPU:-2}"
RESTART_COUNT_MAX="${RESTART_COUNT_MAX:-3}"
NGINX_5XX_MAX="${NGINX_5XX_MAX:-10}"
CONSULT_STREAM_FAILURE_MAX="${CONSULT_STREAM_FAILURE_MAX:-10}"
NGINX_LOG_LINES="${NGINX_LOG_LINES:-1000}"
MAIL_FAILURE_MAX="${MAIL_FAILURE_MAX:-3}"
CAPTCHA_FAILURE_MAX="${CAPTCHA_FAILURE_MAX:-5}"
ATTACHMENT_MAX_AGE_SECONDS="${ATTACHMENT_MAX_AGE_SECONDS:-3600}"
# Match daily 24h RPO plus a 1h backup execution window (25h = 90000s).
BACKUP_MAX_AGE_SECONDS="${BACKUP_MAX_AGE_SECONDS:-90000}"
BACKUP_SUCCESS_MARKER="${BACKUP_SUCCESS_MARKER:-/srv/weiquan/backup-staging/last-success.json}"
NGINX_ACCESS_LOG="${NGINX_ACCESS_LOG:-/var/log/nginx/weiquan.access.log}"
PROC_LOADAVG="${PROC_LOADAVG:-/proc/loadavg}"
PROC_MEMINFO="${PROC_MEMINFO:-/proc/meminfo}"
PYTHON_BIN="${PYTHON_BIN:-}"

issues=()

issue() {
    issues+=("$1")
}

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

evaluate_metrics_with_python() {
    local py_bin=$1
    LIVE_BODY="$live_body" \
    READY_BODY="$ready_body" \
    METRICS_BODY="$metrics_body" \
    CONSULT_STREAM_FAILURE_MAX="$CONSULT_STREAM_FAILURE_MAX" \
    MAIL_FAILURE_MAX="$MAIL_FAILURE_MAX" \
    CAPTCHA_FAILURE_MAX="$CAPTCHA_FAILURE_MAX" \
    ATTACHMENT_MAX_AGE_SECONDS="$ATTACHMENT_MAX_AGE_SECONDS" \
    "$py_bin" - <<'PY'
import json
import os
import re

out = []

def emit(cat):
    if cat not in out:
        out.append(cat)

def parse_obj(raw):
    if not raw or not raw.strip():
        return None
    try:
        data = json.loads(raw)
    except Exception:
        return None
    return data if isinstance(data, dict) else None

def as_int(obj, key, default=0):
    if not isinstance(obj, dict):
        return default
    val = obj.get(key, default)
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return default
    return int(val)

live = parse_obj(os.environ.get("LIVE_BODY", ""))
if not live or live.get("status") != "alive":
    emit("live_invalid")

ready = parse_obj(os.environ.get("READY_BODY", ""))
if not ready or ready.get("status") != "ready":
    emit("ready_invalid")

metrics = parse_obj(os.environ.get("METRICS_BODY", ""))
required_markers = ("queue", "provider", "mail", "captcha", "attachment", "consult_stream")
if metrics is None:
    emit("metrics_invalid")
    for marker in required_markers:
        emit(f"metrics_{marker}_missing")
else:
    for marker in required_markers:
        if not isinstance(metrics.get(marker), dict):
            emit(f"metrics_{marker}_missing")

    queues = metrics.get("queue")
    if isinstance(queues, dict):
        for qname in ("ocr", "deepseek"):
            if not isinstance(queues.get(qname), dict):
                emit(f"queue_{qname}_missing")
        for qname in sorted(queues):
            qobj = queues.get(qname)
            if not isinstance(qobj, dict):
                continue
            waiting = as_int(qobj, "waiting", 0)
            max_waiting = as_int(qobj, "max_waiting", 0)
            if max_waiting > 0 and waiting >= max_waiting:
                safe_q = re.sub(r"[^a-z0-9_-]", "_", str(qname).lower())
                emit(f"queue_{safe_q}_full")
    else:
        emit("queue_ocr_missing")
        emit("queue_deepseek_missing")

    provider_unhealthy = False
    provider = metrics.get("provider")
    if isinstance(provider, dict):
        if provider.get("status") in ("degraded", "unavailable"):
            provider_unhealthy = True

    providers = metrics.get("providers")
    if providers is not None:
        if not isinstance(providers, dict):
            provider_unhealthy = True
        else:
            for pname in sorted(providers):
                pobj = providers.get(pname)
                status = pobj.get("status") if isinstance(pobj, dict) else "unavailable"
                if status in ("degraded", "unavailable"):
                    provider_unhealthy = True
                    safe_p = re.sub(r"[^a-z0-9_-]", "_", str(pname).lower())
                    emit(f"provider_{safe_p}_unhealthy")

    if provider_unhealthy:
        emit("provider_unhealthy")

    consult_stream = metrics.get("consult_stream")
    if isinstance(consult_stream, dict):
        if as_int(consult_stream, "failure", 0) >= int(os.environ["CONSULT_STREAM_FAILURE_MAX"]):
            emit("consult_stream_failures")

    mail = metrics.get("mail")
    if isinstance(mail, dict):
        if as_int(mail, "failure", 0) >= int(os.environ["MAIL_FAILURE_MAX"]):
            emit("mail_failures")

    captcha = metrics.get("captcha")
    if isinstance(captcha, dict):
        if as_int(captcha, "failure", 0) >= int(os.environ["CAPTCHA_FAILURE_MAX"]):
            emit("captcha_failures")

    attachment = metrics.get("attachment")
    if isinstance(attachment, dict):
        if attachment.get("available") is False or attachment.get("truncated") is True:
            emit("attachment_scan_unhealthy")
        if as_int(attachment, "oldest_age_seconds", 0) > int(os.environ["ATTACHMENT_MAX_AGE_SECONDS"]):
            emit("attachment_too_old")

for item in out:
    print(item)
PY
}

evaluate_metrics_with_jq() {
    local live_status ready_status marker qname waiting max_waiting
    local provider_status pname pstatus cs_fail mail_fail cap_fail att_bad att_age
    local provider_unhealthy=0

    live_status="$(printf '%s' "$live_body" | jq -r 'if type == "object" then (.status // "") else "" end' 2>/dev/null || true)"
    [[ "$live_status" == "alive" ]] || issue "live_invalid"

    ready_status="$(printf '%s' "$ready_body" | jq -r 'if type == "object" then (.status // "") else "" end' 2>/dev/null || true)"
    [[ "$ready_status" == "ready" ]] || issue "ready_invalid"

    if ! printf '%s' "$metrics_body" | jq -e 'type == "object"' >/dev/null 2>&1; then
        issue "metrics_invalid"
        for marker in queue provider mail captcha attachment consult_stream; do
            issue "metrics_${marker}_missing"
        done
        return 0
    fi

    for marker in queue provider mail captcha attachment consult_stream; do
        if ! printf '%s' "$metrics_body" | jq -e --arg k "$marker" '.[$k] | type == "object"' >/dev/null 2>&1; then
            issue "metrics_${marker}_missing"
        fi
    done

    for qname in ocr deepseek; do
        if ! printf '%s' "$metrics_body" | jq -e --arg q "$qname" '.queue[$q] | type == "object"' >/dev/null 2>&1; then
            issue "queue_${qname}_missing"
        fi
    done
    while IFS=$'\t' read -r qname waiting max_waiting; do
        [[ -n "$qname" ]] || continue
        if ((max_waiting > 0 && waiting >= max_waiting)); then
            issue "queue_${qname}_full"
        fi
    done < <(
        printf '%s' "$metrics_body" | jq -r '
            (.queue // {}) | if type == "object" then
                to_entries | sort_by(.key)[] | select(.value | type == "object")
                | "\(.key)\t\(.value.waiting // 0)\t\(.value.max_waiting // 0)"
            else empty end
        ' 2>/dev/null || true
    )

    provider_status="$(printf '%s' "$metrics_body" | jq -r '(.provider.status // "")' 2>/dev/null || true)"
    if [[ "$provider_status" == "degraded" || "$provider_status" == "unavailable" ]]; then
        provider_unhealthy=1
    fi
    if printf '%s' "$metrics_body" | jq -e 'has("providers")' >/dev/null 2>&1; then
        if ! printf '%s' "$metrics_body" | jq -e '.providers | type == "object"' >/dev/null 2>&1; then
            provider_unhealthy=1
        else
            while IFS=$'\t' read -r pname pstatus; do
                [[ -n "$pname" ]] || continue
                if [[ "$pstatus" == "degraded" || "$pstatus" == "unavailable" ]]; then
                    provider_unhealthy=1
                    issue "provider_${pname}_unhealthy"
                fi
            done < <(
                printf '%s' "$metrics_body" | jq -r '
                    .providers | to_entries | sort_by(.key)[]
                    | "\(.key)\t\(if (.value | type) == "object" then (.value.status // "") else "unavailable" end)"
                ' 2>/dev/null || true
            )
        fi
    fi
    if ((provider_unhealthy == 1)); then
        issue "provider_unhealthy"
    fi

    cs_fail="$(printf '%s' "$metrics_body" | jq -r '(.consult_stream.failure // 0) | if type == "number" then floor else 0 end' 2>/dev/null || printf '0')"
    if ((cs_fail >= CONSULT_STREAM_FAILURE_MAX)); then
        issue "consult_stream_failures"
    fi

    mail_fail="$(printf '%s' "$metrics_body" | jq -r '(.mail.failure // 0) | if type == "number" then floor else 0 end' 2>/dev/null || printf '0')"
    if ((mail_fail >= MAIL_FAILURE_MAX)); then
        issue "mail_failures"
    fi

    cap_fail="$(printf '%s' "$metrics_body" | jq -r '(.captcha.failure // 0) | if type == "number" then floor else 0 end' 2>/dev/null || printf '0')"
    if ((cap_fail >= CAPTCHA_FAILURE_MAX)); then
        issue "captcha_failures"
    fi

    att_bad="$(printf '%s' "$metrics_body" | jq -r 'if (.attachment | type) == "object" and ((.attachment.available == false) or (.attachment.truncated == true)) then "1" else "0" end' 2>/dev/null || printf '0')"
    if [[ "$att_bad" == "1" ]]; then
        issue "attachment_scan_unhealthy"
    fi

    att_age="$(printf '%s' "$metrics_body" | jq -r '(.attachment.oldest_age_seconds // 0) | if type == "number" then floor else 0 end' 2>/dev/null || printf '0')"
    if ((att_age > ATTACHMENT_MAX_AGE_SECONDS)); then
        issue "attachment_too_old"
    fi
}

read_backup_completed_at() {
    local marker_file=$1
    local py_bin=$2
    if [[ -n "$py_bin" ]]; then
        "$py_bin" - "$marker_file" <<'PY' 2>/dev/null || true
import json
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        data = json.load(fh)
    val = data.get("completed_at") if isinstance(data, dict) else None
    if isinstance(val, str) and val.strip():
        print(val.strip())
except Exception:
    pass
PY
    elif command -v jq >/dev/null 2>&1; then
        jq -r 'if type == "object" and (.completed_at | type) == "string" then .completed_at else "" end' "$marker_file" 2>/dev/null || true
    fi
}

if [[ ! -r "$PROC_LOADAVG" ]]; then
    issue "cpu_unavailable"
else
    load_one="$(awk '{print $1}' "$PROC_LOADAVG")"
    cpu_count="$(getconf _NPROCESSORS_ONLN 2>/dev/null || printf '1')"
    if ! awk -v current_load="$load_one" -v cpus="$cpu_count" \
        -v limit="$LOAD_MAX_PER_CPU" \
        'BEGIN { exit !(current_load > cpus * limit) }'; then
        :
    else
        issue "cpu_load_high"
    fi
fi

if [[ ! -r "$PROC_MEMINFO" ]]; then
    issue "memory_unavailable"
else
    mem_total="$(awk '/^MemTotal:/ {print $2}' "$PROC_MEMINFO")"
    mem_available="$(awk '/^MemAvailable:/ {print $2}' "$PROC_MEMINFO")"
    swap_total="$(awk '/^SwapTotal:/ {print $2}' "$PROC_MEMINFO")"
    swap_free="$(awk '/^SwapFree:/ {print $2}' "$PROC_MEMINFO")"
    if ((mem_total <= 0 || mem_available * 100 < mem_total * MEM_MIN_AVAILABLE_PERCENT)); then
        issue "memory_low"
    fi
    if ((swap_total > 0 && (swap_total - swap_free) * 100 > swap_total * SWAP_MAX_USED_PERCENT)); then
        issue "swap_high"
    fi
fi

disk_used="$(df -P "$DISK_PATH" 2>/dev/null | awk 'NR == 2 {gsub(/%/, "", $5); print $5}')"
if [[ -z "$disk_used" ]]; then
    issue "disk_unavailable"
elif ((disk_used >= DISK_MAX_USED_PERCENT)); then
    issue "disk_high"
fi

if ! command -v docker >/dev/null 2>&1; then
    issue "docker_unavailable"
else
    for container in "$APP_CONTAINER" "$POSTGRES_CONTAINER"; do
        if ! inspection="$(
            docker inspect \
                --format '{{.State.Status}} {{.RestartCount}}' \
                "$container" 2>/dev/null
        )"; then
            issue "container_missing"
            continue
        fi
        state="${inspection%% *}"
        restarts="${inspection##* }"
        [[ "$state" == "running" ]] || issue "container_not_running"
        if ((restarts > RESTART_COUNT_MAX)); then
            issue "container_restart_count"
        fi
    done
fi

if ! command -v curl >/dev/null 2>&1; then
    issue "curl_unavailable"
    live_body=""
    ready_body=""
    metrics_body=""
else
    live_body="$(
        curl --fail --silent --show-error --max-time 5 \
            "${APP_BASE_URL%/}/live" 2>/dev/null
    )" || {
        live_body=""
        issue "live_failed"
    }
    ready_body="$(
        curl --fail --silent --show-error --max-time 10 \
            "${APP_BASE_URL%/}/ready" 2>/dev/null
    )" || {
        ready_body=""
        issue "ready_failed"
    }
    metrics_body="$(
        curl --fail --silent --show-error --max-time 10 \
            "${APP_BASE_URL%/}/internal/metrics" 2>/dev/null
    )" || {
        metrics_body=""
        issue "metrics_failed"
    }
fi

py_bin="$(detect_python || true)"
if [[ -n "$py_bin" ]]; then
    while IFS= read -r json_issue; do
        json_issue="${json_issue%$'\r'}"
        [[ -n "$json_issue" ]] && issue "$json_issue"
    done < <(evaluate_metrics_with_python "$py_bin")
elif command -v jq >/dev/null 2>&1; then
    evaluate_metrics_with_jq
else
    issue "json_parser_unavailable"
fi

if ! command -v systemctl >/dev/null 2>&1 \
    || ! systemctl is-active --quiet nginx; then
    issue "nginx_inactive"
fi
if [[ ! -r "$NGINX_ACCESS_LOG" ]]; then
    issue "nginx_log_unavailable"
else
    nginx_5xx="$(
        tail -n "$NGINX_LOG_LINES" "$NGINX_ACCESS_LOG" \
            | awk '$9 ~ /^5[0-9][0-9]$/ {count++} END {print count + 0}'
    )"
    if ((nginx_5xx >= NGINX_5XX_MAX)); then
        issue "nginx_5xx_high"
    fi
fi

if [[ ! -r "$BACKUP_SUCCESS_MARKER" ]]; then
    issue "backup_missing"
else
    completed_at="$(read_backup_completed_at "$BACKUP_SUCCESS_MARKER" "$py_bin")"
    completed_at="${completed_at%$'\r'}"
    if [[ -z "$completed_at" ]] \
        || ! completed_epoch="$(date -u -d "$completed_at" +%s 2>/dev/null)"; then
        issue "backup_marker_invalid"
    elif (( $(date -u +%s) - completed_epoch > BACKUP_MAX_AGE_SECONDS )); then
        issue "backup_stale"
    fi
fi

if ((${#issues[@]} > 0)); then
    categories="$(IFS=,; printf '%s' "${issues[*]}")"
    printf 'monitor_failed categories=%s\n' "$categories" >&2
    exit 1
fi

printf 'monitor_succeeded\n'
