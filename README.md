# BluePortal

**BluePortal** is a secure enterprise HR management portal, built by Team Blue for a
university enterprise systems project. It is designed as a **modular monolith**:
one Django application made of clearly separated modules, backed by MySQL, secured
with Keycloak single sign-on, served over HTTPS by Caddy, and built and deployed by Jenkins.

> **Current status: Phase 2 complete.** The HR web application is running: dashboard,
> employee directory, employee profiles and department pages over the original 300,024-employee
> sample database, with 104 automated tests. Sign-in and role-based access arrive in Phase 3
> (see [Roadmap](#roadmap)).

---

## Table of contents

1. [Features (full scope)](#features-full-scope)
2. [Technology stack](#technology-stack)
3. [Architecture overview](#architecture-overview)
4. [Repository layout](#repository-layout)
5. [Prerequisites](#prerequisites)
6. [First-time setup (Windows / PowerShell)](#first-time-setup-windows--powershell)
7. [Using the application](#using-the-application)
8. [Everyday commands](#everyday-commands)
9. [Automated tests](#automated-tests)
10. [Resetting the database (destructive)](#resetting-the-database-destructive)
11. [Troubleshooting](#troubleshooting)
12. [Security notes](#security-notes)
13. [Roadmap](#roadmap)
14. [Data source and licence](#data-source-and-licence)

---

## Features (full scope)

| # | Feature | Phase | Status |
|---|---|---|---|
| 1 | HR dashboard with employee statistics and department information | 2 | **Done** |
| 2 | Employee directory with search, filtering, pagination, and profiles | 2 | **Done** |
| 3 | Salary history and sensitive employee information with restricted access | 2–3 | **Prepared** (data layer and permissions defined, hidden until RBAC) |
| 4 | Keycloak SSO using OpenID Connect | 3 | Planned |
| 5 | Three roles: Employee, HR, Administrator | 3 | Planned |
| 6 | Backend-enforced role-based access control (RBAC) | 3 | Planned |
| 7 | HTTPS/TLS through Caddy | 4 | Planned |
| 8 | HR support ticketing: submission, assignment, status changes, comments, resolution | 5 | Planned |
| 9 | HR document repository with access restrictions | 6 | Planned |
| 10 | Audit logging of important user and administrative actions | 3 onward | Planned |
| 11 | GitHub repository integration | 0 | **Done** (`Hairsalan/team-blue`) |
| 12 | Jenkins CI/CD pipeline: automated testing, building, deployment | 7 | Planned (test suite and Docker build ready) |
| 13 | Jenkins authentication through Keycloak SSO (target, if practical) | 7 | Planned |
| — | MySQL 8.4 with validated `employees` sample database | 1 | **Done** |

## Technology stack

| Layer | Technology |
|---|---|
| Web application | Python 3.12, **Django 5.2 LTS**, server-rendered templates, own CSS design system (no CSS/JS framework) |
| Application server | gunicorn 23, static files via WhiteNoise |
| Database | **MySQL 8.4 LTS** (Docker) |
| Caching | Django's built-in database cache (a table in `blueportal`), no Redis |
| Identity / SSO | **Keycloak** (OpenID Connect), local demo accounts (no Active Directory required) |
| HTTPS / reverse proxy | **Caddy** (automatic local TLS certificates) |
| Containers | **Docker Compose** |
| CI/CD | **Jenkins LTS** (Docker) with a `Jenkinsfile` in this repository |
| Source control | Git + GitHub (`Hairsalan/team-blue`) |

Deliberately **not** used in the initial implementation: Kafka, Redis, Camunda,
microservices, Kubernetes. They are documented as future extensions in
[docs/architecture.md](docs/architecture.md#future-extensions).

## Architecture overview

```
 Browser ──HTTP(S)──► [Caddy, Phase 4] ──► Django "BluePortal" (gunicorn) ──► MySQL 8.4
                                              │  core · hr · dashboard          ├─ employees  (original data, READ-ONLY)
                                              │  directory · departments        └─ blueportal (Django tables, cache)
                                              └──► [Keycloak, Phase 3]

 GitHub ──► [Jenkins, Phase 7] (test → build → deploy with Docker Compose)
```

- **`employees`**: the original [datacharmer/test_db](https://github.com/datacharmer/test_db) data,
  imported unchanged. Django maps it with **unmanaged, read-only models**; MySQL only lets the
  application **read** it.
- **`blueportal`**: Django's own tables (sessions, auth, cache; later tickets, documents, audit log).

Full details: [docs/architecture.md](docs/architecture.md) and [docs/database.md](docs/database.md).

## Repository layout

```
team-blue/
├── README.md                    ← you are here
├── docker-compose.yml           ← mysql, app, tests (later: keycloak, caddy, jenkins)
├── .env.example                 ← configuration template (copy to .env)
├── docs/
│   ├── architecture.md          ← architecture, modules, security, future extensions
│   └── database.md              ← databases, accounts, import, validation, performance
├── scripts/
│   ├── new-env.ps1              ← creates/updates .env with random secrets
│   └── db/                      ← database scripts (run inside the MySQL container)
└── app/                         ← the Django application
    ├── Dockerfile, requirements.txt, manage.py
    ├── docker/entrypoint.sh     ← migrate, cache table, warm cache, start gunicorn
    ├── blueportal/              ← settings, test settings, DB router, test safety, URLs
    ├── templates/               ← 404 / 500 pages
    └── apps/
        ├── core/                ← layout, design system, charts, pagination, health check
        ├── hr/                  ← read-only data layer over the employees database
        ├── dashboard/           ← HR dashboard
        ├── directory/           ← employee directory and employee profiles
        └── departments/         ← department list and department details
```

Module responsibilities are described in [docs/architecture.md](docs/architecture.md#3-django-applications-modules).

## Prerequisites

| Software | Why | Check with |
|---|---|---|
| Docker Desktop (WSL 2 backend) | Runs MySQL, the Django app and the tests | `docker --version` and `docker compose version` |
| Git | Source control | `git --version` |
| A clone of `datacharmer/test_db` **next to** this folder | The sample employee data | `Test-Path ..\test_db\employees.sql` |

You do **not** need to install MySQL or Python packages on Windows. Everything runs inside Docker.

Expected folder arrangement:

```
C:\Users\<you>\Desktop\
├── team-blue\     ← this repository
└── test_db\       ← git clone -c core.autocrlf=false https://github.com/datacharmer/test_db.git
```

## First-time setup (Windows / PowerShell)

Run these from the `team-blue` folder, with Docker Desktop running (whale icon in the system tray).

**1. Create (or update) your private `.env` file.** It gets random secrets, which are never shown or committed:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\new-env.ps1
```

If you already have a `.env` from Phase 1, the same command **adds only the new Phase 2 settings**
and leaves your existing values untouched.

**2. Start MySQL** (creates the `blueportal` database, the application user and the test user on first start):

```powershell
docker compose up -d mysql
docker compose ps          # wait until mysql shows "(healthy)"
```

> **Upgrading from Phase 1?** Your database volume already exists, so also run the (safe, repeatable)
> setup script once to create the automated-test user:
> `docker compose exec mysql bash /opt/blueportal/db/setup-app-database.sh`

**3. Import the employees database** (first time only; about 3 minutes, validated automatically):

```powershell
docker compose exec mysql bash /opt/blueportal/db/import-employees.sh
```

It must end with `RESULT: PASS`.

**4. Build and start the web application:**

```powershell
docker compose up -d --build app
docker compose ps          # wait until app shows "(healthy)"
```

**5. Open BluePortal:** <http://localhost:8000>

## Using the application

| Page | URL | What it shows |
|---|---|---|
| HR dashboard | <http://localhost:8000/> | Current workforce, departments, average tenure, former employees; headcount by department and job title; hires per year; gender split (aggregate only); latest hires; departments table |
| Employee directory | <http://localhost:8000/employees/> | Search by name (`geo fac` finds Georgi Facello) or employee number; filter by department, job title, status (current / former / all); sort; 25/50/100 rows per page |
| Employee profile | e.g. <http://localhost:8000/employees/10001/> | Employment details, department manager, job title history, department history, management roles, timeline |
| Departments | <http://localhost:8000/departments/> | All departments with manager, headcount and share |
| Department details | e.g. <http://localhost:8000/departments/d005/> | Headcount, manager history, job titles, searchable/paginated staff list |
| Health check | <http://localhost:8000/healthz/> | `{"status": "ok"}` when both databases are reachable |

**Not shown yet, by design:** salary history, date of birth and gender of individuals. They are
restricted until sign-in and role-based access control exist (Phase 3). Every profile shows a
"Restricted information" panel explaining this.

There is **no sign-in yet** (Phase 3). The app is only reachable from this computer (`127.0.0.1`).
Light and dark themes follow your Windows setting; use the moon button to switch.

## Everyday commands

| Task | Command |
|---|---|
| Start everything | `docker compose up -d` |
| Rebuild and restart the app after code changes | `docker compose up -d --build app` |
| Status / health | `docker compose ps` |
| Application logs | `docker compose logs app --tail 50` |
| Run the automated tests | `docker compose run --rm tests` |
| Time the main queries against the real data (read-only) | `docker compose exec app python manage.py check_hr_queries` |
| Recompute cached statistics | `docker compose exec app python manage.py warm_hr_cache --refresh` |
| Full validation of `employees` (counts + SHA-2 + schema) | `docker compose exec mysql bash /opt/blueportal/db/verify-employees.sh` |
| Check the app user's permissions | `docker compose exec mysql bash /opt/blueportal/db/verify-app-database.sh` |
| Check the test user's isolation | `docker compose exec mysql bash /opt/blueportal/db/verify-test-database-user.sh` |
| Re-apply DB users/grants (idempotent) | `docker compose exec mysql bash /opt/blueportal/db/setup-app-database.sh` |
| Open a MySQL shell as root (asks for the password in `.env`) | `docker compose exec mysql mysql -uroot -p` |
| Stop (keeps all data) | `docker compose stop` |
| Stop and remove containers (keeps all data) | `docker compose down` |

## Automated tests

```powershell
docker compose run --rm tests
```

The suite (104 tests) covers the dashboard, directory (search, filters, pagination, escaping),
profiles (history, 404s, **no salary or sensitive data rendered**), departments, chart helpers,
security headers, the database router, the read-only guard, and the test-isolation safeguards.
It also checks query counts so pages cannot develop "one query per row" problems.

**The tests can never touch the real data.** They:

- run as a separate MySQL user, `blueportal_test`, that has **no access at all** to `employees`
  or `blueportal` (MySQL itself refuses it; one test proves this on every run);
- use two throw-away databases, `test_blueportal` and `test_blueportal_employees`, created and
  dropped by Django, with a small 10-employee fixture;
- refuse to start if any database name or user in the test settings is unsafe;
- never receive the application's password (the `tests` service is only given the test user's).

## Resetting the database (destructive)

> ⚠️ **This permanently deletes ALL database data** (both `employees` and `blueportal`).
> Only do this if you deliberately want to start from scratch.

```powershell
docker compose down -v        # -v deletes the "blueportal_mysql_data" volume
docker compose up -d mysql    # fresh, empty server (re-creates blueportal DB + users)
docker compose exec mysql bash /opt/blueportal/db/import-employees.sh
docker compose up -d app
```

To re-import **only** `employees` (keeps `blueportal`), there is a deliberate `--force` flag.
It drops and re-creates the `employees` database:

```powershell
docker compose exec mysql bash /opt/blueportal/db/import-employees.sh --force
docker compose exec app python manage.py warm_hr_cache --refresh
```

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Set DJANGO_SECRET_KEY in .env` (or another variable) | Run `powershell -ExecutionPolicy Bypass -File .\scripts\new-env.ps1`; it adds missing settings. |
| `docker compose run --rm tests` fails with "Access denied for user 'blueportal_test'" | The test user does not exist yet. Run `docker compose up -d mysql`, then `setup-app-database.sh` (see "Upgrading from Phase 1"). |
| `port is already allocated` (3306 or 8000) | Another program uses the port. Set `MYSQL_HOST_PORT` or `APP_HOST_PORT` in `.env`, then `docker compose up -d`. |
| The app shows "Server error" or `/healthz/` reports `degraded` | Check `docker compose logs app`. Usually MySQL is not running or `employees` was not imported. |
| The first visit to a new filter combination takes about a second | Expected: the count over 300,000 rows is computed once, then cached (see docs/database.md). |
| `Missing /test_db/employees.sql` | `TEST_DB_PATH` in `.env` does not point at your test_db clone. |
| Import refuses: `already exists ... Not re-importing` | Working as designed: the data is already there. Run `verify-employees.sh` instead. |
| `$'\r': command not found` | A script got Windows line endings. Run `git add --renormalize .` or re-clone (`.gitattributes` forces LF). |
| First MySQL start failed, container keeps restarting | Fix `.env`, then `docker compose down -v` (removes the half-initialised volume) and start again. |

## Security notes

- **Secrets** live only in `.env`, which Git ignores. `.env.example` contains placeholders only.
- **Local-only ports:** MySQL (`3306`) and the app (`8000`) are bound to `127.0.0.1`.
- **Three layers protect the original data:** (1) MySQL privileges: the app user is read-only on
  `employees`; (2) the app's `employees` connection is a `READ ONLY` session; (3) the HR models refuse
  `save()` / `update()` / `delete()` in code.
- **Least privilege per service:** the app container receives only the app user's password; the
  test container only the test user's; neither receives the MySQL root password.
- **No sensitive personal data is displayed** until RBAC exists: salary history has no URL at all,
  and date of birth / gender are not rendered (aggregate gender statistics only).
- **Security headers:** `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: same-origin`, `Cross-Origin-Opener-Policy`, HttpOnly cookies. HTTPS-only settings
  are enabled in Phase 4 with Caddy.
- The app container runs as an unprivileged user, not root.
- Known limitation (local development): Docker shows container environment variables, including
  passwords, to anyone with Docker access on this machine. Docker secrets are a future hardening step.

## Roadmap

| Phase | Scope | Status |
|---|---|---|
| **0** | Repository structure, README, `.gitignore`, `.env.example`, Docker Compose, first commit | ✅ Done |
| **1** | MySQL 8.4, import + validate `employees`, separate `blueportal` DB, restricted user | ✅ Done |
| **2** | Django 5.2 app: HR dashboard, employee directory, profiles, departments, design system, tests | ✅ Done |
| 3 | Keycloak SSO (OIDC), Employee/HR/Administrator roles, backend RBAC, salary/sensitive-data access, audit-logging foundation | Next |
| 4 | HTTPS/TLS via Caddy, secure cookies, HSTS | Planned |
| 5 | HR ticketing: submit, assign, status workflow, comments, resolution | Planned |
| 6 | HR document repository with role-based access | Planned |
| 7 | Jenkins CI/CD (test → build → deploy), Jenkins login via Keycloak (if practical) | Planned |
| 8 | Hardening, tests for every RBAC rule, documentation, demo script | Planned |

Each phase is implemented and tested separately before the next one starts.

## Data source and licence

The sample employee data comes from [datacharmer/test_db](https://github.com/datacharmer/test_db)
(about 300,000 fictional employees, 2.8 million salary records), licensed
[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). The data is fabricated and does
not correspond to real people. It is **not** copied into this repository; each developer clones
it separately.
