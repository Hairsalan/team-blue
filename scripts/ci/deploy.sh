#!/usr/bin/env bash
# Stage "Deploy": run the tested release image as the "app" service.
#   - only the app container is replaced (docker compose up --no-deps app);
#     MySQL, Keycloak, Caddy and Jenkins keep running untouched (checked below)
#   - no volume is ever removed (there is no "down" in this pipeline) and the
#     employees database is never imported, migrated or written; at start-up
#     the app only migrates its own "blueportal" database
#   - the previous image is remembered for an automatic rollback
source "$(dirname "$0")/common.sh"

containers_of_other_services() {
  for service in mysql keycloak caddy; do printf '%s=%s ' "$service" "$(compose ps --quiet "$service")"; done
}

step "Current state"
before="$(containers_of_other_services)"
previous="$(docker image inspect --format '{{.Id}}' "$DEPLOYED" 2>/dev/null || echo none)"
echo "$previous" > .deploy-previous-image
ok "running image: $(echo "$previous" | cut -c1-19) (kept for rollback)"

step "Redis cache (Phase 8)"
ensure_redis

step "Deploy $RELEASE (app service only)"
docker tag "$RELEASE" "$DEPLOYED"
compose up --detach --no-deps --no-build app
ok "app container started from $(docker inspect --format '{{.Image}}' "$(compose ps --quiet app)" | cut -c1-19)"

step "Unrelated services were not restarted"
after="$(containers_of_other_services)"
[ "$before" = "$after" ] || fail "other containers changed: before [$before] after [$after]"
ok "mysql, keycloak and caddy containers unchanged"
