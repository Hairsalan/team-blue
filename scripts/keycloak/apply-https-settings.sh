#!/usr/bin/env bash
# =============================================================
# Apply the Phase 4 HTTPS settings to an EXISTING "blueportal" realm.
#
# A fresh Keycloak imports keycloak/realm/blueportal-realm.json, which already
# contains these settings. A realm imported before Phase 4 still has the old
# http://localhost:8000 redirect URIs; this script updates it in place:
#   - client "blueportal-web": HTTPS-only redirect, post-logout and web-origin URLs
#   - realm: sslRequired = all (HTTPS for every request, behind Caddy)
#
# Idempotent. Runs inside the Keycloak container:
#   docker compose exec keycloak bash /opt/blueportal/keycloak-scripts/apply-https-settings.sh
# =============================================================
set -euo pipefail

KCADM=/opt/keycloak/bin/kcadm.sh
CONFIG="$(mktemp)"
trap 'rm -f "$CONFIG"' EXIT
REALM=blueportal
CLIENT_ID=blueportal-web
APP_URL="${BLUEPORTAL_PUBLIC_URL:?BLUEPORTAL_PUBLIC_URL is not set}"

case "$APP_URL" in https://*) ;; *) echo "BLUEPORTAL_PUBLIC_URL must start with https://" >&2; exit 1 ;; esac

# Authenticate as Keycloak's own administrator. KC_CLI_PASSWORD keeps the
# password out of the process list.
KC_CLI_PASSWORD="$KC_BOOTSTRAP_ADMIN_PASSWORD" "$KCADM" config credentials --config "$CONFIG" \
  --server http://localhost:8080 --realm master --user "$KC_BOOTSTRAP_ADMIN_USERNAME" >/dev/null

ID=$("$KCADM" get clients -r "$REALM" -q clientId="$CLIENT_ID" --fields id --format csv --noquotes --config "$CONFIG")
[ -n "$ID" ] || { echo "Client $CLIENT_ID not found" >&2; exit 1; }

"$KCADM" update "clients/$ID" -r "$REALM" --config "$CONFIG" \
  -s "rootUrl=$APP_URL" \
  -s "redirectUris=[\"$APP_URL/oidc/callback/\"]" \
  -s "webOrigins=[\"$APP_URL\"]" \
  -s "attributes.\"post.logout.redirect.uris\"=$APP_URL/accounts/logged-out/"

"$KCADM" update "realms/$REALM" --config "$CONFIG" -s sslRequired=all

echo "Client $CLIENT_ID now allows only:"
"$KCADM" get "clients/$ID" -r "$REALM" --config "$CONFIG" \
  | grep -E '"(rootUrl|redirectUris|webOrigins|post\.logout\.redirect\.uris|pkce\.code\.challenge\.method)"' | sed 's/^/  /'
echo "Realm $REALM sslRequired: $("$KCADM" get "realms/$REALM" --config "$CONFIG" --fields sslRequired --format csv --noquotes)"
