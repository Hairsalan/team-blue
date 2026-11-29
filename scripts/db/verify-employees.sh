#!/usr/bin/env bash
# =============================================================
# Validates the original "employees" database:
#   1. Row counts of all six tables match the published data set.
#   2. test_db's own SHA-2 checksum test (test_employees_sha2.sql) passes.
#   3. The schema contains exactly the original 6 tables + 2 views
#      (the SHA-2 test creates temporary helper tables; this confirms
#      they were cleaned up and nothing else was added).
#
#   docker compose exec mysql bash /opt/blueportal/db/verify-employees.sh
#
# Exit code 0 = all checks passed, 1 = at least one check failed.
# =============================================================
. /opt/blueportal/db/lib.sh

status=0

# ---- 1. Row counts -------------------------------------------------
log "Check 1/3: row counts"
tables=(employees departments dept_manager dept_emp titles salaries)
declare -A expected=(
  [employees]=300024 [departments]=9 [dept_manager]=24
  [dept_emp]=331603 [titles]=443308 [salaries]=2844047
)
printf '    %-14s %12s %12s  %s\n' "TABLE" "EXPECTED" "FOUND" "RESULT"
for t in "${tables[@]}"; do
  found=$(mysql_root -N -B -e "SELECT COUNT(*) FROM \`${EMPLOYEES_DB}\`.\`${t}\`" 2>/dev/null || echo "missing")
  if [ "$found" = "${expected[$t]}" ]; then result="OK"; else result="FAIL"; status=1; fi
  printf '    %-14s %12s %12s  %s\n' "$t" "${expected[$t]}" "$found" "$result"
done

# ---- 2. Official SHA-2 checksum test ---------------------------------
log "Check 2/3: official test_db SHA-2 validation (test_employees_sha2.sql, ~1 minute)"
if sha_out=$(cd "$TEST_DB_DIR" && mysql_root -t < test_employees_sha2.sql 2>&1); then
  printf '%s\n' "$sha_out" | sed 's/^/    /'
  if grep -Eq '^\| CRC +\| OK +\|$' <<<"$sha_out" && grep -Eq '^\| count +\| OK +\|$' <<<"$sha_out"; then
    log "SHA-2 validation: CRC OK, count OK"
  else
    log "SHA-2 validation: FAILED (see output above)"
    status=1
  fi
else
  printf '%s\n' "$sha_out" | sed 's/^/    /'
  log "SHA-2 validation script returned an error."
  status=1
fi

# ---- 3. Schema objects ---------------------------------------------------
log "Check 3/3: schema contains exactly the original tables and views"
expected_objects="current_dept_emp:VIEW
departments:BASE TABLE
dept_emp:BASE TABLE
dept_emp_latest_date:VIEW
dept_manager:BASE TABLE
employees:BASE TABLE
salaries:BASE TABLE
titles:BASE TABLE"
found_objects=$(mysql_root -N -B -e \
  "SELECT CONCAT(table_name, ':', table_type) FROM information_schema.tables
   WHERE table_schema='${EMPLOYEES_DB}'" | LC_ALL=C sort)
if [ "$found_objects" = "$(LC_ALL=C sort <<<"$expected_objects")" ]; then
  log "Schema objects: OK (6 tables, 2 views, nothing extra)"
else
  log "Schema objects: FAIL. Found:"
  printf '%s\n' "$found_objects" | sed 's/^/    /'
  status=1
fi

if [ "$status" -eq 0 ]; then
  log "RESULT: PASS - employees database is complete and matches the published checksums."
else
  log "RESULT: FAIL - do not build on this database until the problem is fixed."
fi
exit "$status"
