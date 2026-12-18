#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

REMOTE_HOST="${DEPLOY_HOST:-leo@cave}"
REMOTE_USER="${DEPLOY_USER:-}"
IMAGE_NAME="${DEPLOY_IMAGE_NAME:-dndcampaigncreator}"
IMAGE_TAG="${DEPLOY_IMAGE_TAG:-latest}"
SERVICE_NAME="${DEPLOY_SERVICE_NAME:-dnd.service}"
SERVICE_FILE="${DEPLOY_SERVICE_FILE:-$SCRIPT_DIR/dnd.service}"
REMOTE_ENV_FILE="${DEPLOY_REMOTE_ENV_FILE:-/opt/dndcampaigncreator/.env}"
REMOTE_APP_PORT="${DEPLOY_REMOTE_PORT:-8000}"
HEALTH_TIMEOUT="${DEPLOY_HEALTH_TIMEOUT:-90}"
HEALTH_PATH="${DEPLOY_HEALTH_PATH:-/login}"
TARGET_PLATFORM="${DEPLOY_PLATFORM:-}"

SKIP_TESTS=false
SYNC_SERVICE=true
HEALTH_CHECK=true
ROLLBACK=false
DRY_RUN=false

log() {
    printf '[deploy] %s\n' "$*"
}

warn() {
    printf '[deploy] WARNING: %s\n' "$*" >&2
}

die() {
    printf '[deploy] ERROR: %s\n' "$*" >&2
    exit 1
}

usage() {
    cat <<EOF
Usage: ./deploy.sh [options]

Build the dndcampaigncreator Docker image locally, transfer it over SSH to a
remote host (default: leo@cave), and restart its systemd service.

Options:
  --host <host>             SSH host or user@host (default: ${REMOTE_HOST}, env: DEPLOY_HOST)
  --user <user>             SSH username override (default: leo for cave, env: DEPLOY_USER)
  --image <name>            Docker image name (default: ${IMAGE_NAME}, env: DEPLOY_IMAGE_NAME)
  --tag <tag>               Primary image tag (default: ${IMAGE_TAG}, env: DEPLOY_IMAGE_TAG)
  --service <name>          Systemd unit name (default: ${SERVICE_NAME}, env: DEPLOY_SERVICE_NAME)
  --env-file <path>         Expected remote .env path (default: ${REMOTE_ENV_FILE}, env: DEPLOY_REMOTE_ENV_FILE)
  --port <port>             Remote HTTP health-check port (default: ${REMOTE_APP_PORT}, env: DEPLOY_REMOTE_PORT)
  --health-timeout <sec>    Health-check wait timeout in seconds (default: ${HEALTH_TIMEOUT}, env: DEPLOY_HEALTH_TIMEOUT)
  --platform <platform>     Docker target platform (e.g. linux/amd64, linux/arm64; auto-detected by default)
  --skip-tests              Skip running pytest before building
  --no-sync-service         Do not install/update /etc/systemd/system/<service> on remote host
  --no-health-check         Skip post-deploy health check on remote host
  --rollback                Restore <image>:previous as <image>:<tag> on remote host and restart service
  --dry-run                 Print planned steps without modifying Docker or the remote host
  -h, --help                Show this help message
EOF
}

shell_quote() {
    printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"
}

arch_to_platform() {
    case "$1" in
        x86_64|amd64)
            printf 'linux/amd64'
            ;;
        aarch64|arm64)
            printf 'linux/arm64'
            ;;
        armv7l)
            printf 'linux/arm/v7'
            ;;
        *)
            printf ''
            ;;
    esac
}

compute_sha256() {
    local file_path="$1"
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$file_path" | awk '{print $1}'
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "$file_path" | awk '{print $1}'
    else
        printf ''
    fi
}

compute_release_tag() {
    local timestamp git_sha
    timestamp="$(date +%Y%m%d-%H%M%S)"
    if command -v git >/dev/null 2>&1 && git rev-parse --short HEAD >/dev/null 2>&1; then
        git_sha="$(git rev-parse --short HEAD)"
        printf '%s-%s' "$timestamp" "$git_sha"
    else
        printf '%s' "$timestamp"
    fi
}

parse_args() {
    while [ $# -gt 0 ]; do
        case "$1" in
            --host)
                [ $# -ge 2 ] || die "--host requires a value"
                REMOTE_HOST="$2"
                shift 2
                ;;
            --user)
                [ $# -ge 2 ] || die "--user requires a value"
                REMOTE_USER="$2"
                shift 2
                ;;
            --image)
                [ $# -ge 2 ] || die "--image requires a value"
                IMAGE_NAME="$2"
                shift 2
                ;;
            --tag)
                [ $# -ge 2 ] || die "--tag requires a value"
                IMAGE_TAG="$2"
                shift 2
                ;;
            --service)
                [ $# -ge 2 ] || die "--service requires a value"
                SERVICE_NAME="$2"
                shift 2
                ;;
            --env-file)
                [ $# -ge 2 ] || die "--env-file requires a value"
                REMOTE_ENV_FILE="$2"
                shift 2
                ;;
            --port)
                [ $# -ge 2 ] || die "--port requires a value"
                REMOTE_APP_PORT="$2"
                shift 2
                ;;
            --health-timeout)
                [ $# -ge 2 ] || die "--health-timeout requires a value"
                HEALTH_TIMEOUT="$2"
                shift 2
                ;;
            --platform)
                [ $# -ge 2 ] || die "--platform requires a value"
                TARGET_PLATFORM="$2"
                shift 2
                ;;
            --skip-tests)
                SKIP_TESTS=true
                shift
                ;;
            --no-sync-service)
                SYNC_SERVICE=false
                shift
                ;;
            --no-health-check)
                HEALTH_CHECK=false
                shift
                ;;
            --rollback)
                ROLLBACK=true
                shift
                ;;
            --dry-run)
                DRY_RUN=true
                shift
                ;;
            -h|--help)
                usage
                exit 0
                ;;
            *)
                die "Unknown option: $1 (run ./deploy.sh --help for usage)"
                ;;
        esac
    done
}

validate_inputs() {
    [[ -n "$REMOTE_HOST" ]] || die "Remote host must not be empty"
    local host_only="${REMOTE_HOST#*@}"
    [[ -n "$host_only" ]] || die "Remote host must not be empty"
    if [ -n "$REMOTE_USER" ]; then
        [[ "$REMOTE_USER" =~ ^[a-zA-Z0-9._-]+$ ]] || die "Invalid SSH user: $REMOTE_USER"
        REMOTE_HOST="${REMOTE_USER}@${host_only}"
    elif [ "$REMOTE_HOST" = "cave" ]; then
        REMOTE_HOST="leo@cave"
    fi
    [[ "$IMAGE_NAME" =~ ^[a-zA-Z0-9._/-]+$ ]] || die "Invalid image name: $IMAGE_NAME"
    [[ "$IMAGE_TAG" =~ ^[a-zA-Z0-9._-]+$ ]] || die "Invalid image tag: $IMAGE_TAG"
    [[ "$SERVICE_NAME" =~ ^[a-zA-Z0-9._@-]+$ ]] || die "Invalid systemd service name: $SERVICE_NAME"
    [[ "$REMOTE_APP_PORT" =~ ^[0-9]+$ ]] || die "Port must be a positive integer: $REMOTE_APP_PORT"
    [[ "$HEALTH_TIMEOUT" =~ ^[0-9]+$ ]] || die "Health timeout must be a positive integer: $HEALTH_TIMEOUT"
    local health_path_re='^/[a-zA-Z0-9._/?=&-]*$'
    [[ "$HEALTH_PATH" =~ $health_path_re ]] || die "Invalid health-check path: $HEALTH_PATH"
    if [ -n "$TARGET_PLATFORM" ] && [[ ! "$TARGET_PLATFORM" =~ ^[a-zA-Z0-9._/-]+$ ]]; then
        die "Invalid Docker platform: $TARGET_PLATFORM"
    fi
    if [ "$SYNC_SERVICE" = true ] && [ "$ROLLBACK" = false ] && [ ! -f "$SERVICE_FILE" ]; then
        die "Service unit file not found: $SERVICE_FILE"
    fi
}

check_local_tools() {
    command -v ssh >/dev/null 2>&1 || die "ssh is required but not installed"
    if [ "$ROLLBACK" = false ]; then
        command -v docker >/dev/null 2>&1 || die "docker is required but not installed"
        command -v gzip >/dev/null 2>&1 || die "gzip is required but not installed"
        if [ "$DRY_RUN" = false ]; then
            docker info >/dev/null 2>&1 || die "Local Docker daemon is not running or not accessible"
        fi
    fi
}

resolve_pytest_bin() {
    if [ -n "${DEPLOY_PYTEST_BIN:-}" ]; then
        printf '%s' "$DEPLOY_PYTEST_BIN"
    elif [ -x "$SCRIPT_DIR/.venv/bin/pytest" ]; then
        printf '%s' "$SCRIPT_DIR/.venv/bin/pytest"
    elif command -v pytest >/dev/null 2>&1; then
        command -v pytest
    else
        die "pytest not found (expected .venv/bin/pytest or pytest in PATH)"
    fi
}

run_tests() {
    if [ "$SKIP_TESTS" = true ]; then
        log "Skipping unit tests (--skip-tests)"
        return
    fi

    local pytest_bin
    pytest_bin="$(resolve_pytest_bin)"
    log "Running unit tests with ${pytest_bin}..."
    if [ "$DRY_RUN" = true ]; then
        log "[dry-run] ${pytest_bin} test/unit"
        return
    fi

    "$pytest_bin" test/unit || die "Unit tests failed; aborting deployment"
    log "Unit tests passed"
}

REMOTE_ARCH=""
REMOTE_UID=""
REMOTE_HAS_ENV="0"
REMOTE_DOCKER_MODE="direct"
REMOTE_SUDO_MODE="nopass"
REMOTE_SERVICE_SHA=""
REMOTE_DOCKER_CMD="docker"
REMOTE_SUDO_PREFIX=""

probe_remote() {
    if [ "$DRY_RUN" = true ]; then
        log "[dry-run] Would probe SSH host '${REMOTE_HOST}' for architecture, Docker permissions, ${REMOTE_ENV_FILE}, and /etc/systemd/system/${SERVICE_NAME}"
        REMOTE_ARCH="$(uname -m)"
        REMOTE_HAS_ENV="1"
        REMOTE_DOCKER_MODE="direct"
        REMOTE_SUDO_MODE="nopass"
        REMOTE_DOCKER_CMD="docker"
        REMOTE_SUDO_PREFIX="sudo -n"
        return
    fi

    local quoted_env quoted_unit probe_output line key val
    quoted_env="$(shell_quote "$REMOTE_ENV_FILE")"
    quoted_unit="$(shell_quote "/etc/systemd/system/${SERVICE_NAME}")"

    log "Probing remote host '${REMOTE_HOST}' over SSH..."
    probe_output="$(
        ssh -o ConnectTimeout=10 "$REMOTE_HOST" "
            set -eu
            printf 'arch=%s\n' \"\$(uname -m)\"
            printf 'uid=%s\n' \"\$(id -u)\"
            if [ -f ${quoted_env} ]; then
                printf 'has_env=1\n'
            else
                printf 'has_env=0\n'
            fi
            if docker info >/dev/null 2>&1; then
                printf 'docker_mode=direct\n'
            elif sudo -n docker info >/dev/null 2>&1; then
                printf 'docker_mode=sudo-nopass\n'
            else
                printf 'docker_mode=sudo-tty\n'
            fi
            if [ \"\$(id -u)\" = '0' ]; then
                printf 'sudo_mode=none\n'
            elif sudo -n true >/dev/null 2>&1; then
                printf 'sudo_mode=nopass\n'
            else
                printf 'sudo_mode=tty\n'
            fi
            if [ -f ${quoted_unit} ] && command -v sha256sum >/dev/null 2>&1; then
                printf 'service_sha=%s\n' \"\$(sha256sum ${quoted_unit} | awk '{print \$1}')\"
            else
                printf 'service_sha=missing\n'
            fi
        "
    )" || die "Failed to connect to '${REMOTE_HOST}' via SSH"

    while IFS='=' read -r key val; do
        case "$key" in
            arch) REMOTE_ARCH="$val" ;;
            uid) REMOTE_UID="$val" ;;
            has_env) REMOTE_HAS_ENV="$val" ;;
            docker_mode) REMOTE_DOCKER_MODE="$val" ;;
            sudo_mode) REMOTE_SUDO_MODE="$val" ;;
            service_sha) REMOTE_SERVICE_SHA="$val" ;;
        esac
    done <<< "$probe_output"

    case "$REMOTE_DOCKER_MODE" in
        direct) REMOTE_DOCKER_CMD="docker" ;;
        sudo-nopass) REMOTE_DOCKER_CMD="sudo -n docker" ;;
        sudo-tty) REMOTE_DOCKER_CMD="sudo docker" ;;
    esac

    case "$REMOTE_SUDO_MODE" in
        none) REMOTE_SUDO_PREFIX="" ;;
        nopass) REMOTE_SUDO_PREFIX="sudo -n" ;;
        tty) REMOTE_SUDO_PREFIX="sudo" ;;
    esac

    log "Remote '${REMOTE_HOST}': arch=${REMOTE_ARCH}, docker=${REMOTE_DOCKER_MODE}, sudo=${REMOTE_SUDO_MODE}"

    if [ "$REMOTE_HAS_ENV" != "1" ]; then
        die "Remote env file '${REMOTE_ENV_FILE}' not found on '${REMOTE_HOST}'. Create it before deploying."
    fi
}

run_remote_privileged() {
    local remote_cmd="$1"
    if [ "$DRY_RUN" = true ]; then
        log "[dry-run] ssh ${REMOTE_HOST} -- ${remote_cmd}"
        return
    fi

    if [ "$REMOTE_SUDO_MODE" = "tty" ]; then
        ssh -t "$REMOTE_HOST" "$remote_cmd"
    else
        ssh "$REMOTE_HOST" "$remote_cmd"
    fi
}

build_image() {
    local image_ref="${IMAGE_NAME}:${IMAGE_TAG}"
    local release_ref="${IMAGE_NAME}:${RELEASE_TAG}"
    local local_arch resolved_platform
    local -a build_args

    local_arch="$(uname -m)"
    resolved_platform="$TARGET_PLATFORM"
    if [ -z "$resolved_platform" ] && [ -n "$REMOTE_ARCH" ] && [ "$REMOTE_ARCH" != "$local_arch" ]; then
        resolved_platform="$(arch_to_platform "$REMOTE_ARCH")"
        if [ -n "$resolved_platform" ]; then
            log "Detected remote architecture '${REMOTE_ARCH}' (local '${local_arch}'); building for ${resolved_platform}"
        fi
    fi

    build_args=(build)
    if [ -n "$resolved_platform" ]; then
        build_args+=(--platform "$resolved_platform")
    fi
    build_args+=(-t "$image_ref" -t "$release_ref" "$SCRIPT_DIR")

    log "Building Docker image ${image_ref} (release ${release_ref})..."
    if [ "$DRY_RUN" = true ]; then
        log "[dry-run] docker ${build_args[*]}"
        return
    fi

    docker "${build_args[@]}"
}

transfer_and_load_image() {
    local image_ref="${IMAGE_NAME}:${IMAGE_TAG}"
    local release_ref="${IMAGE_NAME}:${RELEASE_TAG}"
    local previous_ref="${IMAGE_NAME}:previous"

    log "Transferring compressed image to '${REMOTE_HOST}' and loading into Docker..."
    if [ "$DRY_RUN" = true ]; then
        log "[dry-run] docker save ${image_ref} ${release_ref} | gzip -c | ssh ${REMOTE_HOST} 'tag existing as ${previous_ref}; gunzip | ${REMOTE_DOCKER_CMD} load'"
        return
    fi

    if [ "$REMOTE_DOCKER_MODE" = "sudo-tty" ]; then
        local remote_tmp="/tmp/dndcampaigncreator-deploy-$$.tar.gz"
        docker save "$image_ref" "$release_ref" \
            | gzip -c \
            | ssh "$REMOTE_HOST" "cat > '${remote_tmp}'"
        ssh -t "$REMOTE_HOST" "
            set -eu
            cleanup() { rm -f '${remote_tmp}'; }
            trap cleanup EXIT
            if sudo docker image inspect '${image_ref}' >/dev/null 2>&1; then
                sudo docker tag '${image_ref}' '${previous_ref}'
            fi
            gunzip -c '${remote_tmp}' | sudo docker load
        "
    else
        docker save "$image_ref" "$release_ref" \
            | gzip -c \
            | ssh "$REMOTE_HOST" "
                set -eu
                if ${REMOTE_DOCKER_CMD} image inspect '${image_ref}' </dev/null >/dev/null 2>&1; then
                    ${REMOTE_DOCKER_CMD} tag '${image_ref}' '${previous_ref}' </dev/null
                fi
                gunzip | ${REMOTE_DOCKER_CMD} load
            "
    fi
}

sync_and_restart_service() {
    local needs_sync=false
    local local_service_sha=""

    if [ "$SYNC_SERVICE" = true ] && [ "$ROLLBACK" = false ]; then
        local_service_sha="$(compute_sha256 "$SERVICE_FILE")"
        if [ -z "$local_service_sha" ] || [ "$REMOTE_SERVICE_SHA" != "$local_service_sha" ]; then
            needs_sync=true
        fi
    fi

    local quoted_unit
    quoted_unit="$(shell_quote "/etc/systemd/system/${SERVICE_NAME}")"

    if [ "$needs_sync" = true ]; then
        log "Syncing ${SERVICE_NAME} to '${REMOTE_HOST}:/etc/systemd/system/${SERVICE_NAME}' and restarting..."
        if [ "$DRY_RUN" = true ]; then
            log "[dry-run] Upload ${SERVICE_FILE} -> ${REMOTE_HOST}:/etc/systemd/system/${SERVICE_NAME}"
            log "[dry-run] ssh ${REMOTE_HOST} -- ${REMOTE_SUDO_PREFIX} systemctl daemon-reload && ${REMOTE_SUDO_PREFIX} systemctl enable ${SERVICE_NAME} && ${REMOTE_SUDO_PREFIX} systemctl restart ${SERVICE_NAME}"
            return
        fi

        if [ "$REMOTE_SUDO_MODE" = "tty" ]; then
            local remote_tmp_unit="/tmp/${SERVICE_NAME}.deploy.$$"
            ssh "$REMOTE_HOST" "cat > '${remote_tmp_unit}'" < "$SERVICE_FILE"
            run_remote_privileged "
                set -eu
                cleanup() { rm -f '${remote_tmp_unit}'; }
                trap cleanup EXIT
                sudo install -m 0644 '${remote_tmp_unit}' ${quoted_unit}
                sudo systemctl daemon-reload
                sudo systemctl enable '${SERVICE_NAME}'
                sudo systemctl restart '${SERVICE_NAME}'
            "
        else
            ssh "$REMOTE_HOST" "${REMOTE_SUDO_PREFIX} tee ${quoted_unit} >/dev/null" < "$SERVICE_FILE"
            run_remote_privileged "
                set -eu
                ${REMOTE_SUDO_PREFIX} chmod 0644 ${quoted_unit}
                ${REMOTE_SUDO_PREFIX} systemctl daemon-reload
                ${REMOTE_SUDO_PREFIX} systemctl enable '${SERVICE_NAME}'
                ${REMOTE_SUDO_PREFIX} systemctl restart '${SERVICE_NAME}'
            "
        fi
    else
        log "Restarting ${SERVICE_NAME} on '${REMOTE_HOST}'..."
        run_remote_privileged "set -eu; ${REMOTE_SUDO_PREFIX} systemctl restart '${SERVICE_NAME}'"
    fi
}

verify_deployment() {
    if [ "$HEALTH_CHECK" = false ]; then
        log "Skipping post-deploy health check (--no-health-check)"
        return
    fi

    local health_url="http://127.0.0.1:${REMOTE_APP_PORT}${HEALTH_PATH}"
    log "Waiting up to ${HEALTH_TIMEOUT}s for ${SERVICE_NAME} and ${health_url} on '${REMOTE_HOST}'..."
    if [ "$DRY_RUN" = true ]; then
        log "[dry-run] Poll systemctl is-active ${SERVICE_NAME} and HTTP ${health_url} on ${REMOTE_HOST}"
        return
    fi

    local quoted_url
    quoted_url="$(shell_quote "$health_url")"

    if ! ssh "$REMOTE_HOST" "
        set -eu
        deadline=\$(( \$(date +%s) + ${HEALTH_TIMEOUT} ))
        while [ \$(date +%s) -le \$deadline ]; do
            if systemctl is-active --quiet '${SERVICE_NAME}'; then
                if command -v curl >/dev/null 2>&1; then
                    code=\"\$(curl -sS -o /dev/null -w '%{http_code}' --max-time 5 ${quoted_url} || true)\"
                    case \"\$code\" in
                        2*|3*)
                            printf 'healthy (HTTP %s)\n' \"\$code\"
                            exit 0
                            ;;
                    esac
                elif command -v python3 >/dev/null 2>&1; then
                    if python3 -c \"import urllib.request; r = urllib.request.urlopen(${quoted_url}, timeout=5); exit(0 if r.status < 400 else 1)\" >/dev/null 2>&1; then
                        printf 'healthy\n'
                        exit 0
                    fi
                else
                    printf 'service active (no curl/python3 for HTTP check)\n'
                    exit 0
                fi
            fi
            sleep 2
        done
        exit 1
    "; then
        warn "Health check failed on '${REMOTE_HOST}'. Recent logs for ${SERVICE_NAME}:"
        if [ "$REMOTE_SUDO_MODE" = "tty" ]; then
            ssh "$REMOTE_HOST" "journalctl -u '${SERVICE_NAME}' -n 40 --no-pager 2>&1 || true" >&2 || true
        else
            ssh "$REMOTE_HOST" "${REMOTE_SUDO_PREFIX} journalctl -u '${SERVICE_NAME}' -n 40 --no-pager 2>&1 || true" >&2 || true
        fi
        if [ "$ROLLBACK" = false ]; then
            die "Deployment failed health check. To restore the previous image, run: ./deploy.sh --host ${REMOTE_HOST} --rollback"
        else
            die "Rollback failed health check."
        fi
    fi

    log "Remote service '${SERVICE_NAME}' is active and healthy"
}

perform_rollback() {
    local image_ref="${IMAGE_NAME}:${IMAGE_TAG}"
    local previous_ref="${IMAGE_NAME}:previous"

    log "Rolling back '${REMOTE_HOST}' from ${previous_ref} -> ${image_ref}..."
    if [ "$DRY_RUN" = true ]; then
        log "[dry-run] ssh ${REMOTE_HOST} -- ${REMOTE_DOCKER_CMD} tag ${previous_ref} ${image_ref} && ${REMOTE_SUDO_PREFIX} systemctl restart ${SERVICE_NAME}"
        verify_deployment
        return
    fi

    local rollback_cmd="
        set -eu
        if ! ${REMOTE_DOCKER_CMD} image inspect '${previous_ref}' >/dev/null 2>&1; then
            printf 'Previous image %s not found on remote host\n' '${previous_ref}' >&2
            exit 1
        fi
        ${REMOTE_DOCKER_CMD} tag '${previous_ref}' '${image_ref}'
        ${REMOTE_SUDO_PREFIX} systemctl restart '${SERVICE_NAME}'
    "

    if [ "$REMOTE_DOCKER_MODE" = "sudo-tty" ] || [ "$REMOTE_SUDO_MODE" = "tty" ]; then
        ssh -t "$REMOTE_HOST" "$rollback_cmd"
    else
        ssh "$REMOTE_HOST" "$rollback_cmd"
    fi

    verify_deployment
    log "Rollback complete on '${REMOTE_HOST}'"
}

main() {
    parse_args "$@"
    validate_inputs
    check_local_tools

    RELEASE_TAG="$(compute_release_tag)"

    if [ "$ROLLBACK" = true ]; then
        probe_remote
        perform_rollback
        return
    fi

    run_tests
    probe_remote
    build_image
    transfer_and_load_image
    sync_and_restart_service
    verify_deployment

    log "Deployment complete: ${IMAGE_NAME}:${IMAGE_TAG} (release ${RELEASE_TAG}) -> ${REMOTE_HOST}"
}

main "$@"
