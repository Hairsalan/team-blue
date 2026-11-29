#!/usr/bin/env bash
# Stage "Build": produce the release image and prove it is exactly the image
# that passed the tests (same image ID), then check it before deployment.
# Both builds use --provenance=false --sbom=false: build attestations carry a
# timestamp, which would give every (even fully cached) build a new image ID.
source "$(dirname "$0")/common.sh"

step "Build and tag the release image $RELEASE"
docker build \
  --provenance=false --sbom=false \
  --build-context realm=keycloak/realm \
  --build-arg BLUEPORTAL_BUILD="$BUILD_LABEL" \
  --build-arg GIT_COMMIT="$GIT_COMMIT" \
  --tag "$RELEASE" \
  app
tested="$(docker image inspect --format '{{.Id}}' "$CANDIDATE")"
release="$(docker image inspect --format '{{.Id}}' "$RELEASE")"
[ "$tested" = "$release" ] || fail "release image $release differs from the tested image $tested"
ok "identical to the tested image ($(echo "$release" | cut -c1-19))"

step "Image checks"
inspect() { docker image inspect --format "$1" "$RELEASE"; }
[ "$(inspect '{{index .Config.Labels "org.opencontainers.image.revision"}}')" = "$GIT_COMMIT" ] \
  || fail "image label does not name commit $GIT_COMMIT"
ok "labelled with commit $GIT_COMMIT"
[ "$(inspect '{{.Config.User}}')" = "blueportal" ] || fail "image must run as the unprivileged user 'blueportal'"
ok "runs as the unprivileged user 'blueportal'"
ok "size $(( $(inspect '{{.Size}}') / 1048576 )) MB"

step "Django deployment checks with the production settings (no network, throw-away secrets)"
# Two warnings are deliberate decisions of Phase 4 (see app/blueportal/settings.py):
#   security.W005  HSTS includeSubDomains is off: HSTS covers only blueportal.localhost itself
#   security.W021  HSTS preload is off: a private .localhost name cannot be preloaded
# Any OTHER warning or error fails the build.
docker run --rm --network none \
  --env DJANGO_SECRET_KEY="$(od -An -N48 -tx1 /dev/urandom | tr -d ' \n')" \
  --env BLUEPORTAL_OIDC_CLIENT_SECRET=deploy-check-only \
  "$RELEASE" python -c '
import django, os
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "blueportal.settings")
django.setup()
from django.core import checks
accepted = {"security.W005", "security.W021"}
issues = [m for m in checks.run_checks(include_deployment_checks=True) if m.level >= checks.WARNING]
for message in issues:
    print(("    accepted  " if message.id in accepted else "    PROBLEM   ") + str(message))
raise SystemExit(1 if [m for m in issues if m.id not in accepted] else 0)
' || fail "manage.py check --deploy found problems"
ok "deployment checks pass (only the two documented HSTS decisions are reported)"
