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
| MySQL 8.4 | `employees` sample data (read-only to app) + `blueportal` app data | 1 ✅ |
| Django 5.2 app (`app` service) | All business features, RBAC enforcement, audit logging | 2 ✅ (core HR features) |
| Test runner (`tests` service) | Runs the automated suite against isolated test databases | 2 ✅ |
| Keycloak | Login (OpenID Connect), user accounts, realm roles; local demo users instead of Active Directory | 3 |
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
    ├── accounts/        Phase 3: OIDC login/logout, Keycloak role → Django group mapping, emp_no link
    ├── audit/           Phase 3: append-only audit log + viewer for administrators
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

**Dependency rules**

- Feature modules (`dashboard`, `directory`, `departments`; later `tickets`, `documents`) read HR data
  **only through `apps.hr.selectors`**, never through raw SQL or each other's internals.
- `core` contains no business logic and depends on no feature module.
- `hr` depends on nothing except Django (it is the data boundary to the legacy database).
- From Phase 3: feature modules may depend on `accounts` (who is the user?) and `audit` (record it);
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

### 4.1 Authentication: Keycloak SSO (Phase 3)

- Realm `blueportal`, confidential OIDC client for Django (Authorization Code flow).
- Realm imported from a version-controlled JSON file at startup, so every developer gets the same setup.
- Local demo users (no Active Directory required), one per role. Each user has an `emp_no`
  attribute that links the login to a real record in `employees.employees`.
- Django validates tokens and maps Keycloak realm roles to Django groups on every login.

### 4.2 Authorisation: RBAC enforced in the backend

| Capability | Employee | HR | Administrator |
|---|:-:|:-:|:-:|
| View own profile (incl. own salary history) | ✅ | ✅ | ✅ |
| Employee directory (non-sensitive fields) | ✅ | ✅ | ✅ |
| Other employees' salary history & sensitive fields | ❌ | ✅ | *to be confirmed in Phase 3* |
| HR dashboard statistics | ❌ | ✅ | ✅ |
| Submit / view own tickets | ✅ | ✅ | ✅ |
| Assign, change status, resolve any ticket | ❌ | ✅ | ✅ |
| View documents shared with employees | ✅ | ✅ | ✅ |
| Upload / manage HR documents | ❌ | ✅ | ✅ |
| View audit log | ❌ | ❌ | ✅ |

Rules:

- Every view checks permissions on the server (decorators/mixins), not just by hiding buttons.
- Object-level checks: for example, an employee can only open their own tickets.
- Denied access returns HTTP 403 and is written to the audit log.
- Every RBAC rule gets an automated test (Phase 8).

**Prepared in Phase 2 for this:**

- Django permissions already exist on the HR models: `hr.view_salary_history` (on `Salary`) and
  `hr.view_sensitive_employee_data` (on `Employee`). Phase 3 assigns them to the HR role.
- `hr.selectors.salary_history()` is implemented and tested but **no view calls it and no URL exists**
  (a test asserts `/employees/<n>/salaries/` returns 404). Profiles show a "Restricted information"
  panel instead of salary, date of birth and gender (also asserted by tests).
- Until Phase 3 every page is public to anyone who can reach `127.0.0.1:8000`, which is why the app
  port is bound to the local machine only.

### 4.3 Data protection

- Database least privilege: the app user is read-only on `employees` (see [database.md](database.md)).
- Defence in depth for the original data: MySQL privileges, a `READ ONLY` database session, and a
  model-level guard that refuses `save()`, `delete()`, `update()` and bulk writes.
- Automated tests run as a separate MySQL user with no access to real databases (see [database.md](database.md)).
- Documents are stored on a Docker volume outside the web root and served only through
  Django after an access check.
- HTTPS everywhere through Caddy (Phase 4). Secure, HttpOnly, SameSite cookies, HSTS, CSRF protection.
- Secrets only in `.env` (git-ignored).

### 4.4 Audit logging

An append-only `audit_log` table in `blueportal` records: who (user, role), what (action),
which object, when (UTC), from where (IP, user agent), and outcome (success/denied).
Events logged at least: login/logout/failed login, sensitive-data views (salaries), ticket
lifecycle changes, document upload/download/delete, permission denials, and administrative changes.
The application never updates or deletes audit rows.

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
