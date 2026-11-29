# BluePortal: database design and operations

## 1. Overview

BluePortal uses one **MySQL 8.4 LTS** server (Docker service `mysql`) holding these databases:

| Database | Owner / contents | Access |
|---|---|---|
| `employees` | Original [datacharmer/test_db](https://github.com/datacharmer/test_db) sample data, imported **unchanged** | Application: **read-only** (`SELECT`, `SHOW VIEW`). Tests: **none** |
| `blueportal` | BluePortal's own tables, created by Django migrations (auth, sessions, cache table `bp_cache`; later tickets, documents, audit log) | Application: full schema privileges, no global privileges. Tests: **none** |
| `test_blueportal` | Throw-away copy of `blueportal`, created and dropped by the test runner | Test user only |
| `test_blueportal_employees` | Throw-away database holding a 10-employee fixture in the `employees` schema, created and dropped by the test runner | Test user only |
| `keycloak` | Keycloak's own tables (realm, users, credentials, sessions), created by Keycloak itself (Phase 3) | Keycloak user only. Application and tests: **none** |

Why separate databases?

1. **The original data can never be overwritten by the application.** MySQL itself rejects
   any write to `employees` by the app user (proved by `verify-app-database.sh`).
2. **Re-importing the sample data never destroys application data.** test_db's loader starts
   with `DROP DATABASE IF EXISTS employees`, which only affects `employees`.
3. **Clear ownership.** Django migrates only `blueportal`. The `employees` tables are mapped
   as *unmanaged* models, so Django never creates, alters or drops them.
4. **Tests are physically isolated.** The test user cannot even read the real databases.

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
Current records use `to_date = '9999-01-01'`. The latest date in the data set is **1 August 2002**
(used as "today" for tenure). Indexes: primary keys plus `dept_no` on `dept_emp`/`dept_manager`.
There is no index on names, titles or dates, and none is added, because the schema must stay original.

**Sensitive data** (restricted to HR from Phase 3): `salaries` (entire table),
`employees.birth_date`, and `employees.gender`. In Phase 2 none of these is displayed for
individuals; the dashboard shows only an aggregate gender split.

## 3. Database accounts

| Account | Used by | Privileges |
|---|---|---|
| `root` | Setup/import/verify scripts only. Never given to the app or test containers. | Full |
| `blueportal_app@%` | Django application (`app` service) | `blueportal.*`: SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES, CREATE TEMPORARY TABLES, LOCK TABLES, CREATE VIEW, SHOW VIEW. `employees.*`: **SELECT, SHOW VIEW only**. No global privileges. |
| `blueportal_test@%` | Automated tests (`tests` service) | Same table-level privileges, but **only** on `test_blueportal.*` and `test_blueportal_employees.*`. **No access to `employees` or `blueportal`.** |
| `keycloak@%` | Keycloak (`keycloak` service), over TLS | All privileges on `keycloak.*` only (it manages its own schema). **No access to `employees` or `blueportal`.** |

Passwords come from `.env` (`MYSQL_ROOT_PASSWORD`, `BLUEPORTAL_DB_PASSWORD`,
`BLUEPORTAL_TEST_DB_PASSWORD`, `KEYCLOAK_DB_PASSWORD`). They must be letters and digits only, at least 16 characters.

Phase 3 adds tables to `blueportal` only: `accounts_userprofile` (Keycloak subject, employee number,
roles at last sign-in) and `audit_auditevent` (append-only audit log), plus Django's auth/session
tables now in active use. The `employees` database is unchanged.

Phase 5 adds, again only to `blueportal` (Django migrations `tickets.0001`, `documents.0001`,
`audit.0002`):

| Table | Contents |
|---|---|
| `tickets_ticket` | HR request: requester (user), `requester_emp_no` snapshot, category, subject, description, status, priority, assignee, created/updated/resolved timestamps |
| `tickets_ticketcomment` | Messages on a request; `is_internal` marks HR-only notes |
| `tickets_ticketevent` | Request history (append-only): kind, actor, from → to, timestamp |
| `documents_document` | Document metadata: title, description, category, visibility (`all` / `hr`), original and stored file name, type, size, SHA-256, uploader, timestamps, soft-delete fields |

`audit.0002` only adds the `ticket` and `document` categories to the audit log's choices.

**Jenkins (Phase 6) and the databases.** Jenkins has no database account of its own and no new
tables were added:
- the pipeline's automated tests run as `blueportal_test` on the throw-away `test_blueportal` /
  `test_blueportal_employees` databases (MySQL itself refuses that user anything else)
- a deployment only restarts the `app` container, whose start-up migrates `blueportal` alone with
  the restricted `blueportal_app` user (read-only on `employees`)

The pipeline never imports, migrates or writes `employees`, and never removes a volume.
No foreign key points into `employees`; requests store the employee number as a plain integer.

**Document files** are not in MySQL. They live in the Docker volume `blueportal_document_data`
(mounted at `/var/lib/blueportal/documents` in the app container only) under random names. Back up
the volume together with the `blueportal` database, because each needs the other:

```powershell
docker run --rm -v blueportal_document_data:/d -v ${PWD}:/b alpine tar czf /b/documents-backup.tgz -C /d .
```
`scripts/new-env.ps1` generates 32-character ones.

> Phase 2 change: in Phase 1 the application user also had a grant on `test_blueportal`. Tests now
> run as the dedicated test user, so `setup-app-database.sh` **revokes** that grant (less privilege).

## 4. How the scripts work

All scripts live in `scripts/db/`, are mounted **read-only** at `/opt/blueportal/db` inside the
container, and run there with `docker compose exec mysql bash /opt/blueportal/db/<script>`.

| Script | What it does | Safe to re-run? |
|---|---|---|
| `setup-app-database.sh` | Creates `blueportal`, creates/updates `blueportal_app` and (if its password is set) `blueportal_test`, applies exact grants. Runs automatically on the first start of an empty volume. | Yes (idempotent) |
| `import-employees.sh` | Checks the test_db clone is complete, **refuses if `employees` already has data**, runs test_db's own `employees.sql` unchanged, then runs `verify-employees.sh`. `--force` deliberately drops and re-imports `employees` only. | Refuses by default |
| `verify-employees.sh` | (1) exact row counts of the six tables, (2) the official `test_employees_sha2.sql` checksum test, (3) confirms exactly 6 tables + 2 views exist. Exit code 1 on any failure. | Yes (read-only, apart from the official test's temporary helper tables, which it removes itself) |
| `verify-app-database.sh` | Logs in as `blueportal_app` and *tries* reads and writes: reads of `employees` must succeed; INSERT/UPDATE/DELETE/CREATE/DROP on `employees` must be denied (all probes are no-ops); full table lifecycle in `blueportal` must succeed; `mysql.user` must be denied. | Yes |
| `verify-test-database-user.sh` | Logs in as `blueportal_test`: reading/deleting in `employees`, listing `blueportal` and reading `mysql.user` must all be denied; creating and dropping a table in `test_blueportal` must succeed. | Yes |
| `verify-keycloak-database-user.sh` | Logs in as `keycloak`: reading `employees.salaries`, deleting in `employees`, listing `blueportal` and reading `mysql.user` must be denied; reading its own schema must succeed. | Yes |
| `fast-ddl.sh on\|off\|status` | Temporarily relaxes two runtime flush settings so Keycloak's first start (hundreds of `ALTER TABLE`s) takes minutes instead of 20+ minutes on Docker Desktop for Windows; `off` (or any MySQL restart) restores the safe defaults. Nothing is written to configuration. | Yes |

Safety measures:

- `/test_db` (the clone at `TEST_DB_PATH`) is mounted read-only, so the original repository cannot be modified.
- Credentials are passed through a temporary `chmod 600` option file that is deleted on exit, never on a command line.
- `BLUEPORTAL_DB_NAME` is rejected if it is `employees` or a MySQL system schema.
- `_` in database names is escaped in GRANTs so that wildcard grants cannot happen by accident.

## 5. Validation results (MySQL 8.4.13)

| Table | Expected rows | Found | SHA-2 checksum |
|---|---:|---:|---|
| employees | 300,024 | 300,024 | ok |
| departments | 9 | 9 | ok |
| dept_manager | 24 | 24 | ok |
| dept_emp | 331,603 | 331,603 | ok |
| titles | 443,308 | 443,308 | ok |
| salaries | 2,844,047 | 2,844,047 | ok |

Official summary: `CRC OK`, `count OK`. Schema: 6 tables + 2 views, nothing extra.
Import time on the development laptop: about 2 min 48 s. Re-validated after the Phase 2
changes with the same result.

## 6. Network access (Phase 4)

MySQL is **not published on the host** any more. Only containers on the private Docker network
(the app, Keycloak, the tests, and the database scripts via `docker compose exec`) can reach
`mysql:3306`. For a local database GUI (DBeaver, MySQL Workbench), start MySQL with the optional
override, which publishes it on `127.0.0.1` only:

```powershell
docker compose -f docker-compose.yml -f compose.db-port.yml up -d mysql   # GUI access on
docker compose up -d mysql                                                 # back to no host port
```

## 6a. How Django connects

`app/blueportal/settings.py` defines two database aliases, both using `blueportal_app` on host
`mysql` (the Compose service name), port 3306:

| Alias | Database | Used for | Session options |
|---|---|---|---|
| `default` | `blueportal` | Django's own tables and migrations, cache table | `utf8mb4` |
| `employees` | `employees` | The unmanaged HR models in `apps.hr` | `utf8mb4`; `transaction_read_only = ON`; `optimizer_switch = 'semijoin=off'` (see section 7) |

`blueportal.db_routers.HRDataRouter` sends every `apps.hr` model to `employees` and everything else
to `default`, forbids relations across the two, and **never allows migrations on `employees`**.
`MIGRATION_MODULES = {"hr": None}` guarantees the HR models never get migration files.

### Writes are blocked three times

| Layer | Mechanism | Verified by |
|---|---|---|
| MySQL privileges | `blueportal_app` has only SELECT/SHOW VIEW on `employees` | `verify-app-database.sh` |
| Database session | `SET SESSION transaction_read_only = ON` on every `employees` connection | `check_hr_queries` prints "Read-only session: yes"; settings test |
| Application code | `apps.hr.readonly.ReadOnlyModel` refuses `save()`, `delete()`, `update()`, bulk writes | `ReadOnlyGuardTests` |

### Test database configuration

`app/blueportal/settings_test.py` replaces both aliases with `test_blueportal` and
`test_blueportal_employees`, connecting as `blueportal_test`. The real names `employees` and
`blueportal` do not appear in it. `check_test_databases()` refuses to start if any name lacks the
`test_` prefix, names a real database, or uses the app/root user, and the custom test runner repeats
the check before creating anything. The runner then temporarily marks the HR models as managed, so
Django creates their tables **only in the throw-away test database**, where a 10-employee fixture
(`apps/hr/tests/base.py`) is loaded. A test on every run proves the test user is denied access to the
real `employees` and `blueportal` databases.

## 7. Query performance

The directory must search and paginate 300,024 employees without adding indexes. Measured with
`EXPLAIN ANALYZE` on the real data:

| Query | MySQL default (semi-join) | `semijoin=off` |
|---|---:|---:|
| First page of current employees (25 rows) | 1,114 ms | **0.13 ms** |
| Page sorted by last name | 1,188 ms | 816 ms |
| Page filtered by job title | ~1,200 ms | **53 ms** |
| Count of current employees | 1,037 ms | 743 ms |

With semi-joins enabled, MySQL joins and de-duplicates all 240,000 matching rows before it can
return 25. With them disabled, the `EXISTS` filter is checked per employee in primary-key order
and the page is found after about 25 look-ups. The setting applies only to the read-only
`employees` session.

Further measures:

- **InnoDB buffer pool 512 MB** (`docker-compose.yml`, `MYSQL_BUFFER_POOL_SIZE`). The default
  128 MB is smaller than the 138 MB data set, which caused disk reads.
- **Redundant filters are skipped**: a current row in a department already proves the employee is current.
- **Batch loading**: a result page loads its departments and titles in exactly two queries.
- **Cached counts and statistics**, since Phase 8 in **Redis** first and in Django's database
  cache (`bp_cache` table) as the durable second tier and outage fallback. Shared by all gunicorn
  workers, pre-computed at start-up by `manage.py warm_hr_cache`, valid for 24 hours
  (`HR_STATS_CACHE_SECONDS`). Ordering is excluded from count cache keys, so every sort order
  shares a count. Only aggregates, reference data and counts are cached, never salaries or
  personal data (architecture.md §3.4).

Measure it yourself (read-only; bypasses the cache without clearing it):

```powershell
docker compose exec app python manage.py check_hr_queries
```

Uncached timings on the development laptop (all 20 checks pass the 1.5 s limit; most are far below it):
dashboard statistics 90–1,150 ms each, default directory page 573 ms, name search 85–101 ms,
employee number 5 ms, profile 88 ms, last page of all 300,024 employees 94 ms.
With the cache warm, HTTP response times are: dashboard ~16 ms, directory ~20–30 ms, profile ~16 ms,
departments ~10 ms. A new filter combination costs 0.2–1.4 s once, then ~20 ms. Sorting by last
name always needs a full sort (~0.75 s) because the original schema has no name index.

## 8. Backups (later phase)

`docker compose exec mysql mysqldump ...` can export `blueportal`. Backups must be written outside the
repository; `*.dump`, `*.sql.gz`, `dumps/`, and `backups/` are git-ignored. The `employees` database
does not need backing up because it can always be re-imported and re-validated from test_db.
