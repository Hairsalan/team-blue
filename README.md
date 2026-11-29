# BluePortal

**BluePortal** is a secure enterprise HR management portal, built by Team Blue for a
university enterprise systems project. It is designed as a **modular monolith**:
one Django application made of clearly separated modules, backed by MySQL, secured
with Keycloak single sign-on, served over HTTPS by Caddy, and built and deployed by Jenkins.

> **Current status: Phase 1 complete.** The MySQL 8.4 database is running in Docker with
> the original `employees` sample database imported and validated. The web application
> is built in the next phases (see [Roadmap](#roadmap)).

---

## Table of contents

1. [Features (full scope)](#features-full-scope)
2. [Technology stack](#technology-stack)
3. [Architecture overview](#architecture-overview)
4. [Repository layout](#repository-layout)
5. [Prerequisites](#prerequisites)
6. [First-time setup (Windows / PowerShell)](#first-time-setup-windows--powershell)
7. [Everyday commands](#everyday-commands)
8. [Resetting the database (destructive)](#resetting-the-database-destructive)
9. [Troubleshooting](#troubleshooting)
10. [Security notes](#security-notes)
11. [Roadmap](#roadmap)
12. [Data source and licence](#data-source-and-licence)

---

## Features (full scope)

| # | Feature | Phase | Status |
|---|---|---|---|
| 1 | HR dashboard with employee statistics and department information | 2 | Planned |
| 2 | Employee directory with search, filtering, pagination, and profiles | 2 | Planned |
| 3 | Salary history and sensitive employee information with restricted access | 2–3 | Planned |
| 4 | Keycloak SSO using OpenID Connect | 3 | Planned |
| 5 | Three roles: Employee, HR, Administrator | 3 | Planned |
| 6 | Backend-enforced role-based access control (RBAC) | 3 | Planned |
| 7 | HTTPS/TLS through Caddy | 4 | Planned |
| 8 | HR support ticketing: submission, assignment, status changes, comments, resolution | 5 | Planned |
| 9 | HR document repository with access restrictions | 6 | Planned |
| 10 | Audit logging of important user and administrative actions | 3 onward | Planned |
| 11 | GitHub repository integration | 0 | **In progress** (local repo ready, not yet pushed) |
| 12 | Jenkins CI/CD pipeline: automated testing, building, deployment | 7 | Planned |
| 13 | Jenkins authentication through Keycloak SSO (target, if practical) | 7 | Planned |
| — | MySQL 8.4 with validated `employees` sample database | 1 | **Done** |

## Technology stack

| Layer | Technology |
|---|---|
| Web application | Python 3.12, **Django 5.2 LTS**, server-rendered templates + Bootstrap |
| Database | **MySQL 8.4 LTS** (Docker) |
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
 Browser ──HTTPS──► Caddy ──► Django (BluePortal modular monolith) ──► MySQL 8.4
                     │              │                                  ├─ employees   (original sample data, READ-ONLY to the app)
                     │              │                                  └─ blueportal  (app tables: tickets, documents, audit log, ...)
                     └──────► Keycloak (OIDC login, roles: Employee / HR / Administrator)

 GitHub ──► Jenkins (test → build → deploy with Docker Compose)
```

Two separate MySQL databases are used on purpose:

- **`employees`**: the original [datacharmer/test_db](https://github.com/datacharmer/test_db)
  data, imported unchanged. The application's database user can only **read** it.
- **`blueportal`**: BluePortal's own tables, created by Django migrations.
  The application can never overwrite the original employee data.

Full details: [docs/architecture.md](docs/architecture.md) and [docs/database.md](docs/database.md).

## Repository layout

```
team-blue/
├── README.md                 ← you are here
├── docker-compose.yml        ← all services (Phase 1: MySQL only)
├── .env.example              ← configuration template (copy to .env)
├── .gitignore / .gitattributes
├── docs/
│   ├── architecture.md       ← architecture, modules, security, future extensions
│   └── database.md           ← database design, import, validation, permissions
└── scripts/
    ├── new-env.ps1           ← creates .env with random passwords
    └── db/                   ← database scripts (run inside the MySQL container)
        ├── lib.sh                    shared helpers
        ├── setup-app-database.sh     creates "blueportal" DB + restricted user
        ├── import-employees.sh       imports test_db (refuses to overwrite)
        ├── verify-employees.sh       row counts + SHA-2 test + schema check
        └── verify-app-database.sh    proves the app user's permissions
```

Later phases add `app/` (Django project), `docker/` (Caddy, Keycloak, Jenkins config)
and `Jenkinsfile`. The planned module layout is in [docs/architecture.md](docs/architecture.md#planned-django-applications).

## Prerequisites

| Software | Why | Check with |
|---|---|---|
| Docker Desktop (WSL 2 backend) | Runs MySQL and, later, all other services | `docker --version` and `docker compose version` |
| Git | Source control | `git --version` |
| A clone of `datacharmer/test_db` **next to** this folder | The sample employee data | `Test-Path ..\test_db\employees.sql` |
| Python 3.12 | Django development (Phase 2+) | `python --version` |

You do **not** need to install MySQL on Windows. It runs inside Docker, which also
provides the `mysql` command-line client.

Expected folder arrangement:

```
C:\Users\<you>\Desktop\
├── team-blue\     ← this repository
└── test_db\       ← git clone -c core.autocrlf=false https://github.com/datacharmer/test_db.git
```

(`-c core.autocrlf=false` keeps the data files byte-for-byte identical to the published version.
If your `test_db` is somewhere else, set `TEST_DB_PATH` in `.env`.)

## First-time setup (Windows / PowerShell)

Run these from the `team-blue` folder. Make sure Docker Desktop is running first
(whale icon in the system tray).

**1. Create your private `.env` file** (random passwords; they are never shown or committed):

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\new-env.ps1
```

**2. Start MySQL.** The first start downloads the image and creates the `blueportal`
database and its restricted user automatically:

```powershell
docker compose up -d mysql
docker compose ps
```

Wait until `STATUS` shows **`(healthy)`** (about 30–60 seconds the first time). Run `docker compose ps` again to check.

**3. Import the employees database** (about 3 minutes; validation runs automatically at the end):

```powershell
docker compose exec mysql bash /opt/blueportal/db/import-employees.sh
```

The import must end with:

```
[blueportal-db] RESULT: PASS - employees database is complete and matches the published checksums.
```

**4. Verify the application user's permissions:**

```powershell
docker compose exec mysql bash /opt/blueportal/db/verify-app-database.sh
```

It must end with `RESULT: PASS`.

## Everyday commands

| Task | Command |
|---|---|
| Start the database | `docker compose up -d mysql` |
| Check status / health | `docker compose ps` |
| Full validation of `employees` (counts + SHA-2 + schema) | `docker compose exec mysql bash /opt/blueportal/db/verify-employees.sh` |
| Check app user permissions | `docker compose exec mysql bash /opt/blueportal/db/verify-app-database.sh` |
| Re-apply app database/user setup (idempotent, e.g. after a password change) | `docker compose exec mysql bash /opt/blueportal/db/setup-app-database.sh` |
| Open a MySQL shell as root (asks for the password from `.env`) | `docker compose exec mysql mysql -uroot -p` |
| View MySQL logs | `docker compose logs mysql --tail 50` |
| Stop (keeps all data) | `docker compose stop` |
| Stop and remove container (keeps all data in the volume) | `docker compose down` |

Connecting a GUI tool (DBeaver, MySQL Workbench) from Windows: host `127.0.0.1`,
port `3306` (or your `MYSQL_HOST_PORT`), user `blueportal_app`, password from `.env`.

## Resetting the database (destructive)

> ⚠️ **This permanently deletes ALL database data** (both `employees` and `blueportal`).
> Only do this if you deliberately want to start from scratch.

```powershell
docker compose down -v        # -v deletes the "blueportal_mysql_data" volume
docker compose up -d mysql    # fresh, empty server (re-creates blueportal DB + user)
docker compose exec mysql bash /opt/blueportal/db/import-employees.sh
```

To re-import **only** `employees` (keeps `blueportal`), there is a deliberate `--force` flag.
It drops and re-creates the `employees` database:

```powershell
docker compose exec mysql bash /opt/blueportal/db/import-employees.sh --force
```

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Set MYSQL_ROOT_PASSWORD in .env` | `.env` is missing. Run step 1 of the setup. |
| `port is already allocated` on 3306 | Another MySQL is running. Set `MYSQL_HOST_PORT=3307` in `.env` and run `docker compose up -d mysql` again. |
| `Missing /test_db/employees.sql` | `TEST_DB_PATH` in `.env` does not point at your test_db clone. |
| Import refuses: `already exists ... Not re-importing` | Working as designed: the data is already there. Run `verify-employees.sh` instead. |
| `$'\r': command not found` | A script got Windows line endings. Run `git add --renormalize .` or re-clone (`.gitattributes` forces LF). |
| First start failed (e.g. bad password format), container keeps restarting | Fix `.env`, then run `docker compose down -v` (removes the half-initialised volume) and start again. |
| `blueportal_app` login fails after changing its password in `.env` | Run `docker compose up -d mysql` (recreates the container with the new value), then `setup-app-database.sh`. |

## Security notes

- **Secrets** live only in `.env`, which Git ignores. `.env.example` contains placeholders only.
- **MySQL is bound to `127.0.0.1`**, so it is reachable from this computer only, not from your network.
- **Least privilege:** the application user `blueportal_app` is read-only on `employees`,
  owns only `blueportal` (and Django's `test_blueportal` test database), and has no global privileges.
- **Original data is protected three ways:** the test_db folder is mounted read-only, the import
  script refuses to overwrite existing data, and the app user cannot write to `employees`.
- Database scripts pass credentials through a private temporary file, never on the command line.
- Known limitation (local development): Docker shows container environment variables, including
  passwords, to anyone with Docker access on this machine. Docker secrets are a future hardening step.

## Roadmap

| Phase | Scope | Status |
|---|---|---|
| **0** | Repository structure, README, `.gitignore`, `.env.example`, Docker Compose, first commit | ✅ Done |
| **1** | MySQL 8.4, import + validate `employees`, separate `blueportal` DB, restricted user | ✅ Done |
| 2 | Django 5.2 project skeleton, HR dashboard, employee directory (search/filter/pagination), profiles, departments | Next |
| 3 | Keycloak SSO (OIDC), Employee/HR/Administrator roles, backend RBAC, salary/sensitive-data restrictions, audit-logging foundation | Planned |
| 4 | HTTPS/TLS via Caddy, secure cookies, security headers | Planned |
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
