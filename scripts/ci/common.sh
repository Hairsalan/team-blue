#!/usr/bin/env bash
# =============================================================
# Shared settings for the CI/CD stage scripts (sourced, not run).
# They run on the Jenkins agent "blueportal-docker", from the checked-out
# workspace, and talk to the host's Docker engine through the mounted socket.
# =============================================================
set -euo pipefail

# The same .env as "docker compose" on the host (mounted read-only into the
# agent as a Compose secret). Values are never printed.
ENV_FILE="${BLUEPORTAL_ENV_FILE:-/run/secrets/blueportal_env}"
PROJECT=blueportal                  # Compose project of the running stack
APP_IMAGE=blueportal-app
BUILD_NUMBER="${BUILD_NUMBER:?run inside Jenkins (BUILD_NUMBER is not set)}"
CANDIDATE="$APP_IMAGE:ci-$BUILD_NUMBER"     # built and tested in "Automated tests"
RELEASE="$APP_IMAGE:build-$BUILD_NUMBER"    # same image, tagged in "Build"
DEPLOYED="$APP_IMAGE:dev"                   # what the app service runs
CA_FILE=/etc/blueportal/certs/blueportal-local-ca.crt
GIT_COMMIT="${GIT_COMMIT:-$(git rev-parse HEAD)}"
BUILD_LABEL="${BUILD_LABEL:-Jenkins #$BUILD_NUMBER}"

step() { printf '\n==> %s\n' "$*"; }
ok()   { printf '    ok  %s\n' "$*"; }
fail() { printf '\nFAILED: %s\n' "$*" >&2; exit 1; }

[ -r "$ENV_FILE" ] || fail "$ENV_FILE is not readable (is the agent started by docker compose --profile ci?)"

compose() {
  docker compose --env-file "$ENV_FILE" --project-name "$PROJECT" --file docker-compose.yml "$@"
}

# A non-secret value from the .env file (with a default).
setting() {
  local value
  value="$(grep -E "^$1=" "$ENV_FILE" | tail -n 1 | cut -d= -f2- || true)"
  printf '%s' "${value:-$2}"
}

health_of() {  # health (or state) of a service's container
  local id
  id="$(compose ps --quiet "$1" 2>/dev/null | head -n 1)"
  [ -n "$id" ] || { echo "missing"; return; }
  docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$id"
}

ensure_redis() {  # Phase 8: start the Redis cache if it is not running, then wait for it
  if [ "$(health_of redis)" != healthy ]; then
    compose up --detach --no-deps redis >/dev/null
  fi
  wait_healthy redis 60
}

wait_healthy() {  # wait_healthy SERVICE SECONDS
  local status="" waited=0
  while [ "$waited" -lt "$2" ]; do
    status="$(health_of "$1")"
    case "$status" in healthy) ok "$1 is healthy (${waited}s)"; return 0 ;; unhealthy|exited|dead|missing) break ;; esac
    sleep 5; waited=$((waited + 5))
  done
  fail "$1 is not healthy (status: ${status:-unknown})"
}
