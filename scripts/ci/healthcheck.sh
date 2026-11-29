#!/usr/bin/env bash
# Stage "Health check": the new container is healthy, runs the release image,
# and BluePortal answers correctly through Caddy over HTTPS.
source "$(dirname "$0")/common.sh"

step "Container health"
wait_healthy app 240
running="$(docker inspect --format '{{.Image}}' "$(compose ps --quiet app)")"
[ "$running" = "$(docker image inspect --format '{{.Id}}' "$RELEASE")" ] || fail "the app container does not run $RELEASE"
ok "app runs $RELEASE (commit ${GIT_COMMIT:0:12})"

step "Redis cache reachable from the new app version"
compose exec -T app python manage.py cache --check >/dev/null 2>&1 \
  || fail "the app cannot reach Redis (it would still work on the MySQL cache, but the deployment is not healthy)"
ok "app reaches Redis (python manage.py cache --check)"

step "BluePortal through Caddy (HTTPS, certificate verified against the local CA)"
python3 "$(dirname "$0")/check_https.py" "$(setting BLUEPORTAL_HOST blueportal.localhost)" "$CA_FILE"

printf '\nDEPLOYMENT SUCCESSFUL: %s is live at https://%s\n' "$BUILD_LABEL" "$(setting BLUEPORTAL_HOST blueportal.localhost)"
