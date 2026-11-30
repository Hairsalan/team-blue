#!/usr/bin/env bash
# =============================================================
# Role-based multi-factor authentication (Phase 9) for the "blueportal" realm.
#
#   setup-mfa.sh            enable (idempotent; existing AND fresh installations)
#   setup-mfa.sh --status   show the configuration and who has enrolled (no secrets)
#   setup-mfa.sh --disable  rollback: bind Keycloak's built-in flows again
#
# What it configures (Keycloak-native, nothing custom):
#   - realm role "mfa-required", a composite part of the roles "hr" and "admin"
#     (never "employee"): every HR user and every administrator needs MFA, also
#     when they hold other roles too
#   - browser flow "blueportal-browser" (BluePortal, Jenkins, account console):
#       password, then for mfa-required users: TOTP authenticator app or a
#       single-use recovery code; users who have not enrolled yet MUST set up
#       the authenticator (QR code, verified with a code) and recovery codes
#       before the sign-in completes. Everyone else: unchanged (OTP only if
#       they set it up themselves, like Keycloak's default flow).
#   - direct grant flow "blueportal-direct-grant": the same rule for password
#     grants (e.g. the realm's admin-cli client), so they cannot bypass MFA
#   - required actions CONFIGURE_TOTP and CONFIGURE_RECOVERY_AUTHN_CODES enabled
#
# Existing clients, users, roles, passwords and employee mappings are not
# touched. The master realm (Keycloak's own administrator) is never changed.
#
#   docker compose exec keycloak bash /opt/blueportal/keycloak-scripts/setup-mfa.sh
# =============================================================
set -euo pipefail

KCADM=/opt/keycloak/bin/kcadm.sh
REALM=blueportal
ROLE=mfa-required
BROWSER=blueportal-browser
DIRECT=blueportal-direct-grant
VERSION="BluePortal role-based MFA v3"      # change to rebuild the flows
CONFIG="$(mktemp)"
trap 'rm -f "$CONFIG"' EXIT

KC_CLI_PASSWORD="$KC_BOOTSTRAP_ADMIN_PASSWORD" "$KCADM" config credentials --config "$CONFIG" \
  --server http://localhost:8080 --realm master --user "$KC_BOOTSTRAP_ADMIN_USERNAME" >/dev/null

k()    { "$KCADM" "$@" -r "$REALM" --config "$CONFIG"; }
realm(){ "$KCADM" "$@" --config "$CONFIG"; }
say()  { printf '%s\n' "$*"; }

bindings() { realm get "realms/$REALM" --fields browserFlow,directGrantFlow --format csv --noquotes; }

bind() {  # bind BROWSER_FLOW DIRECT_GRANT_FLOW
  realm update "realms/$REALM" -s "browserFlow=$1" -s "directGrantFlow=$2"
}

flow_description() {  # empty if the flow does not exist
  k get authentication/flows --fields alias,description --format csv --noquotes | grep "^$1," | cut -d, -f2- || true
}

# ---- status -------------------------------------------------------------------
status() {
  say "Flow bindings (browser, direct grant): $(bindings)"
  say "Flow $BROWSER: $(flow_description "$BROWSER")"
  k get "authentication/flows/$BROWSER/executions" --fields level,requirement,displayName --format csv --noquotes 2>/dev/null \
    | while IFS=, read -r level requirement name; do printf '  %*s%-44s %s\n' $((level * 2)) '' "$name" "$requirement"; done || true
  say "Role $ROLE is part of: $(for r in employee hr admin; do k get "roles/$r/composites" --fields name --format csv --noquotes 2>/dev/null | grep -qx "$ROLE" && printf '%s ' "$r"; done)"
  say "Users who need MFA and their second factors (credential types only, never secrets):"
  for user_id in $(k get users --fields id --format csv --noquotes); do
    if k get "users/$user_id/role-mappings/realm/composite" --fields name --format csv --noquotes | grep -qx "$ROLE"; then
      name=$(k get "users/$user_id" --fields username --format csv --noquotes)
      types=$(k get "users/$user_id/credentials" --fields type --format csv --noquotes | { grep -v '^password$' || true; } | sort | tr '\n' ' ')
      pending=$(k get "users/$user_id" --fields requiredActions --format csv --noquotes || true)
      say "  $name: ${types:-not enrolled yet (setup is forced at the next sign-in)} ${pending:+pending: $pending}"
    fi
  done
}

# ---- flow building helpers ----------------------------------------------------
add_execution() {  # add_execution FLOW PROVIDER -> execution id
  k create "authentication/flows/$1/executions/execution" -s "provider=$2" -i
}

add_subflow() {  # add_subflow PARENT ALIAS DESCRIPTION
  k create "authentication/flows/$1/executions/flow" -s "alias=$2" -s type=basic-flow -s "description=$3" >/dev/null
}

declare -A NEXT_PRIORITY   # per flow: executions run in ascending priority (Keycloak 25+)

requirement() {  # requirement FLOW MATCH REQUIREMENT  (MATCH = provider id or sub-flow alias, direct children only)
  # Also sets an explicit priority: executions created through the API all get
  # the same priority, which would leave their order undefined.
  local id="" eid level provider name priority
  priority=$(( ${NEXT_PRIORITY[$1]:-0} + 10 ))
  NEXT_PRIORITY[$1]=$priority
  # (the Keycloak image has no awk: parse the CSV with bash)
  while IFS=, read -r eid level provider name; do
    if [ "$level" = 0 ] && { [ "$provider" = "$2" ] || [ "$name" = "$2" ]; }; then id=$eid; break; fi
  done < <(k get "authentication/flows/$1/executions" --fields id,level,providerId,displayName --format csv --noquotes)
  [ -n "$id" ] || { echo "execution $2 not found in $1" >&2; exit 1; }
  k update "authentication/flows/$1/executions" -b "{\"id\":\"$id\",\"requirement\":\"$3\",\"priority\":$priority}"
}

configure() {  # configure EXECUTION_ID ALIAS JSON_CONFIG
  k create "authentication/executions/$1/config" -b "{\"alias\":\"$2\",\"config\":$3}" >/dev/null
}

step() {  # step FLOW PROVIDER REQUIREMENT [CONFIG_ALIAS CONFIG_JSON]
  local id
  id=$(add_execution "$1" "$2")
  requirement "$1" "$2" "$3"
  if [ $# -ge 5 ]; then configure "$id" "$4" "$5"; fi
}

second_factor_choice() {  # OTP or a recovery code ("Try another way")
  step "$1" auth-otp-form ALTERNATIVE
  step "$1" auth-recovery-authn-code-form ALTERNATIVE
}

build_browser_flow() {
  k create authentication/flows -s "alias=$BROWSER" -s providerId=basic-flow -s topLevel=true -s builtIn=false \
    -s "description=$VERSION: password; TOTP or recovery code for role $ROLE" >/dev/null
  step "$BROWSER" auth-cookie ALTERNATIVE

  add_subflow "$BROWSER" blueportal-forms "Username and password, then role-based MFA"
  requirement "$BROWSER" blueportal-forms ALTERNATIVE
  step blueportal-forms auth-username-password-form REQUIRED

  add_subflow blueportal-forms blueportal-mfa-required "Only for users with role $ROLE (HR, administrators)"
  requirement blueportal-forms blueportal-mfa-required CONDITIONAL
  step blueportal-mfa-required conditional-user-role REQUIRED blueportal-has-mfa-required \
    "{\"condUserRole\":\"$ROLE\",\"negate\":\"false\"}"

  add_subflow blueportal-mfa-required blueportal-mfa-sign-in "Enrolled users: authenticator code or a recovery code"
  requirement blueportal-mfa-required blueportal-mfa-sign-in CONDITIONAL
  step blueportal-mfa-sign-in conditional-user-configured REQUIRED
  second_factor_choice blueportal-mfa-sign-in

  add_subflow blueportal-mfa-required blueportal-mfa-enrolment "Not enrolled yet: setup of the authenticator app and recovery codes is mandatory"
  requirement blueportal-mfa-required blueportal-mfa-enrolment CONDITIONAL
  step blueportal-mfa-enrolment conditional-sub-flow-executed REQUIRED blueportal-not-enrolled \
    '{"flow_to_check":"blueportal-mfa-sign-in","check_result":"not-executed"}'
  step blueportal-mfa-enrolment auth-otp-form REQUIRED
  step blueportal-mfa-enrolment auth-recovery-authn-code-form REQUIRED

  add_subflow blueportal-forms blueportal-optional-2fa "Everyone else: second factor only if they set one up themselves"
  requirement blueportal-forms blueportal-optional-2fa CONDITIONAL
  step blueportal-optional-2fa conditional-user-role REQUIRED blueportal-has-not-mfa-required \
    "{\"condUserRole\":\"$ROLE\",\"negate\":\"true\"}"
  step blueportal-optional-2fa conditional-user-configured REQUIRED
  second_factor_choice blueportal-optional-2fa
}

build_direct_grant_flow() {
  k create authentication/flows -s "alias=$DIRECT" -s providerId=basic-flow -s topLevel=true -s builtIn=false \
    -s "description=$VERSION: password grant needs an OTP for role $ROLE" >/dev/null
  step "$DIRECT" direct-grant-validate-username REQUIRED
  step "$DIRECT" direct-grant-validate-password REQUIRED
  add_subflow "$DIRECT" blueportal-direct-grant-mfa "Role $ROLE: an OTP is always required (no enrolment here)"
  requirement "$DIRECT" blueportal-direct-grant-mfa CONDITIONAL
  step blueportal-direct-grant-mfa conditional-user-role REQUIRED blueportal-grant-has-mfa-required \
    "{\"condUserRole\":\"$ROLE\",\"negate\":\"false\"}"
  step blueportal-direct-grant-mfa direct-grant-validate-otp REQUIRED
  add_subflow "$DIRECT" blueportal-direct-grant-optional-otp "Everyone else: OTP only if configured"
  requirement "$DIRECT" blueportal-direct-grant-optional-otp CONDITIONAL
  # Without this, mfa-required users would have the same (single-use) code
  # validated twice and always be refused.
  step blueportal-direct-grant-optional-otp conditional-user-role REQUIRED blueportal-grant-has-not-mfa-required \
    "{\"condUserRole\":\"$ROLE\",\"negate\":\"true\"}"
  step blueportal-direct-grant-optional-otp conditional-user-configured REQUIRED
  step blueportal-direct-grant-optional-otp direct-grant-validate-otp REQUIRED
}

# ---- main ---------------------------------------------------------------------
case "${1:-}" in
  --status) status; exit 0 ;;
  --disable)
    bind browser "direct grant"
    say "MFA policy disabled: realm $REALM uses Keycloak's built-in flows again (users who enrolled keep"
    say "their authenticator and are still asked for it). Re-enable with: setup-mfa.sh"
    exit 0 ;;
  "") ;;
  *) echo "usage: setup-mfa.sh [--status | --disable]" >&2; exit 2 ;;
esac

# 1. Role mfa-required, part of hr and admin (never employee).
if ! k get "roles/$ROLE" >/dev/null 2>&1; then
  k create roles -s "name=$ROLE" \
    -s "description=Multi-factor authentication required (TOTP or recovery code). Part of hr and admin; never assign to employee." >/dev/null
  say "Created realm role $ROLE."
fi
ROLE_ID=$(k get "roles/$ROLE" --fields id --format csv --noquotes)
for parent in hr admin; do
  if ! k get "roles/$parent/composites" --fields name --format csv --noquotes | grep -qx "$ROLE"; then
    k create "roles/$parent/composites" -b "[{\"id\":\"$ROLE_ID\"}]" >/dev/null
    say "Role $parent now includes $ROLE."
  fi
done
if k get roles/employee/composites --fields name --format csv --noquotes 2>/dev/null | grep -qx "$ROLE"; then
  echo "ERROR: the employee role must not include $ROLE" >&2; exit 1
fi

# 2. Required actions for enrolment.
for action in CONFIGURE_TOTP CONFIGURE_RECOVERY_AUTHN_CODES; do
  k update "authentication/required-actions/$action" -s enabled=true
done

# 3. Flows (rebuilt only when missing or of another version).
if [ "$(flow_description "$BROWSER")" != "$VERSION: password; TOTP or recovery code for role $ROLE" ] \
   || [ "$(flow_description "$DIRECT")" != "$VERSION: password grant needs an OTP for role $ROLE" ]; then
  say "Building the flows $BROWSER and $DIRECT ($VERSION)..."
  # Built-in flows stay bound while the new ones are built (a few seconds).
  bind browser "direct grant"
  for flow in "$BROWSER" "$DIRECT"; do
    while IFS=, read -r id alias; do
      [ "$alias" = "$flow" ] && k delete "authentication/flows/$id"
    done < <(k get authentication/flows --fields id,alias --format csv --noquotes)
  done
  build_browser_flow
  build_direct_grant_flow
fi

# 4. Bind them (idempotent).
bind "$BROWSER" "$DIRECT"
say "Role-based MFA is ON for realm $REALM."
status
