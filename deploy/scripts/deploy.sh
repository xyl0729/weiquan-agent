#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "$SCRIPT_DIR/../.." && pwd)"
COMPOSE_FILE="$PROJECT_DIR/deploy/compose.production.yml"
STATE_DIR="${RELEASE_STATE_DIR:-/srv/weiquan/release-state}"
CURRENT_IMAGE_FILE="$STATE_DIR/current-image"
PREVIOUS_IMAGE_FILE="$STATE_DIR/previous-image"
POSTGRES_PROBE_ATTEMPTS=60
POSTGRES_PROBE_INTERVAL_SECONDS=2
IMAGE_SOURCE="${IMAGE_SOURCE:-pull}"
SKIP_PRE_DEPLOY_BACKUP="${SKIP_PRE_DEPLOY_BACKUP:-0}"
BACKUP_SUCCESS_MARKER="${BACKUP_SUCCESS_MARKER:-/srv/weiquan/backup-staging/last-success.json}"
PRE_DEPLOY_BACKUP_MAX_AGE_SECONDS="${PRE_DEPLOY_BACKUP_MAX_AGE_SECONDS:-3600}"

fail() {
    printf 'deploy_failed category=%s\n' "$1" >&2
    exit 1
}

verify_recent_backup_marker() {
    [[ -f "$BACKUP_SUCCESS_MARKER" && -r "$BACKUP_SUCCESS_MARKER" && -s "$BACKUP_SUCCESS_MARKER" ]] \
        || fail "recent_backup_marker_missing"

    local marker_content pattern completed_at marker_epoch now_epoch age_seconds
    marker_content="$(<"$BACKUP_SUCCESS_MARKER")"
    pattern='"completed_at"[[:space:]]*:[[:space:]]*"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z)"'
    if [[ ! "$marker_content" =~ $pattern ]]; then
        fail "recent_backup_marker_invalid"
    fi
    completed_at="${BASH_REMATCH[1]}"
    if ! marker_epoch="$(date -u -d "$completed_at" +%s 2>/dev/null)" \
        || [[ "$(date -u -d "@$marker_epoch" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || true)" != "$completed_at" ]]; then
        fail "recent_backup_marker_invalid"
    fi
    now_epoch="$(date -u +%s)"
    age_seconds="$((now_epoch - marker_epoch))"
    if ((age_seconds < 0 || age_seconds > PRE_DEPLOY_BACKUP_MAX_AGE_SECONDS)); then
        fail "recent_backup_marker_stale"
    fi
}

[[ -n "${IMAGE_REF:-}" ]] || fail "missing_IMAGE_REF"
case "$IMAGE_REF" in
    latest|*:latest|*@latest) fail "mutable_latest_image" ;;
esac
case "$IMAGE_SOURCE" in
    pull|build|local) ;;
    *) fail "invalid_IMAGE_SOURCE" ;;
esac
case "$SKIP_PRE_DEPLOY_BACKUP" in
    0|1) ;;
    *) fail "invalid_SKIP_PRE_DEPLOY_BACKUP" ;;
esac
if [[ ! "$PRE_DEPLOY_BACKUP_MAX_AGE_SECONDS" =~ ^[1-9][0-9]*$ ]]; then
    fail "invalid_PRE_DEPLOY_BACKUP_MAX_AGE_SECONDS"
fi
export IMAGE_REF IMAGE_SOURCE

mkdir -p -- "$STATE_DIR"
[[ -w "$STATE_DIR" ]] || fail "release_state_not_writable"

/usr/bin/bash "$SCRIPT_DIR/preflight.sh"

compose() {
    docker compose -f "$COMPOSE_FILE" "$@"
}

(
    cd -- "$PROJECT_DIR"
    case "$IMAGE_SOURCE" in
        local)
            docker image inspect "$IMAGE_REF" >/dev/null || exit 1
            compose pull postgres
            ;;
        pull)
            compose pull app postgres
            ;;
        build)
            compose pull postgres || exit 1
            compose build --pull app
            ;;
    esac
) || fail "image_prepare_failed"

# Both public choices are a release requirement. Check before touching the
# database; a configured default alone does not make the second choice usable.
(
    cd -- "$PROJECT_DIR"
    compose run --rm --no-deps app python scripts/check_platform_providers.py \
        --require deepseek --require qwen
) || fail "platform_providers_unconfigured"

(
    cd -- "$PROJECT_DIR"
    compose run --rm --no-deps app python scripts/verify_refs.py || exit 1
    compose run --rm --no-deps app python scripts/check_recall.py
) || fail "image_statutes_invalid"

(
    cd -- "$PROJECT_DIR"
    compose up -d --no-recreate postgres
) || fail "postgres_start_failed"

database_exists=""
for ((attempt = 1; attempt <= POSTGRES_PROBE_ATTEMPTS; attempt++)); do
    if database_exists="$(
        cd -- "$PROJECT_DIR"
        compose exec -T postgres sh -ceu \
            'psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atqc \
            "SELECT CASE WHEN to_regclass('\''public.alembic_version'\'') IS NULL \
            THEN '\''no'\'' ELSE '\''yes'\'' END"'
    )"; then
        break
    fi
    database_exists=""
    if ((attempt < POSTGRES_PROBE_ATTEMPTS)); then
        sleep "$POSTGRES_PROBE_INTERVAL_SECONDS"
    fi
done
[[ "$database_exists" == "yes" || "$database_exists" == "no" ]] \
    || fail "database_probe_failed"

if [[ "$database_exists" == "yes" ]]; then
    if [[ "$SKIP_PRE_DEPLOY_BACKUP" == "1" ]]; then
        verify_recent_backup_marker
        printf 'deploy_notice pre_deploy_backup=skipped\n'
    else
        (
            cd -- "$PROJECT_DIR"
            compose --profile backup run --rm --no-deps backup \
                /app/deploy/backup/backup-postgres.sh
        ) || fail "backup_failed"
    fi
elif [[ "${ALLOW_INITIAL_DEPLOY:-}" != "1" ]]; then
    fail "initial_deploy_not_confirmed"
fi

(
    cd -- "$PROJECT_DIR"
    compose run --rm --no-deps app python -m alembic upgrade head
) || fail "migration_failed"

old_image=""
if [[ -s "$CURRENT_IMAGE_FILE" ]]; then
    old_image="$(<"$CURRENT_IMAGE_FILE")"
elif container_id="$(
    cd -- "$PROJECT_DIR"
    compose ps -q app
)" && [[ -n "$container_id" ]]; then
    old_image="$(
        docker inspect --format '{{.Config.Image}}' "$container_id"
    )"
fi

if [[ -n "$old_image" && "$old_image" != "$IMAGE_REF" ]]; then
    printf '%s\n' "$old_image" >"${PREVIOUS_IMAGE_FILE}.tmp"
    mv -f -- "${PREVIOUS_IMAGE_FILE}.tmp" "$PREVIOUS_IMAGE_FILE"
fi

(
    cd -- "$PROJECT_DIR"
    compose up -d --no-deps --force-recreate app
) || fail "application_start_failed"

if ! /usr/bin/bash "$SCRIPT_DIR/smoke.sh" || ! (
    cd -- "$PROJECT_DIR"
    compose exec -T app python scripts/check_platform_providers.py \
        --require deepseek --require qwen
); then
    if [[ -s "$PREVIOUS_IMAGE_FILE" ]]; then
        /usr/bin/bash "$SCRIPT_DIR/rollback.sh" || true
    fi
    fail "smoke_failed"
fi

printf '%s\n' "$IMAGE_REF" >"${CURRENT_IMAGE_FILE}.tmp"
mv -f -- "${CURRENT_IMAGE_FILE}.tmp" "$CURRENT_IMAGE_FILE"
printf 'deploy_succeeded image=%s\n' "$IMAGE_REF"
