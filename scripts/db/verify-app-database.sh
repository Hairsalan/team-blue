#!/usr/bin/env bash
# =============================================================
# Proves the restricted application user's permissions by trying them:
#   - CAN read the original employees database (tables and views)
#   - CANNOT change it (all write probes are harmless no-ops and
#     are expected to be rejected with "access denied")
#   - CAN create/modify/drop tables in the BluePortal database
#   - CANNOT read MySQL's internal user table
#
#   docker compose exec mysql bash /opt/blueportal/db/verify-app-database.sh
#
# Exit code 0 = all checks passed, 1 = at least one check failed.
# =============================================================
. /opt/blueportal/db/lib.sh

: "${BLUEPORTAL_DB_PASSWORD:?BLUEPORTAL_DB_PASSWORD is not set in the container environment}"
require_safe_password BLUEPORTAL_DB_PASSWORD "$BLUEPORTAL_DB_PASSWORD"
write_cnf app "$APP_USER" "$BLUEPORTAL_DB_PASSWORD"
# Connect over TCP, like the Django container will.
mysql_app() { mysql --defaults-extra-file="$BP_TMP/app.cnf" -h 127.0.0.1 -N -B "$@"; }

status=0
pass() { printf '    PASS  %s\n' "$1"; }
bad()  { printf '    FAIL  %s\n' "$1"; status=1; }

expect_allowed() {   # expect_allowed <description> <sql>
  if out=$(mysql_app -e "$2" 2>&1); then pass "$1"; else bad "$1 -> $out"; fi
}
expect_denied() {    # expect_denied <description> <sql>
  if out=$(mysql_app -e "$2" 2>&1); then
    bad "$1 -> was ALLOWED but should be denied"
  elif grep -qi "denied" <<<"$out"; then
    pass "$1"
  else
    bad "$1 -> unexpected error: $out"
  fi
}

log "Testing permissions of '${APP_USER}'..."

# Read access to the original data.
expect_allowed "read employees.departments" \
  "SELECT COUNT(*) FROM \`${EMPLOYEES_DB}\`.departments"
expect_allowed "read view employees.current_dept_emp" \
  "SELECT emp_no FROM \`${EMPLOYEES_DB}\`.current_dept_emp LIMIT 1"

# Write attempts against the original data. Each statement would change
# nothing even if allowed (WHERE 1=0 / IF EXISTS on a non-existent table).
expect_denied "INSERT into employees (no-op probe)" \
  "INSERT INTO \`${EMPLOYEES_DB}\`.departments SELECT * FROM \`${EMPLOYEES_DB}\`.departments WHERE 1=0"
expect_denied "UPDATE employees (no-op probe)" \
  "UPDATE \`${EMPLOYEES_DB}\`.departments SET dept_name=dept_name WHERE 1=0"
expect_denied "DELETE from employees (no-op probe)" \
  "DELETE FROM \`${EMPLOYEES_DB}\`.departments WHERE 1=0"
expect_denied "DROP table in employees (non-existent table probe)" \
  "DROP TABLE IF EXISTS \`${EMPLOYEES_DB}\`.bp_permission_probe_does_not_exist"
expect_denied "CREATE table in employees" \
  "CREATE TABLE \`${EMPLOYEES_DB}\`.bp_permission_probe (id INT)"
# Safety net: if the CREATE probe ever succeeded, remove it as root.
mysql_root -e "DROP TABLE IF EXISTS \`${EMPLOYEES_DB}\`.bp_permission_probe"

# Full control of the application's own schema.
expect_allowed "create/insert/select/drop in ${APP_DB}" \
  "CREATE TABLE \`${APP_DB}\`.bp_permission_probe (id INT PRIMARY KEY);
   INSERT INTO \`${APP_DB}\`.bp_permission_probe VALUES (1);
   SELECT COUNT(*) FROM \`${APP_DB}\`.bp_permission_probe;
   DROP TABLE \`${APP_DB}\`.bp_permission_probe;"
mysql_root -e "DROP TABLE IF EXISTS \`${APP_DB}\`.bp_permission_probe"

# No access to MySQL internals.
expect_denied "read mysql.user (server accounts)" \
  "SELECT COUNT(*) FROM mysql.user"

if [ "$status" -eq 0 ]; then
  log "RESULT: PASS - '${APP_USER}' is read-only on '${EMPLOYEES_DB}' and owns '${APP_DB}'."
else
  log "RESULT: FAIL - see the lines marked FAIL above."
fi
exit "$status"
