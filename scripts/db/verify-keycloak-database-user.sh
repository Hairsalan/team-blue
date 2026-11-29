#!/usr/bin/env bash
# =============================================================
# Proves the Keycloak database user is isolated from HR data:
#   - CANNOT read or change the original "employees" database
#   - CANNOT read the "blueportal" application database
#   - CANNOT read MySQL's internal user table
#   - CAN read its own "keycloak" database
#
#   docker compose exec mysql bash /opt/blueportal/db/verify-keycloak-database-user.sh
#
# Exit code 0 = all checks passed, 1 = at least one check failed.
# =============================================================
. /opt/blueportal/db/lib.sh

KC_USER="${KEYCLOAK_DB_USER:-keycloak}"
: "${KEYCLOAK_DB_PASSWORD:?KEYCLOAK_DB_PASSWORD is not set in the container environment}"
require_safe_password KEYCLOAK_DB_PASSWORD "$KEYCLOAK_DB_PASSWORD"
write_cnf kc "$KC_USER" "$KEYCLOAK_DB_PASSWORD"
mysql_kc() { mysql --defaults-extra-file="$BP_TMP/kc.cnf" -h 127.0.0.1 -N -B "$@"; }

status=0
pass() { printf '    PASS  %s\n' "$1"; }
bad()  { printf '    FAIL  %s\n' "$1"; status=1; }
expect_allowed() { if out=$(mysql_kc -e "$2" 2>&1); then pass "$1"; else bad "$1 -> $out"; fi; }
expect_denied() {
  if out=$(mysql_kc -e "$2" 2>&1); then
    bad "$1 -> was ALLOWED but should be denied"
  elif grep -qi "denied" <<<"$out"; then
    pass "$1"
  else
    bad "$1 -> unexpected error: $out"
  fi
}

log "Testing isolation of '${KC_USER}'..."
expect_denied  "read employees.salaries" "SELECT COUNT(*) FROM \`${EMPLOYEES_DB}\`.salaries"
expect_denied  "DELETE from employees (no-op probe)" "DELETE FROM \`${EMPLOYEES_DB}\`.departments WHERE 1=0"
expect_denied  "list tables in ${APP_DB}" "SHOW TABLES FROM \`${APP_DB}\`"
expect_denied  "read mysql.user (server accounts)" "SELECT COUNT(*) FROM mysql.user"
expect_allowed "use own keycloak database" "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='keycloak'"

if [ "$status" -eq 0 ]; then
  log "RESULT: PASS - '${KC_USER}' can only use the keycloak database."
else
  log "RESULT: FAIL - see the lines marked FAIL above."
fi
exit "$status"
