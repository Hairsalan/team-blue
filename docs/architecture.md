# BluePortal: architecture

## 1. Architectural style: modular monolith

BluePortal is **one deployable Django application** organised into clearly separated
Django apps (modules). Each module owns its models, views, templates, and service functions,
and talks to other modules only through their public service functions, never by reaching
into another module's tables.

Why a modular monolith and not microservices:

- One codebase, one deployment, and one database server are simple for a small team to build, test, and demo.
- Transactions stay local (for example, "change ticket status + write audit entry" is a single DB transaction).
- Clear module boundaries keep the option open to extract a module into a service later
  (see [Future extensions](#future-extensions)) without a rewrite.

## 2. System context

```
                      ┌─────────────────────────── Docker Compose ────────────────────────────┐
                      │                                                                        │
 Browser ──HTTPS:443──┼─► Caddy (TLS) ──► Django "BluePortal" ──► MySQL 8.4                    │
                      │       │            (gunicorn)            ├─ employees  (read-only)     │
                      │       │                │                 └─ blueportal (app data)      │
                      │       └──────► Keycloak (OIDC IdP) ◄─────┘ token validation           │
                      │                                                                        │
                      │   Jenkins ──(Keycloak SSO, target)──► builds & deploys the stack       │
                      └────────────────────────────────────────────────────────────────────────┘
 GitHub (Hairsalan/team-blue) ──polled by──► Jenkins
```

| Component | Responsibility | Phase |
|---|---|---|
| MySQL 8.4 | `employees` sample data (read-only to app), `blueportal` app data, `keycloak` identity data | 1 ✅ / 3 ✅ |
| Django 5.2 app (`app` service) | All business features, RBAC enforcement, audit logging | 2 ✅ / 3 ✅ |
| Test runner (`tests` service) | Runs the automated suite against isolated test databases | 2 ✅ |
| Keycloak 26.8.2 (`keycloak` service) | Sign-in (OpenID Connect), user accounts, realm roles, employee-number attribute; local demonstration users (no Active Directory) | 3 ✅ |
| Caddy | HTTPS termination with an automatically generated local certificate, reverse proxy | 4 |
| Jenkins LTS | CI/CD: checkout, lint, test, build image, deploy | 7 |

## 3. Django applications (modules)

```
app/
├── blueportal/          settings, settings_test, URLs, WSGI, db_routers, test_safety, test_runner
├── templates/           404 / 500 pages
└── apps/
    ├── core/            ✅ layout & design system, charts, pagination, template tags, /healthz/
    ├── hr/              ✅ read-only data layer: unmanaged models + selectors over "employees"
    ├── dashboard/       ✅ HR dashboard (statistics and visualisations)
    ├── directory/       ✅ employee directory (search/filter/paginate) and employee profiles
    ├── departments/     ✅ department list and department details
    ├── accounts/        ✅ Keycloak OIDC sign-in/out, role → group sync, emp_no mapping, authorization rules
    ├── audit/           ✅ append-only audit log (sign-ins, sensitive-data access, access changes)
    ├── administration/  ✅ administrator area: user access, live permission matrix, audit log viewer
    ├── tickets/         Phase 5: HR support tickets
    └── documents/       Phase 6: HR document repository
```

| Module | Responsibility | Key files |
|---|---|---|
| `core` | Base layout (sidebar, top bar, theme), CSS design system (light/dark, responsive), server-side chart geometry (bar lists, SVG column chart, segmented bar), cached-count paginator, template tags/icons, health check | `templates/core/base.html`, `static/core/css/blueportal.css`, `charts.py`, `pagination.py`, `views.py` |
| `hr` | The **only** module that touches the `employees` database. Unmanaged models for all six tables (Django 5.2 composite primary keys), a read-only guard, and *selectors*: every query the UI needs (search, profiles, statistics, departments). Also `check_hr_queries` (performance check) and `warm_hr_cache` (cache pre-computation) commands | `models.py`, `readonly.py`, `selectors.py`, `management/commands/` |
| `dashboard` | Assembles workforce statistics from `hr` selectors and renders KPI tiles and charts | `services.py`, `views.py` |
| `directory` | Directory filter form (validated GET parameters), paginated search results, employee profile page | `forms.py`, `views.py` |
| `departments` | Department overview, department detail with manager history, title breakdown and staff list | `views.py` |
| `accounts` | OIDC backend (token/identity checks, employee mapping, role sync), sign-in/out views, role definitions and the role → permission matrix, object-level authorization rules for sensitive data, `verify_identity_mappings` command | `backends.py`, `roles.py`, `authorization.py`, `services.py`, `views.py` |
| `audit` | `AuditEvent` model (insert-only) and `record()` service used by every module | `models.py`, `services.py` |
| `administration` | Administrator pages: accounts with roles and mappings, enable/disable access, live permission matrix, audit log | `views.py` |

**Dependency rules**

- Feature modules (`dashboard`, `directory`, `departments`; later `tickets`, `documents`) read HR data
  **only through `apps.hr.selectors`**, never through raw SQL or each other's internals.
- Sensitive HR data (salary history, date of birth, gender) is reached **only through
  `apps.accounts.authorization`**, which checks the permission and writes the audit event.
- `core` contains no business logic and depends on no feature module.
- `hr` depends on nothing except Django (it is the data boundary to the legacy database).
- Feature modules may depend on `accounts` (who is the user, what may they see) and `audit` (record it);
  `audit` depends on nothing else.

### 3.1 How the original database is mapped

| Table | Django model | Primary key |
|---|---|---|
| `employees` | `hr.Employee` | `emp_no` |
| `departments` | `hr.Department` | `dept_no` |
| `dept_emp` | `hr.DepartmentAssignment` | composite (`emp_no`, `dept_no`) |
| `dept_manager` | `hr.DepartmentManager` | composite (`emp_no`, `dept_no`) |
| `titles` | `hr.Title` | composite (`emp_no`, `title`, `from_date`) |
| `salaries` | `hr.Salary` | composite (`emp_no`, `from_date`) |

All are `managed = False`, have no migrations (`MIGRATION_MODULES = {"hr": None}`) and are routed
to the `employees` alias by `blueportal.db_routers.HRDataRouter`, which also forbids any migration
on that database. "Current" rows are those with `to_date = 9999-01-01`; tenure is measured up to the
data set's snapshot date (1 August 2002), because the sample data is historical.

### 3.2 Request flow (example: directory page)

```
GET /employees/?department=d005&page=2
  → directory.views.employee_list
      → DirectoryFilterForm validates parameters (invalid values fall back to defaults)
      → hr.selectors.search_employees(...)            lazy queryset with EXISTS filters
      → core.pagination.CachedCountPaginator           COUNT(*) cached per query
      → hr.selectors.with_latest_assignments(page)     2 batch queries for the whole page
  → template: core/partials/employee_table.html + pagination.html
```

### 3.3 Performance design

The original schema has only primary keys and a `dept_no` index, and it must not be changed. So:

- Filters are `EXISTS` sub-queries on primary keys (no duplicate rows, no `DISTINCT`).
- The `employees` session sets `optimizer_switch='semijoin=off'`: a page of 25 rows is found by walking
  employees in primary-key order and stops after about 25 look-ups (measured 1,114 ms → 0.13 ms).
- Each page loads its titles and departments in two batch queries, whatever its size (tested).
- Statistics and result counts are cached in Django's **database cache** (shared by all workers,
  survives restarts) and pre-computed at start-up by `warm_hr_cache`. The data is read-only, so the
  cache is always correct.
- MySQL's InnoDB buffer pool is set to 512 MB so the 138 MB data set stays in memory.

Measured on the real data (warm cache): dashboard ~16 ms, directory page ~20–30 ms, profile ~16 ms,
department pages ~10–25 ms. A new filter combination costs 0.2–1.4 s once (its count), then ~20 ms.
Sorting by last name needs a full sort of 240,000 rows (~0.75 s) because there is no name index.
Details and the measurement command are in [database.md](database.md#7-query-performance).

## 4. Security architecture

### 4.1 Authentication: Keycloak single sign-on (implemented in Phase 3)

BluePortal has **no password login of its own**. It is an OpenID Connect relying party of
Keycloak 26.8.2. The demo users are **local Keycloak users**; there is no Active Directory or LDAP
integration (Keycloak could federate one later without changes to BluePortal).

```
 Browser            BluePortal (Django)                         Keycloak (realm blueportal)
   │ GET /employees/       │                                              │
   │──────────────────────►│ not signed in → /accounts/login/?next=...    │
   │ "Sign in with SSO"    │                                              │
   │──────────────────────►│ /oidc/authenticate/: state, nonce, PKCE      │
   │◄── 302 to Keycloak ───│  (code_verifier kept in the session)         │
   │───────────────────────────────── login page, username + password ───►│
   │◄──────────────── 302 /oidc/callback/?code&state ─────────────────────│
   │──────────────────────►│ check state ── back channel (keycloak:8080) ─►│ token (+code_verifier)
   │                       │ verify ID token: signature (JWKS), expiry,   │ certs (JWKS)
   │                       │   nonce, issuer, audience, authorized party  │ userinfo
   │                       │ userinfo.sub == id_token.sub                 │
   │                       │ employee_number exists in employees DB?      │
   │                       │ roles → groups (exact sync), audit "login"   │
   │◄── 302 to /employees/ │ new session key (fixation-safe)              │
```

| Element | Configuration |
|---|---|
| Realm definition | `keycloak/realm/blueportal-realm.json`, imported automatically at first start (`--import-realm`); secrets and demo passwords are `${ENV}` placeholders filled from `.env` |
| Client | `blueportal-web`: confidential, authorization-code flow only, **PKCE S256 required**, no implicit flow, no password grant, exact redirect URI `/oidc/callback/` and post-logout URI `/accounts/logged-out/` |
| Claims | `bp_roles` (realm roles) and `employee_number` (user attribute) in ID token, access token and userinfo |
| Employee number | Declarative user profile attribute, **editable by administrators only**, pattern-validated; no unmanaged self-service attributes |
| Realm policies | No self-registration, no password reset by e-mail, brute-force lockout after 5 failures, password length ≥ 12, SSO idle 30 min / max 10 h, access token 5 min, login and admin events recorded |
| Hostnames | Browser uses `http://localhost:8080`; Django calls `http://keycloak:8080` (token, JWKS, userinfo). `KC_HOSTNAME` + back-channel-dynamic keep one issuer: `http://localhost:8080/realms/blueportal` |
| Keycloak storage | Own MySQL schema `keycloak` and user, TLS to MySQL, no access to HR data |

Django side (`apps.accounts.backends.BluePortalOIDCBackend`, extending mozilla-django-oidc 5.0.2):

- **Token and identity checks**: issuer, audience (`aud` contains the client id), authorized party,
  and the userinfo subject must equal the ID-token subject. Accounts are matched by Keycloak's
  immutable `sub`, not by e-mail.
- **Employee mapping**: `employee_number` must be numeric and exist in `employees.employees`
  (read-only lookup); one number per account; the `employee` role requires a mapping. Any failure
  refuses the sign-in with a clear message and an audit event. `manage.py verify_identity_mappings`
  checks the realm file in advance.
- **Role synchronisation** at every sign-in and every silent refresh (`SessionRefresh`, every 5 minutes):
  the user's groups become exactly their Keycloak roles; unknown roles are ignored; staff/superuser
  flags and direct permissions are removed. If the refresh fails (Keycloak session ended, roles
  revoked, account disabled) the user is signed out.
- **Sign-out** (`POST /accounts/logout/`, CSRF-protected) flushes the Django session and redirects to
  Keycloak's end-session endpoint with `id_token_hint`, so the SSO session ends too.
- **Sessions**: database-backed, HttpOnly, SameSite=Lax, 1-hour sliding inactivity timeout, end at
  browser close; the key is rotated at sign-in. A data-free marker cookie lets the sign-in page say
  "your session has ended".

### 4.2 Authorisation: RBAC enforced in the backend (implemented in Phase 3)

Keycloak realm roles map 1:1 to Django groups (`BluePortal Employee`, `BluePortal HR`,
`BluePortal Administrator`). The permissions of each group are defined in code
(`apps/accounts/roles.py`) and re-applied after every migration, so manual changes are reverted.

| Capability (Django permission) | Employee | HR | Administrator |
|---|:-:|:-:|:-:|
| Directory, profiles, departments (`hr.view_employee`, `hr.view_department`) | ✅ | ✅ | ✅ |
| Own salary history (`accounts.view_own_salary`) | ✅ | – | ❌ |
| Own date of birth and gender (`accounts.view_own_sensitive_data`) | ✅ | – | ❌ |
| Every employee's salary history (`hr.view_salary_history`) | ❌ | ✅ | ❌ |
| Every employee's date of birth and gender (`hr.view_sensitive_employee_data`) | ❌ | ✅ | ❌ |
| HR dashboard, aggregate statistics (`accounts.view_hr_dashboard`) | ❌ | ✅ | ✅ |
| Administration: user access (`accounts.manage_user_access`) | ❌ | ❌ | ✅ |
| Audit log (`audit.view_auditevent`) | ❌ | ❌ | ✅ |
| *Phase 5*: submit/view own HR requests · manage all requests | own | all | – |
| *Phase 6*: view shared documents · manage HR documents | view | manage | – |

Roles are additive. An Administrator gets salary access **only** if Keycloak also assigns `hr`.
HR staff normally also hold `employee`.

Enforcement layers:

1. `LoginRequiredMiddleware` (Django 5.1+): every view requires sign-in unless explicitly marked
   `@login_not_required` (only the sign-in pages, OIDC endpoints and `/healthz/`).
2. Each view declares its permission (`@permission_required(..., raise_exception=True)` → HTTP 403).
3. Object-level rules for sensitive data live in `apps.accounts.authorization`:
   `can_view_salary(user, emp_no)` = HR permission, or own-salary permission **and** the record is
   the user's own (compared with the mapped employee number, never with a URL parameter).
   `salary_history_for()` is the only path to salary data; it re-checks, audits denials and raises 403.
4. Navigation only shows what the role may use, but hiding is never the protection.
5. Administrators cannot grant roles (roles live in Keycloak, managed by the identity administrator)
   and cannot disable their own account (separation of duties).

### 4.3 Data protection

- Database least privilege: the app user is read-only on `employees` (see [database.md](database.md)).
- Defence in depth for the original data: MySQL privileges, a `READ ONLY` database session, and a
  model-level guard that refuses `save()`, `delete()`, `update()` and bulk writes.
- Automated tests run as a separate MySQL user with no access to real databases (see [database.md](database.md)).
- Documents are stored on a Docker volume outside the web root and served only through
  Django after an access check.
- HTTPS everywhere through Caddy (Phase 4). Secure, HttpOnly, SameSite cookies, HSTS, CSRF protection.
  Until then everything is HTTP on `127.0.0.1` only; `DJANGO_SECURE_COOKIES=true` switches on secure cookies.
- Secrets only in `.env` (git-ignored). Each container receives only the secrets it needs.

### 4.4 Audit logging (foundation implemented in Phase 3)

`audit.AuditEvent` (table `audit_auditevent` in `blueportal`) records who (user and username),
what (category, action), which subject (employee number or account), when (UTC), from where (IP,
user agent), outcome (success / denied / failure) and details. The model refuses updates and
deletes. Administrators read it at `/administration/audit/`.

| Category | Events recorded in Phase 3 |
|---|---|
| Authentication | sign-in, sign-out, refused sign-in (with reason), session ended by a failed refresh, account re-linked |
| Sensitive data | salary history / date of birth / gender viewed (with the basis: `hr_role` or `own_record`), salary access denied |
| Administration | access enabled/disabled, refused self-change, role changes and employee-number changes detected at sign-in |

Sensitive-data events are **fail-closed**: if the event cannot be stored, the data is not shown.
Phases 5–6 add ticket and document events to the same table; a later phase can add retention and export.

### 4.5 Verified component versions

| Component | Version | Note |
|---|---|---|
| Django | 5.2.19 (LTS) | `LoginRequiredMiddleware`, composite primary keys |
| mozilla-django-oidc | 5.0.2 | Classifiers list Django 4.2–5.2; PKCE supported |
| PyJWT / cryptography / requests | 2.15.1 / 50.0.2 / 2.34.2 | installed with mozilla-django-oidc |
| Keycloak | 26.8.2 | optimized image, MySQL storage |
| MySQL | 8.4.13 (LTS) | |

### 4.6 Testing the security model

- `docker compose run --rm tests`: the real OIDC views with simulated Keycloak responses (sign-in,
  rejections, sessions, logout), the full permission matrix per role, IDOR attempts, configuration
  checks (realm file, group permissions). Tests run as a MySQL user without access to real data.
- `python scripts/sso/verify-sso.py`: 42 live checks with the real Keycloak and the three demo
  accounts, including wrong passwords, role boundaries and single sign-out.

## 5. CI/CD (Phase 7)

- `Jenkinsfile` in the repository. Stages: checkout → lint → unit/integration tests
  (`docker compose run --rm tests`, already working in Phase 2) → build Docker image → deploy with Docker Compose.
- Jenkins runs locally in Docker. GitHub cannot send webhooks to a laptop, so Jenkins uses
  **Poll SCM**. A webhook is possible if Jenkins is later hosted on a reachable server.
- Target: Jenkins login through Keycloak SSO using the Jenkins OpenID Connect plugin, with
  a separate Keycloak client and an `admin` role for Jenkins administrators.

## 6. Deployment environments

| Environment | Where | Notes |
|---|---|---|
| Development | Each developer's laptop, Docker Compose | `.env` per developer |
| CI/Demo | Jenkins-deployed Compose stack on the demo machine | Same Compose file, CI-provided secrets |

## Future extensions

These are **intentionally not part of the initial implementation**, to keep the system simple.
The design keeps room for each of them, and they may be added later as selected advanced
enterprise capabilities.

| Extension | Possible use in BluePortal | Design choices made now that keep it possible |
|---|---|---|
| **Apache Kafka** | Publish domain events (ticket created, document uploaded, employee viewed) to other systems such as notification or analytics services | Modules communicate through service functions, so an event publisher can be added in one place. Audit records are already structured events. |
| **Redis** | Faster shared cache for statistics over 300k employees, store sessions, act as a task-queue broker (e.g. Celery for email notifications) | All caching already goes through Django's cache API (currently the built-in database cache), so switching to Redis is a settings change. HR queries are isolated in `hr.selectors`. |
| **Camunda (BPMN)** | Model multi-step HR processes (ticket escalation, onboarding, document approval) as workflows | Ticket status changes go through one service function with explicit allowed transitions (a simple state machine), which maps naturally to BPMN later. |
| **Event-driven architecture** | Decouple modules (e.g. audit and notifications react to events) | Start with in-process events / the transactional outbox pattern, then move to a broker if needed. |
| **Idempotency** | Prevent duplicate ticket submissions or document uploads on retry/double-click | Forms use POST-redirect-GET with CSRF tokens. Idempotency keys can be added to create endpoints. |
| **Compensation patterns (sagas)** | Undo earlier steps when a multi-step process fails across services (e.g. document stored but metadata write failed) | Inside the monolith, DB transactions handle this. Sagas become relevant only if modules are extracted into services. |
| **Multi-tenancy** | Serve several organisations or universities from one deployment | App tables can gain a `tenant_id`, Keycloak supports one realm per tenant, and the `employees` sample data would become per-tenant data. |
| Kubernetes / microservices | Scale and deploy modules independently | Modular boundaries plus containerised services make extraction possible. Not needed at this project's scale. |
