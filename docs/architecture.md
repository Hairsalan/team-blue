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
| Django 5.2 app | All business features, RBAC enforcement, audit logging | 2+ |
| Keycloak | Login (OpenID Connect), user accounts, realm roles; local demo users instead of Active Directory | 3 |
| Caddy | HTTPS termination with an automatically generated local certificate, reverse proxy | 4 |
| Jenkins LTS | CI/CD: checkout, lint, test, build image, deploy | 7 |

## 3. Planned Django applications

```
app/
├── blueportal/          project settings, URLs, WSGI, database router
└── apps/
    ├── core/            base templates, layout, health check, shared utilities
    ├── accounts/        OIDC login/logout, Keycloak role → Django group mapping, emp_no link
    ├── directory/       employees, departments, titles, profiles, salary history (unmanaged models on "employees")
    ├── dashboard/       HR statistics (headcount by department, hires per year, gender ratio, ...)
    ├── tickets/         HR support tickets: submit, assign, status workflow, comments, resolution
    ├── documents/       HR document repository: upload, categorise, role-restricted download
    └── audit/           append-only audit log + viewer for administrators
```

Dependency rule: feature modules may depend on `core`, `accounts`, and `audit`. `audit` depends on nothing else.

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

### 4.3 Data protection

- Database least privilege: the app user is read-only on `employees` (see [database.md](database.md)).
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
  (Django test runner against `test_blueportal`) → build Docker image → deploy with Docker Compose.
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
| **Redis** | Cache dashboard statistics over 300k employees, store sessions, act as a task-queue broker (e.g. Celery for email notifications) | Dashboard queries are isolated in `dashboard` services, and Django's cache/session backends are configurable. |
| **Camunda (BPMN)** | Model multi-step HR processes (ticket escalation, onboarding, document approval) as workflows | Ticket status changes go through one service function with explicit allowed transitions (a simple state machine), which maps naturally to BPMN later. |
| **Event-driven architecture** | Decouple modules (e.g. audit and notifications react to events) | Start with in-process events / the transactional outbox pattern, then move to a broker if needed. |
| **Idempotency** | Prevent duplicate ticket submissions or document uploads on retry/double-click | Forms use POST-redirect-GET with CSRF tokens. Idempotency keys can be added to create endpoints. |
| **Compensation patterns (sagas)** | Undo earlier steps when a multi-step process fails across services (e.g. document stored but metadata write failed) | Inside the monolith, DB transactions handle this. Sagas become relevant only if modules are extracted into services. |
| **Multi-tenancy** | Serve several organisations or universities from one deployment | App tables can gain a `tenant_id`, Keycloak supports one realm per tenant, and the `employees` sample data would become per-tenant data. |
| Kubernetes / microservices | Scale and deploy modules independently | Modular boundaries plus containerised services make extraction possible. Not needed at this project's scale. |
