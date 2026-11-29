#!/usr/bin/env bash
# =============================================================
# Imports the original datacharmer/test_db "employees" database,
# exactly as published, then runs full validation.
#
#   docker compose exec mysql bash /opt/blueportal/db/import-employees.sh
#
# SAFETY: test_db's employees.sql starts with
#   DROP DATABASE IF EXISTS employees;
# so this script REFUSES to run if an employees database already
# contains anything. Use --force only if you deliberately want to
# delete and re-import it:
#   docker compose exec mysql bash /opt/blueportal/db/import-employees.sh --force
#
# The BluePortal application database is a different schema and is
# not affected either way. The test_db folder is mounted read-only.
# =============================================================
. /opt/blueportal/db/lib.sh

FORCE=0
case "${1:-}" in
  "")      ;;
  --force) FORCE=1 ;;
  *)       fail "Unknown option '$1'. The only option is --force." ;;
esac

# 1) Check that the test_db clone is mounted and complete.
required_files=(
  employees.sql show_elapsed.sql test_employees_sha2.sql
  load_departments.dump load_employees.dump load_dept_emp.dump
  load_dept_manager.dump load_titles.dump
  load_salaries1.dump load_salaries2.dump load_salaries3.dump
)
for f in "${required_files[@]}"; do
  [ -f "$TEST_DB_DIR/$f" ] \
    || fail "Missing $TEST_DB_DIR/$f. Check TEST_DB_PATH in .env points to your test_db clone."
done
log "Found complete test_db clone at $TEST_DB_DIR (read-only)."

# 2) Refuse to overwrite an existing employees database unless forced.
existing=$(mysql_root -N -B -e \
  "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='${EMPLOYEES_DB}'")
if [ "$existing" -gt 0 ]; then
  if [ "$FORCE" -ne 1 ]; then
    fail "Database '${EMPLOYEES_DB}' already exists with ${existing} tables/views. Not re-importing,
       because employees.sql would DROP it. To check it instead, run verify-employees.sh.
       To deliberately delete and re-import it, re-run with --force."
  fi
  log "WARNING: --force given. The existing '${EMPLOYEES_DB}' database will be DROPPED and re-imported."
fi

# 3) Import, using test_db's own loader unchanged. It uses relative
#    "source" paths, so it must run from inside the test_db folder.
log "Importing employees database (typically 1-3 minutes)..."
start=$(date +%s)
( cd "$TEST_DB_DIR" && mysql_root -t < employees.sql )
log "Import finished in $(( $(date +%s) - start )) seconds."

# 4) Validate. A non-zero exit here means the import must not be trusted.
bash /opt/blueportal/db/verify-employees.sh
