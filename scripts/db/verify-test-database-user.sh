#!/usr/bin/env bash
# =============================================================
# Proves the automated-test user is fully isolated from real data:
#   - CANNOT read or change the original "employees" database
#   - CANNOT read the "blueportal" application database
#   - CANNOT read MySQL's internal user table
#   - CAN create and drop tables in its own throw-away test database
#
#   docker compose exec mysql bash /opt/blueportal/db/verify-test-database-user.sh
#
# Exit code 0 = all checks passed, 1 = at least one check failed.
# =============================================================
. /opt/blueportal/db/lib.sh

TEST_USER="${BLUEPORTAL_TEST_DB_USER:-blueportal_test}"
: "${BLUEPORTAL_TEST_DB_PASSWORD:?BLUEPORTAL_TEST_DB_PASSWORD is not set in the container environment}"
require_safe_password BLUEPORTAL_TEST_DB_PASSWORD "$BLUEPORTAL_TEST_DB_PASSWORD"
write_cnf test "$TEST_USER" "$BLUEPORTAL_TEST_DB_PASSWORD"
mysql_test() { mysql --defaults-extra-file="$BP_TMP/test.cnf" -h 127.0.0.1 -N -B "$@"; }

status=0
pass() { printf '    PASS  %s\n' "$1"; }
bad()  { printf '    FAIL  %s\n' "$1"; status=1; }
expect_allowed() { if out=$(mysql_test -e "$2" 2>&1); then pass "$1"; else bad "$1 -> $out"; fi; }
expect_denied() {
  if out=$(mysql_test -e "$2" 2>&1); then
    bad "$1 -> was ALLOWED but should be denied"
  elif grep -qi "denied" <<<"$out"; then
    pass "$1"
  else
    bad "$1 -> unexpected error: $out"
  fi
}

log "Testing isolation of '${TEST_USER}'..."

expect_denied "read employees.departments" "SELECT COUNT(*) FROM \`${EMPLOYEES_DB}\`.departments"
expect_denied "DELETE from employees (no-op probe)" "DELETE FROM \`${EMPLOYEES_DB}\`.departments WHERE 1=0"
expect_denied "DROP table in employees (non-existent table probe)" \
  "DROP TABLE IF EXISTS \`${EMPLOYEES_DB}\`.bp_permission_probe_does_not_exist"
expect_denied "list tables in ${APP_DB}" "SHOW TABLES FROM \`${APP_DB}\`"
expect_denied "read mysql.user (server accounts)" "SELECT COUNT(*) FROM mysql.user"

# Own throw-away database: create it only if absent, and remove it again if we created it.
existed=$(mysql_root -N -B -e "SELECT COUNT(*) FROM information_schema.schemata WHERE schema_name='test_blueportal'")
expect_allowed "create/use/drop a table in test_blueportal" \
  "CREATE DATABASE IF NOT EXISTS test_blueportal;
   CREATE TABLE test_blueportal.bp_permission_probe (id INT PRIMARY KEY);
   DROP TABLE test_blueportal.bp_permission_probe;"
if [ "$existed" = "0" ]; then
  mysql_root -e "DROP DATABASE IF EXISTS test_blueportal"
fi

if [ "$status" -eq 0 ]; then
  log "RESULT: PASS - '${TEST_USER}' can only use throw-away test databases."
else
  log "RESULT: FAIL - see the lines marked FAIL above."
fi
exit "$status"
