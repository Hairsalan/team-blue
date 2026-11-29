#!/usr/bin/env bash
# =============================================================
# Add the Jenkins OpenID Connect client (Phase 6) to an EXISTING "blueportal" realm.
#
# A fresh Keycloak imports keycloak/realm/blueportal-realm.json, which already
# contains everything. A realm imported before Phase 6 gets, from that same file
# (partial import, existing objects are SKIPPED and never changed):
#   - confidential client "jenkins" (code flow + PKCE S256, HTTPS-only redirect
#     and logout URLs, claim "jenkins_roles" with its client roles)
#   - client roles jenkins-admin and jenkins-developer
# and then:
#   - the client secret is set to JENKINS_OIDC_CLIENT_SECRET (.env)
#   - admin.demo -> jenkins-admin, hr.demo -> jenkins-developer
#     (employee.demo gets no Jenkins role, so Jenkins refuses it)
# BluePortal's own client, realm roles and users are not modified.
#
# Idempotent. Runs inside the Keycloak container:
#   docker compose exec keycloak bash /opt/blueportal/keycloak-scripts/setup-jenkins-client.sh
# =============================================================
set -euo pipefail

KCADM=/opt/keycloak/bin/kcadm.sh
REALM=blueportal
REALM_FILE=/opt/keycloak/data/import/blueportal-realm.json
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
CONFIG="$WORK/kcadm.config"

: "${JENKINS_OIDC_CLIENT_SECRET:?JENKINS_OIDC_CLIENT_SECRET is not set (run scripts/new-env.ps1, then docker compose up -d keycloak)}"
: "${JENKINS_PUBLIC_URL:?JENKINS_PUBLIC_URL is not set}"
case "$JENKINS_PUBLIC_URL" in https://*) ;; *) echo "JENKINS_PUBLIC_URL must start with https://" >&2; exit 1 ;; esac

KC_CLI_PASSWORD="$KC_BOOTSTRAP_ADMIN_PASSWORD" "$KCADM" config credentials --config "$CONFIG" \
  --server http://localhost:8080 --realm master --user "$KC_BOOTSTRAP_ADMIN_USERNAME" >/dev/null

# Fill in the ${...} placeholders the same way the start-up import does.
content="$(cat "$REALM_FILE")"
for var in JENKINS_OIDC_CLIENT_SECRET JENKINS_PUBLIC_URL BLUEPORTAL_OIDC_CLIENT_SECRET BLUEPORTAL_PUBLIC_URL \
           BLUEPORTAL_DEMO_EMPLOYEE_PASSWORD BLUEPORTAL_DEMO_HR_PASSWORD BLUEPORTAL_DEMO_ADMIN_PASSWORD; do
  pattern='${'"$var"'}'
  content="${content//"$pattern"/"${!var:-}"}"
done
umask 077
printf '%s' "$content" > "$WORK/realm.json"

echo "Partial import (existing clients, roles and users are skipped):"
"$KCADM" create partialImport -r "$REALM" --config "$CONFIG" -s ifResourceExists=SKIP -f "$WORK/realm.json" -o \
  | grep -E '"(added|skipped|overwritten)"' | sed 's/^/  /'

ID=$("$KCADM" get clients -r "$REALM" -q clientId=jenkins --fields id --format csv --noquotes --config "$CONFIG")
[ -n "$ID" ] || { echo "Client jenkins was not created" >&2; exit 1; }

# Current secret and HTTPS URLs (also when the client already existed).
# The secret travels on stdin, never on a command line.
printf '{"secret":"%s","rootUrl":"%s","redirectUris":["%s/securityRealm/finishLogin"],"webOrigins":["%s"],"attributes":{"pkce.code.challenge.method":"S256","post.logout.redirect.uris":"%s/OicLogout"}}' \
  "$JENKINS_OIDC_CLIENT_SECRET" "$JENKINS_PUBLIC_URL" "$JENKINS_PUBLIC_URL" "$JENKINS_PUBLIC_URL" "$JENKINS_PUBLIC_URL" \
  | "$KCADM" update "clients/$ID" -r "$REALM" --config "$CONFIG" -f -

"$KCADM" add-roles -r "$REALM" --config "$CONFIG" --uusername admin.demo --cclientid jenkins --rolename jenkins-admin
"$KCADM" add-roles -r "$REALM" --config "$CONFIG" --uusername hr.demo --cclientid jenkins --rolename jenkins-developer

echo "Client jenkins:"
"$KCADM" get "clients/$ID" -r "$REALM" --config "$CONFIG" \
  | grep -E '"(clientId|publicClient|standardFlowEnabled|directAccessGrantsEnabled|fullScopeAllowed|rootUrl|redirectUris|pkce\.code\.challenge\.method|post\.logout\.redirect\.uris)"' \
  | sed 's/^/  /'
for user in admin.demo hr.demo employee.demo; do
  USER_ID=$("$KCADM" get users -r "$REALM" -q username="$user" -q exact=true --fields id --format csv --noquotes --config "$CONFIG")
  ROLES=$("$KCADM" get "users/$USER_ID/role-mappings/clients/$ID" -r "$REALM" --config "$CONFIG" --fields name --format csv --noquotes | tr '\n' ' ')
  echo "  $user Jenkins roles: ${ROLES:-(none)}"
done
