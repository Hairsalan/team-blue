#!/usr/bin/env bash
# =============================================================
# Shared helpers for BluePortal database scripts.
# These scripts run INSIDE the mysql container, e.g.:
#   docker compose exec mysql bash /opt/blueportal/db/verify-employees.sh
# =============================================================
set -euo pipefail

EMPLOYEES_DB="employees"                       # original datacharmer/test_db schema
APP_DB="${BLUEPORTAL_DB_NAME:-blueportal}"     # BluePortal's own schema
APP_USER="${BLUEPORTAL_DB_USER:-blueportal_app}"
TEST_DB_DIR="/test_db"                         # read-only mount of the test_db clone

log()  { printf '[blueportal-db] %s\n' "$*"; }
fail() { printf '[blueportal-db] ERROR: %s\n' "$*" >&2; exit 1; }

# Passwords are restricted to letters/digits so they can be embedded safely
# in SQL statements and option files without escaping problems.
require_safe_password() {
  local name="$1" value="$2"
  [[ "$value" =~ ^[A-Za-z0-9]{16,}$ ]] \
    || fail "$name must be at least 16 characters, letters and digits only (check .env)."
}

require_safe_identifier() {
  local name="$1" value="$2"
  [[ "$value" =~ ^[a-z][a-z0-9_]{0,31}$ ]] \
    || fail "$name must be lowercase letters, digits or underscores (max 32 chars)."
}

# Credentials are written to a private temporary option file instead of being
# passed on the command line (where they would be visible in process lists).
BP_TMP="$(mktemp -d)"
chmod 700 "$BP_TMP"
trap 'rm -rf "$BP_TMP"' EXIT

write_cnf() {   # write_cnf <name> <user> <password>
  local f="$BP_TMP/$1.cnf"
  printf '[client]\nuser=%s\npassword=%s\n' "$2" "$3" > "$f"
  chmod 600 "$f"
}

: "${MYSQL_ROOT_PASSWORD:?MYSQL_ROOT_PASSWORD is not set in the container environment}"
require_safe_password MYSQL_ROOT_PASSWORD "$MYSQL_ROOT_PASSWORD"
write_cnf root root "$MYSQL_ROOT_PASSWORD"

mysql_root() { mysql --defaults-extra-file="$BP_TMP/root.cnf" "$@"; }
