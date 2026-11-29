# BluePortal: database design and operations

## 1. Overview

BluePortal uses one **MySQL 8.4 LTS** server (Docker service `mysql`) holding two databases:

| Database | Owner / contents | Application access |
|---|---|---|
| `employees` | Original [datacharmer/test_db](https://github.com/datacharmer/test_db) sample data, imported **unchanged** | **Read-only** (`SELECT`, `SHOW VIEW`) |
| `blueportal` | BluePortal's own tables, created by Django migrations (users/roles mapping, tickets, documents, audit log, sessions, ...) | Full schema privileges, no global privileges |
| `test_blueportal` | Temporary database created and dropped by Django's automated test runner (CI) | Same as `blueportal` |

Why two databases?

1. **The original data can never be overwritten by the application.** MySQL itself rejects
   any write to `employees` by the app user (proved by `verify-app-database.sh`).
2. **Re-importing the sample data never destroys application data.** test_db's loader starts
   with `DROP DATABASE IF EXISTS employees`, which only affects `employees`.
3. **Clear ownership.** Django manages only `blueportal`. The `employees` tables are mapped
   as *unmanaged* models, so Django never tries to migrate or alter them.

## 2. The `employees` schema (original, unchanged)

| Table | Rows | Primary key | Columns |
|---|---:|---|---|
| `employees` | 300,024 | `emp_no` | `emp_no`, `birth_date`, `first_name`, `last_name`, `gender` (M/F), `hire_date` |
| `departments` | 9 | `dept_no` | `dept_no`, `dept_name` (unique) |
| `dept_emp` | 331,603 | (`emp_no`, `dept_no`) | `emp_no`, `dept_no`, `from_date`, `to_date` |
| `dept_manager` | 24 | (`emp_no`, `dept_no`) | `emp_no`, `dept_no`, `from_date`, `to_date` |
| `titles` | 443,308 | (`emp_no`, `title`, `from_date`) | `emp_no`, `title`, `from_date`, `to_date` |
| `salaries` | 2,844,047 | (`emp_no`, `from_date`) | `emp_no`, `salary`, `from_date`, `to_date` |

Views: `dept_emp_latest_date` (latest department assignment dates per employee) and
`current_dept_emp` (each employee's current department).

All tables use InnoDB, and every child table has a foreign key to `employees` / `departments`.
Current records use `to_date = '9999-01-01'`.

**Sensitive data** (access will be restricted in Phase 3): `salaries` (entire table),
`employees.birth_date`, and `employees.gender`.

## 3. Database accounts

| Account | Used by | Privileges |
|---|---|---|
| `root` | Setup/import/verify scripts only. Never by the application. | Full |
| `blueportal_app@%` | Django application (Phase 2+) | `blueportal.*` and `test_blueportal.*`: SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES, CREATE TEMPORARY TABLES, LOCK TABLES, CREATE VIEW, SHOW VIEW. `employees.*`: SELECT, SHOW VIEW. **No global privileges.** |

Passwords come from `.env` (`MYSQL_ROOT_PASSWORD`, `BLUEPORTAL_DB_PASSWORD`). They must be
letters and digits only, at least 16 characters. `scripts/new-env.ps1` generates 32-character ones.

## 4. How the scripts work

All scripts live in `scripts/db/`, are mounted **read-only** at `/opt/blueportal/db` inside the
container, and run there with `docker compose exec mysql bash /opt/blueportal/db/<script>`.

| Script | What it does | Safe to re-run? |
|---|---|---|
| `setup-app-database.sh` | Creates `blueportal`, creates/updates `blueportal_app`, applies exact grants. Runs automatically on the first start of an empty volume. | Yes (idempotent) |
| `import-employees.sh` | Checks the test_db clone is complete, **refuses if `employees` already has data**, runs test_db's own `employees.sql` unchanged, then runs `verify-employees.sh`. `--force` deliberately drops and re-imports `employees` only. | Refuses by default |
| `verify-employees.sh` | (1) exact row counts of the six tables, (2) the official `test_employees_sha2.sql` checksum test, (3) confirms exactly 6 tables + 2 views exist. Exit code 1 on any failure. | Yes (read-only, apart from the official test's temporary helper tables, which it removes itself) |
| `verify-app-database.sh` | Logs in as `blueportal_app` and *tries* reads and writes: reads of `employees` must succeed; INSERT/UPDATE/DELETE/CREATE/DROP on `employees` must be denied (all probes are no-ops); full table lifecycle in `blueportal` must succeed; `mysql.user` must be denied. | Yes |

Safety measures:

- `/test_db` (the clone at `TEST_DB_PATH`) is mounted read-only, so the original repository cannot be modified.
- Credentials are passed through a temporary `chmod 600` option file that is deleted on exit, never on a command line.
- `BLUEPORTAL_DB_NAME` is rejected if it is `employees` or a MySQL system schema.
- `_` in database names is escaped in GRANTs so that wildcard grants cannot happen by accident.

## 5. Validation results (Phase 1, MySQL 8.4.13)

| Table | Expected rows | Found | SHA-2 checksum |
|---|---:|---:|---|
| employees | 300,024 | 300,024 | ok |
| departments | 9 | 9 | ok |
| dept_manager | 24 | 24 | ok |
| dept_emp | 331,603 | 331,603 | ok |
| titles | 443,308 | 443,308 | ok |
| salaries | 2,844,047 | 2,844,047 | ok |

Official summary: `CRC OK`, `count OK`. Schema: 6 tables + 2 views, nothing extra.
Import time on the development laptop: about 2 min 48 s.

## 6. Connecting from Django (Phase 2 preview, not yet implemented)

Django will use two database aliases:

- `default` → `blueportal` (all migrations, app tables)
- `employees` → `employees` (unmanaged, read-only models), selected by a database router
  that sends all reads of HR models there and blocks migrations on it

Both connect as `blueportal_app` to host `mysql` (the Compose service name) on port 3306.

## 7. Backups (later phase)

`docker compose exec mysql mysqldump ...` can export `blueportal`. Backups must be written outside the
repository; `*.dump`, `*.sql.gz`, `dumps/`, and `backups/` are git-ignored. The `employees` database
does not need backing up because it can always be re-imported and re-validated from test_db.
