#!/usr/bin/env bash
# Stage "Health check": the new container is healthy, runs the release image,
# and BluePortal answers correctly through Caddy over HTTPS.
source "$(dirname "$0")/common.sh"

step "Container health"
wait_healthy app 240
running="$(docker inspect --format '{{.Image}}' "$(compose ps --quiet app)")"
[ "$running" = "$(docker image inspect --format '{{.Id}}' "$RELEASE")" ] || fail "the app container does not run $RELEASE"
ok "app runs $RELEASE (commit ${GIT_COMMIT:0:12})"

step "BluePortal through Caddy (HTTPS, certificate verified against the local CA)"
python3 "$(dirname "$0")/check_https.py" "$(setting BLUEPORTAL_HOST blueportal.localhost)" "$CA_FILE"

printf '\nDEPLOYMENT SUCCESSFUL: %s is live at https://%s\n' "$BUILD_LABEL" "$(setting BLUEPORTAL_HOST blueportal.localhost)"
