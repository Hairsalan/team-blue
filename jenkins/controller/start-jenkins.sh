#!/bin/bash
# =============================================================
# BluePortal Jenkins controller start-up (wraps the official jenkins.sh)
#
# 1. Trust Caddy's local root CA (public certificate only) IN ADDITION to the
#    JDK's public CAs, so Jenkins verifies https://sso.blueportal.localhost
#    (Keycloak) and still verifies https://github.com normally. TLS
#    verification is never disabled.
# 2. Choose the security configuration:
#      JENKINS_SECURITY_MODE=oidc  (default) Keycloak SSO + break-glass account
#      JENKINS_SECURITY_MODE=local recovery: ONLY the break-glass account
# 3. Secrets arrive as files in /run/secrets (Docker Compose secrets), not as
#    environment variables, so they never appear in Jenkins' "System
#    Information" page or in build environments.
# =============================================================
set -euo pipefail

fail() { echo "[blueportal-jenkins] ERROR: $*" >&2; exit 1; }

CA_FILE=/etc/blueportal/certs/blueportal-local-ca.crt
TRUSTSTORE=/tmp/blueportal-truststore.p12
CASC_DIR=/usr/share/jenkins/casc

# ---- 1. Trust store: JDK defaults + BluePortal local CA ----------------------
[ -s "$CA_FILE" ] || fail "$CA_FILE missing (is caddy-ca-export done? run: docker compose up -d)"
# "changeit" is the JDK's well-known default trust-store password, not a secret:
# a trust store holds only public certificates.
cp "$JAVA_HOME/lib/security/cacerts" "$TRUSTSTORE"
chmod 600 "$TRUSTSTORE"
keytool -importcert -noprompt -alias blueportal-local-ca -file "$CA_FILE" \
  -keystore "$TRUSTSTORE" -storepass changeit >/dev/null
echo "[blueportal-jenkins] Trusting the BluePortal local CA in addition to the JDK's public CAs."
export JAVA_OPTS="${JAVA_OPTS:-} -Djavax.net.ssl.trustStore=$TRUSTSTORE -Djavax.net.ssl.trustStorePassword=changeit"

# ---- 2. Secrets and security mode ------------------------------------------
for secret in jenkins_recovery_password jenkins_oidc_client_secret; do
  [ -s "/run/secrets/$secret" ] || fail "secret $secret is empty (run scripts/new-env.ps1, see README)"
done
[ "$(wc -c < /run/secrets/jenkins_recovery_password)" -ge 16 ] \
  || fail "JENKINS_RECOVERY_PASSWORD must be at least 16 characters"

MODE="${JENKINS_SECURITY_MODE:-oidc}"
case "$MODE" in
  oidc|local) ;;
  *) fail "JENKINS_SECURITY_MODE must be 'oidc' or 'local' (got '$MODE')" ;;
esac
CASC="$CASC_DIR/jenkins.yaml,$CASC_DIR/security-$MODE.yaml"

# Optional read-only GitHub credential (only needed if the repository is private).
if [ -s /run/secrets/github_readonly_token ]; then
  CASC="$CASC,$CASC_DIR/github-credentials.yaml"
  export BLUEPORTAL_GIT_CREDENTIALS_ID=github-readonly
  echo "[blueportal-jenkins] GitHub: using the read-only credential 'github-readonly'."
else
  export BLUEPORTAL_GIT_CREDENTIALS_ID=""
  echo "[blueportal-jenkins] GitHub: public repository, no credential configured."
fi
export CASC_JENKINS_CONFIG="$CASC"
echo "[blueportal-jenkins] Security mode: $MODE"

exec /usr/local/bin/jenkins.sh "$@"
