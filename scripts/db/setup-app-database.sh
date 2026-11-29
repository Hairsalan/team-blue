#!/usr/bin/env bash
# =============================================================
# Creates the BluePortal application database and its restricted user.
#
# - Runs automatically on the FIRST start of an empty MySQL volume
#   (mounted into /docker-entrypoint-initdb.d).
# - Safe to re-run at any time (idempotent), e.g. after changing
#   BLUEPORTAL_DB_PASSWORD in .env and recreating the container:
#     docker compose exec mysql bash /opt/blueportal/db/setup-app-database.sh
#
# It NEVER touches the data in the original "employees" database.
# =============================================================

# The MySQL entrypoint "sources" init scripts that are not executable.
# Re-run in a separate bash process so our settings cannot affect it.
if [ "${BASH_SOURCE[0]}" != "$0" ]; then
  bash "${BASH_SOURCE[0]}"
  return $?
fi

. /opt/blueportal/db/lib.sh

: "${BLUEPORTAL_DB_PASSWORD:?BLUEPORTAL_DB_PASSWORD is not set in the container environment}"
require_safe_password   BLUEPORTAL_DB_PASSWORD "$BLUEPORTAL_DB_PASSWORD"
require_safe_identifier BLUEPORTAL_DB_NAME     "$APP_DB"
require_safe_identifier BLUEPORTAL_DB_USER     "$APP_USER"

# Guard rails: the application must never own the original sample data.
[ "$APP_DB" != "$EMPLOYEES_DB" ] || fail "BLUEPORTAL_DB_NAME must not be '$EMPLOYEES_DB'."
case "$APP_DB" in mysql|sys|information_schema|performance_schema)
  fail "BLUEPORTAL_DB_NAME must not be a MySQL system schema." ;;
esac
[ "$APP_USER" != "root" ] || fail "BLUEPORTAL_DB_USER must not be 'root'."

# In GRANT statements "_" is a wildcard; escape it so grants are exact.
APP_DB_GRANT="${APP_DB//_/\\_}"
TEST_DB_GRANT="test\\_${APP_DB_GRANT}"

log "Configuring application database '${APP_DB}' and user '${APP_USER}'..."

mysql_root <<SQL
CREATE DATABASE IF NOT EXISTS \`${APP_DB}\`
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE USER IF NOT EXISTS '${APP_USER}'@'%' IDENTIFIED BY '${BLUEPORTAL_DB_PASSWORD}';
-- Keep the password in sync with .env on every run.
ALTER USER '${APP_USER}'@'%' IDENTIFIED BY '${BLUEPORTAL_DB_PASSWORD}';

-- 1) BluePortal's own schema: everything Django migrations need. No global privileges.
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES,
      CREATE TEMPORARY TABLES, LOCK TABLES, CREATE VIEW, SHOW VIEW
  ON \`${APP_DB_GRANT}\`.* TO '${APP_USER}'@'%';

-- 2) Automated tests run as the separate test user (below), never as the
--    application user. Remove the Phase 1 test-database grant if present.
REVOKE IF EXISTS ALL PRIVILEGES ON \`${TEST_DB_GRANT}\`.* FROM '${APP_USER}'@'%';

-- 3) Original employees sample database: READ-ONLY.
GRANT SELECT, SHOW VIEW ON \`${EMPLOYEES_DB}\`.* TO '${APP_USER}'@'%';
SQL

log "Grants now in effect for '${APP_USER}'@'%':"
mysql_root -N -B -e "SHOW GRANTS FOR '${APP_USER}'@'%'" | sed 's/^/    /'

# -------------------------------------------------------------------------
# Dedicated automated-test user (Phase 2+). It can only use two throw-away
# databases and has NO access to "employees" or "blueportal", so the test
# suite physically cannot read or modify real data.
# -------------------------------------------------------------------------
TEST_USER="${BLUEPORTAL_TEST_DB_USER:-blueportal_test}"
if [ -n "${BLUEPORTAL_TEST_DB_PASSWORD:-}" ]; then
  require_safe_password   BLUEPORTAL_TEST_DB_PASSWORD "$BLUEPORTAL_TEST_DB_PASSWORD"
  require_safe_identifier BLUEPORTAL_TEST_DB_USER     "$TEST_USER"
  [ "$TEST_USER" != "$APP_USER" ] && [ "$TEST_USER" != "root" ] \
    || fail "BLUEPORTAL_TEST_DB_USER must differ from the application and root users."

  log "Configuring automated-test user '${TEST_USER}'..."
  mysql_root <<SQL
CREATE USER IF NOT EXISTS '${TEST_USER}'@'%' IDENTIFIED BY '${BLUEPORTAL_TEST_DB_PASSWORD}';
ALTER USER '${TEST_USER}'@'%' IDENTIFIED BY '${BLUEPORTAL_TEST_DB_PASSWORD}';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES,
      CREATE TEMPORARY TABLES, LOCK TABLES, CREATE VIEW, SHOW VIEW
  ON \`test\\_blueportal\`.* TO '${TEST_USER}'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES,
      CREATE TEMPORARY TABLES, LOCK TABLES, CREATE VIEW, SHOW VIEW
  ON \`test\\_blueportal\\_employees\`.* TO '${TEST_USER}'@'%';
SQL
  log "Grants now in effect for '${TEST_USER}'@'%':"
  mysql_root -N -B -e "SHOW GRANTS FOR '${TEST_USER}'@'%'" | sed 's/^/    /'
else
  log "BLUEPORTAL_TEST_DB_PASSWORD not set: skipping the automated-test user."
fi

# -------------------------------------------------------------------------
# Keycloak identity provider database (Phase 3+). Keycloak gets its own
# schema and user, with NO access to "employees" or "blueportal".
# -------------------------------------------------------------------------
KC_DB="keycloak"
KC_USER="${KEYCLOAK_DB_USER:-keycloak}"
if [ -n "${KEYCLOAK_DB_PASSWORD:-}" ]; then
  require_safe_password   KEYCLOAK_DB_PASSWORD "$KEYCLOAK_DB_PASSWORD"
  require_safe_identifier KEYCLOAK_DB_USER     "$KC_USER"
  for other in "$APP_USER" "$TEST_USER" root; do
    [ "$KC_USER" != "$other" ] || fail "KEYCLOAK_DB_USER must differ from the application, test and root users."
  done

  log "Configuring Keycloak database '${KC_DB}' and user '${KC_USER}'..."
  mysql_root <<SQL
CREATE DATABASE IF NOT EXISTS \`${KC_DB}\` CHARACTER SET utf8mb4 COLLATE utf8mb4_bin;
CREATE USER IF NOT EXISTS '${KC_USER}'@'%' IDENTIFIED BY '${KEYCLOAK_DB_PASSWORD}';
ALTER USER '${KC_USER}'@'%' IDENTIFIED BY '${KEYCLOAK_DB_PASSWORD}';
GRANT ALL PRIVILEGES ON \`${KC_DB}\`.* TO '${KC_USER}'@'%';
SQL
  log "Grants now in effect for '${KC_USER}'@'%':"
  mysql_root -N -B -e "SHOW GRANTS FOR '${KC_USER}'@'%'" | sed 's/^/    /'
else
  log "KEYCLOAK_DB_PASSWORD not set: skipping the Keycloak database."
fi

log "Application database setup complete."
