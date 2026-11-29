# BluePortal

**BluePortal** is a secure enterprise HR management portal, built by Team Blue for a
university enterprise systems project. It is designed as a **modular monolith**:
one Django application made of clearly separated modules, backed by MySQL, secured
with Keycloak single sign-on, served over HTTPS by Caddy, and built and deployed by Jenkins.

> **Current status: Phase 3 complete.** Sign-in is real single sign-on through **Keycloak
> (OpenID Connect)** with three local demonstration accounts. Employee, HR and Administrator
> roles are enforced on the server, salary history is visible according to the permission
> matrix, and sensitive access is audited. 179 automated tests plus a 42-check live
> end-to-end sign-in test pass. (BluePortal does **not** use Active Directory; the demo
> users live in Keycloak.)

---

## Table of contents

1. [Features (full scope)](#features-full-scope)
2. [Technology stack](#technology-stack)
3. [Architecture overview](#architecture-overview)
4. [Repository layout](#repository-layout)
5. [Prerequisites](#prerequisites)
6. [First-time setup (Windows / PowerShell)](#first-time-setup-windows--powershell)
7. [Signing in: demo accounts](#signing-in-demo-accounts)
8. [Roles and permissions](#roles-and-permissions)
9. [Using the application](#using-the-application)
10. [Keycloak administration](#keycloak-administration)
11. [Everyday commands](#everyday-commands)
12. [Automated tests](#automated-tests)
13. [Resetting (destructive)](#resetting-destructive)
14. [Troubleshooting](#troubleshooting)
15. [Security notes](#security-notes)
16. [Roadmap](#roadmap)
17. [Data source and licence](#data-source-and-licence)

---

## Features (full scope)

| # | Feature | Phase | Status |
|---|---|---|---|
| 1 | HR dashboard with employee statistics and department information | 2 | **Done** |
| 2 | Employee directory with search, filtering, pagination, and profiles | 2 | **Done** |
| 3 | Salary history and sensitive employee information with restricted access | 2–3 | **Done** |
| 4 | Keycloak SSO using OpenID Connect | 3 | **Done** |
| 5 | Three roles: Employee, HR, Administrator | 3 | **Done** |
| 6 | Backend-enforced role-based access control (RBAC) | 3 | **Done** |
| 7 | HTTPS/TLS through Caddy | 4 | Planned |
| 8 | HR support ticketing: submission, assignment, status changes, comments, resolution | 5 | Planned |
| 9 | HR document repository with access restrictions | 6 | Planned |
| 10 | Audit logging of important user and administrative actions | 3 onward | **Foundation done** (sign-ins, sensitive-data access, access changes) |
| 11 | GitHub repository integration | 0 | **Done** (`Hairsalan/team-blue`) |
| 12 | Jenkins CI/CD pipeline: automated testing, building, deployment | 7 | Planned (test suite and Docker builds ready) |
| 13 | Jenkins authentication through Keycloak SSO (target, if practical) | 7 | Planned |
| — | MySQL 8.4 with validated `employees` sample database | 1 | **Done** |

## Technology stack

| Layer | Technology |
|---|---|
| Web application | Python 3.12, **Django 5.2 LTS**, server-rendered templates, own CSS design system |
| Sign-in (client) | **mozilla-django-oidc 5.0.2** (officially supports Django 5.2), extended by a BluePortal backend |
| Identity provider | **Keycloak 26.8.2**, realm `blueportal`, OpenID Connect authorization-code flow with PKCE |
| Application server | gunicorn 23, static files via WhiteNoise |
| Database | **MySQL 8.4 LTS** (Docker): `employees` (read-only), `blueportal` (app), `keycloak` (identity) |
| Caching | Django's built-in database cache (no Redis) |
| HTTPS / reverse proxy | **Caddy** (Phase 4) |
| Containers | **Docker Compose** |
| CI/CD | **Jenkins LTS** (Phase 7) |
| Source control | Git + GitHub (`Hairsalan/team-blue`) |

Deliberately **not** used: Kafka, Redis, Camunda, microservices, Kubernetes. They are documented
as future extensions in [docs/architecture.md](docs/architecture.md#future-extensions).

## Architecture overview

```
              (1) sign-in redirect                       (3) code → tokens, keys, userinfo
 Browser ─────────────────────────► Keycloak :8080 ◄──────────────────────────────┐
    │  ▲ (2) user signs in at Keycloak     │ realm "blueportal"                    │ back channel
    │  └────────── code ───────────────────┘ roles: employee, hr, admin           │ (keycloak:8080)
    ▼                                                                              │
 BluePortal (Django) :8000 ───────────────────────────────────────────────────────┘
    │  accounts · audit · administration · core · hr · dashboard · directory · departments
    ▼
 MySQL 8.4:  employees (original, READ-ONLY) · blueportal (app, sessions, audit) · keycloak (identity)
```

Details: [docs/architecture.md](docs/architecture.md) (authentication and authorization
architecture, module responsibilities) and [docs/database.md](docs/database.md).

## Repository layout

```
team-blue/
├── README.md                    ← you are here
├── docker-compose.yml           ← mysql, keycloak, app, tests
├── .env.example                 ← configuration template (copy to .env)
├── docs/                        ← architecture.md, database.md
├── keycloak/
│   ├── Dockerfile               ← optimized Keycloak 26.8.2 image (MySQL)
│   └── realm/blueportal-realm.json  ← realm, client, roles, demo users (secrets are ${ENV} placeholders)
├── scripts/
│   ├── new-env.ps1              ← creates/updates .env with random secrets
│   ├── db/                      ← database scripts (run inside the MySQL container)
│   └── sso/verify-sso.py        ← live end-to-end sign-in test (standard-library Python)
└── app/                         ← the Django application
    ├── blueportal/              ← settings, test settings, router, test safety, URLs
    └── apps/
        ├── core/                ← layout, design system, charts, pagination, health check
        ├── hr/                  ← read-only data layer over the employees database
        ├── accounts/            ← Keycloak sign-in, role sync, authorization rules  (Phase 3)
        ├── audit/               ← append-only audit log                              (Phase 3)
        ├── administration/      ← user access, permission matrix, audit log viewer   (Phase 3)
        ├── dashboard/  directory/  departments/
```

## Prerequisites

| Software | Why | Check with |
|---|---|---|
| Docker Desktop (WSL 2 backend), about 3 GB free memory | Runs MySQL, Keycloak, the app and the tests | `docker compose version` |
| Git | Source control | `git --version` |
| A clone of `datacharmer/test_db` **next to** this folder | The sample employee data | `Test-Path ..\test_db\employees.sql` |
| Python 3 on Windows (optional) | Only for the live sign-in check `scripts\sso\verify-sso.py` (no packages needed) | `python --version` |

## First-time setup (Windows / PowerShell)

Run from the `team-blue` folder with Docker Desktop running.

**1. Create or update your private `.env`.** It gets random secrets that are never shown or committed.
If you already have a `.env`, only the missing settings are added.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\new-env.ps1
```

**2. Start MySQL and create the database users:**

```powershell
docker compose up -d mysql
docker compose ps                                                    # wait for "(healthy)"
docker compose exec mysql bash /opt/blueportal/db/setup-app-database.sh   # safe to repeat
```

**3. Import the employees database** (first time only, about 3 minutes, validated automatically):

```powershell
docker compose exec mysql bash /opt/blueportal/db/import-employees.sh
```

**4. Start Keycloak.** Its **first** start creates about 90 tables in MySQL. On Docker Desktop for
Windows this is slow (20 minutes or more) unless you temporarily relax disk flushing:

```powershell
docker compose exec mysql bash /opt/blueportal/db/fast-ddl.sh on     # temporary speed-up
docker compose up -d --build keycloak
docker compose ps                                                    # wait until keycloak is "(healthy)"
docker compose exec mysql bash /opt/blueportal/db/fast-ddl.sh off    # restore safe defaults
```

The realm, client, roles and demo users are imported automatically from
`keycloak/realm/blueportal-realm.json`. Later starts take about 20 seconds.

**5. Build and start BluePortal:**

```powershell
docker compose up -d --build app
docker compose ps                                                    # wait for app "(healthy)"
docker compose exec app python manage.py verify_identity_mappings    # demo accounts → real employees
```

**6. Open <http://localhost:8000>** and sign in (next section).

## Signing in: demo accounts

Sign-in happens on Keycloak's page (<http://localhost:8080>); BluePortal never sees passwords.

| Username | Person in the employees database | Roles | What it demonstrates |
|---|---|---|---|
| `employee.demo` | Georgi Facello, #10001, Senior Engineer, Development | Employee | Own salary only; directory; no administration |
| `hr.demo` | Karsten Sigstam, #110228, Manager, Human Resources | Employee + HR | All salaries and personal details; HR dashboard |
| `admin.demo` | Lucien Rosenbaum, #10046, Senior Staff, Research | Administrator | Administration and audit log; **no** salary access |

**Passwords** are random values in your private `.env` file. To see them:

```powershell
Select-String -Path .env -Pattern '^BLUEPORTAL_DEMO_'
```

They are applied when the realm is **first** imported; changing them in `.env` later has no effect
(change them in the Keycloak admin console, or reset Keycloak, see below).

**Sign in:** open <http://localhost:8000>, click **Sign in with BluePortal SSO**, enter the username
and password on the Keycloak page. You return to the page you originally asked for.

**Sign out:** click **Sign out** (top right). This ends both your BluePortal session and your
Keycloak single sign-on session, then shows "You are signed out".

**Sessions:** a BluePortal session ends after 1 hour of inactivity or when the browser closes.
Every 5 minutes BluePortal silently re-checks the Keycloak session and re-reads your roles; if your
Keycloak session ended or your roles were removed, you are signed out.

## Roles and permissions

Roles come from Keycloak and are **additive**. They are enforced on the server for every request.
Hiding a button never replaces a check.

| Capability | Employee | HR | Administrator |
|---|:-:|:-:|:-:|
| Employee directory, profiles (non-sensitive), departments | ✅ | ✅ | ✅ |
| **Own** salary history, date of birth, gender | ✅ | ✅ (via HR) | ❌ |
| **Every employee's** salary history, date of birth, gender | ❌ | ✅ | ❌ |
| HR dashboard (aggregate statistics) | ❌ (home = own profile) | ✅ | ✅ |
| Administration: user access, role overview | ❌ | ❌ | ✅ |
| Audit log | ❌ | ❌ | ✅ |
| HR requests (Phase 5: submit own / manage all) | own | all | – |

- An **Administrator does not see salaries** unless Keycloak *also* assigns the HR role.
- Every view of salary history or personal details is written to the audit log; if the audit
  record cannot be written, the data is not shown.
- Employee accounts must be linked to an existing employee number; sign-in is refused otherwise.

## Using the application

| Page | URL | Who |
|---|---|---|
| Sign-in page | <http://localhost:8000/accounts/login/> | everyone |
| Home | <http://localhost:8000/> | HR/Admin: dashboard · Employee: own profile |
| My profile | <http://localhost:8000/accounts/me/> | accounts linked to an employee |
| Employee directory / profile | `/employees/`, e.g. `/employees/10001/` | all roles |
| Departments | `/departments/`, e.g. `/departments/d005/` | all roles |
| Administration | `/administration/`, `/administration/users/`, `/administration/audit/` | Administrator |
| Health check | `/healthz/` | public (no data) |

## Keycloak administration

Keycloak's own administrator (not a BluePortal user) is `kcadmin`; its password is
`KEYCLOAK_ADMIN_PASSWORD` in `.env`. Admin console: <http://localhost:8080/admin/>

**Give an Administrator the HR role** (or remove it):
Admin console → realm **blueportal** → **Users** → `admin.demo` → **Role mapping** →
**Assign role** → filter by realm roles → `hr` → **Assign**. The change applies at the user's
next sign-in (or within 5 minutes for an active session) and is recorded in the BluePortal audit log.

**Link an account to an employee:** Users → user → **Attributes / Details** → `Employee number`.
Only Keycloak administrators can edit it; users can see it in their account page but cannot change it.
Then check the mapping: `docker compose exec app python manage.py verify_identity_mappings`.

## Everyday commands

| Task | Command |
|---|---|
| Start everything | `docker compose up -d` |
| Rebuild and restart the app after code changes | `docker compose up -d --build app` |
| Status / health | `docker compose ps` |
| Logs | `docker compose logs app --tail 50` · `docker compose logs keycloak --tail 50` |
| Run the automated tests | `docker compose run --rm tests` |
| **Live sign-in test** (all three demo accounts, real Keycloak) | `python .\scripts\sso\verify-sso.py` |
| Check demo account → employee mappings | `docker compose exec app python manage.py verify_identity_mappings` |
| Time the main queries (read-only) | `docker compose exec app python manage.py check_hr_queries` |
| Recompute cached statistics | `docker compose exec app python manage.py warm_hr_cache --refresh` |
| Validate `employees` (counts + SHA-2 + schema) | `docker compose exec mysql bash /opt/blueportal/db/verify-employees.sh` |
| Prove each database user's isolation | `verify-app-database.sh` · `verify-test-database-user.sh` · `verify-keycloak-database-user.sh` (run like the line above) |
| Stop (keeps all data) | `docker compose stop` |

## Automated tests

```powershell
docker compose run --rm tests              # 179 tests, about 10 seconds
python .\scripts\sso\verify-sso.py         # 42 live checks against the running stack
```

The automated suite covers the 104 Phase 2 tests (unchanged) plus Phase 3:

- **Sign-in flow** through the real Django OIDC views: unauthenticated redirects; employee, HR and
  admin sign-in; PKCE, state and nonce; session-key rotation; open-redirect protection.
- **Rejected identities**: unknown, non-numeric, missing or duplicate employee numbers; accounts
  without a BluePortal role; tokens from the wrong issuer or for another client; userinfo for a
  different subject; disabled accounts; forged callback state.
- **Sessions**: logout ends both sessions (POST + CSRF only); silent Keycloak re-checks; revoked roles
  and disabled accounts end existing sessions; expired-session message.
- **Permission matrix**: own vs. other salaries for every role, admin without HR, admin + HR,
  HR and admin independence, administration denied to employees and HR, direct-object access
  refused and audited, salary withheld if auditing fails, query bounds.
- **Configuration**: role groups hold exactly the documented permissions (manual changes are
  reverted); the realm file contains no secrets, uses PKCE and exact redirect URIs, and only
  administrators may edit employee numbers.

Only Keycloak's network answers are simulated in the automated suite; the live script covers the
real Keycloak. **Tests never touch real data:** they run as a MySQL user with no access to
`employees` or `blueportal`, against two throw-away databases.

## Resetting (destructive)

> ⚠️ `docker compose down -v` **deletes ALL database data** (employees, blueportal, keycloak).

**Reset only Keycloak** (re-imports the realm with the passwords currently in `.env`; BluePortal
data is kept, and returning users are re-linked automatically and audited):

```powershell
docker compose stop keycloak
docker compose exec mysql bash -c '. /opt/blueportal/db/lib.sh; mysql_root -e "DROP DATABASE keycloak"'
docker compose exec mysql bash /opt/blueportal/db/setup-app-database.sh
docker compose exec mysql bash /opt/blueportal/db/fast-ddl.sh on
docker compose up -d keycloak       # wait for "(healthy)", then:
docker compose exec mysql bash /opt/blueportal/db/fast-ddl.sh off
```

**Re-import only `employees`:** `docker compose exec mysql bash /opt/blueportal/db/import-employees.sh --force`
then `docker compose exec app python manage.py warm_hr_cache --refresh`.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Set ... in .env` when starting | Run `powershell -ExecutionPolicy Bypass -File .\scripts\new-env.ps1`. |
| Keycloak stays "starting" for a long time on first start | It is creating its schema. Use `fast-ddl.sh on` (setup step 4); check progress with `docker compose logs keycloak`. |
| App container waits forever | It starts only after Keycloak is healthy (`docker compose ps`). |
| "Invalid parameter: redirect_uri" on the Keycloak page | Use `http://localhost:8000` (or `127.0.0.1:8000`). If you changed `APP_HOST_PORT` after the first Keycloak start, reset Keycloak. |
| "Your account is linked to an employee number that does not exist" | Fix the account's `Employee number` in Keycloak; run `verify_identity_mappings`. |
| "Your account has no BluePortal role" | Assign `employee`, `hr` or `admin` in Keycloak. |
| Demo password not accepted | Passwords are set at first realm import. Use the current value in `.env`, or reset Keycloak. After 5 wrong attempts Keycloak locks the account for a few minutes. |
| 403 "You don't have access to this page" | Working as designed for your role (see the permission matrix). |
| `port is already allocated` (3306, 8000 or 8080) | Change `MYSQL_HOST_PORT`, `APP_HOST_PORT` or `KEYCLOAK_HOST_PORT` in `.env` (for the last two, before Keycloak's first start). |

## Security notes

- **Real OIDC**: authorization-code flow with **PKCE (S256)**, state and nonce; confidential client;
  no password grant, no implicit flow; exact redirect and post-logout URIs.
- **Token checks** beyond the library: issuer, audience and authorized party of the ID token, and the
  userinfo subject must equal the ID token subject.
- **Identity mapping** is validated against the read-only employees database at every sign-in; one
  employee number per account; users cannot edit it (Keycloak user profile: admin-only attribute).
- **Authorization** is enforced server-side: `LoginRequiredMiddleware` protects every view by
  default, each view checks a specific permission, and salary data is only reachable through one
  permission-checked function.
- **No privilege escalation**: groups are reset to the Keycloak roles at every sign-in and refresh;
  group permissions are reset to the code-defined matrix at every migration; staff/superuser flags
  and per-user permissions are removed; BluePortal has no Django admin site; administrators cannot
  grant roles (roles live in Keycloak) and cannot disable their own account.
- **Sessions**: server-side, HttpOnly, SameSite=Lax, 1-hour inactivity timeout, end at browser close,
  key rotated at sign-in; logout is POST + CSRF and ends the Keycloak session too.
- **Least privilege per container**: the app never receives the MySQL root, test-user, Keycloak-admin
  or demo passwords; Keycloak's database user cannot read `employees` or `blueportal`.
- **Original data protection is unchanged**: read-only MySQL user, READ ONLY session, model-level guard.
- **Until Phase 4 everything is HTTP on localhost only** (ports bound to `127.0.0.1`). Secure-cookie
  and HSTS settings are switched on with Caddy and HTTPS.
- Keycloak's `kcadmin` is a bootstrap ("temporary") administrator, appropriate for local development.

## Roadmap

| Phase | Scope | Status |
|---|---|---|
| **0** | Repository structure, README, `.gitignore`, `.env.example`, Docker Compose | ✅ Done |
| **1** | MySQL 8.4, import + validate `employees`, separate `blueportal` DB, restricted user | ✅ Done |
| **2** | Django app: HR dashboard, directory, profiles, departments, design system, tests | ✅ Done |
| **3** | Keycloak SSO (OIDC), roles, backend RBAC, salary access, audit foundation, administration | ✅ Done |
| 4 | HTTPS/TLS via Caddy, secure cookies, HSTS | Next |
| 5 | HR ticketing: submit, assign, status workflow, comments, resolution | Planned |
| 6 | HR document repository with role-based access | Planned |
| 7 | Jenkins CI/CD (test → build → deploy), Jenkins login via Keycloak (if practical) | Planned |
| 8 | Hardening, documentation, demo script | Planned |

## Data source and licence

The sample employee data comes from [datacharmer/test_db](https://github.com/datacharmer/test_db)
(about 300,000 fictional employees, 2.8 million salary records), licensed
[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). The data is fabricated and does
not correspond to real people. It is **not** copied into this repository.
