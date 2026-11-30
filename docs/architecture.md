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
                        ┌──────────────────────── Docker Compose (private network) ───────────────────────┐
 Browser                │                                                                                  │
  https://blueportal.localhost ──┐                                                                         │
  https://sso.blueportal.localhost ─► Caddy :443 (TLS, local CA) ──► app:8000  Django "BluePortal" (gunicorn)
  http://… :80 ──► 308 to https  │      │                                │   │                             │
                        │        │      └───────────────────────────► keycloak:8080  Keycloak (OIDC IdP)  │
                        │        │  network aliases: the two public       │   ▲      back channel: https://sso…
                        │        │  names resolve to Caddy in-network     │   └──── via Caddy, CA-verified │
                        │        │                                        ├──► redis:6379  Redis (cache)   │
                        │        │                                        │    fallback: MySQL bp_cache    │
                        │        │                                        ▼                                │
                        │        │                       MySQL 8.4: employees (read-only) · blueportal · keycloak
  https://jenkins.blueportal.localhost ─► Caddy ──► jenkins:8080  Jenkins controller ──OIDC via Caddy──► Keycloak
                        │                     (profile "ci")  0 executors, no Docker  │ WebSocket (internal) │
                        │                                                             ▼                      │
                        │                    jenkins-agent ── /var/run/docker.sock ──► Docker engine: builds, │
                        │                    (only job blueportal-pipeline)            tests, redeploys "app" │
                        └──────────────────────────────────────────────────────────────────────────────────┘
 GitHub (Hairsalan/team-blue) ◄──polled every ~2 min (HTTPS)── Jenkins
```

| Component | Responsibility | Phase |
|---|---|---|
| MySQL 8.4 | `employees` sample data (read-only to app), `blueportal` app data, `keycloak` identity data | 1 ✅ / 3 ✅ |
| Django 5.2 app (`app` service) | All business features, RBAC enforcement, audit logging | 2 ✅ / 3 ✅ |
| Test runner (`tests` service) | Runs the automated suite against isolated test databases | 2 ✅ |
| Keycloak 26.8.2 (`keycloak` service) | Sign-in (OpenID Connect), user accounts, realm roles, employee-number attribute; local demonstration users (no Active Directory); role-based MFA with TOTP and recovery codes (Phase 9) | 3 ✅ / 9 ✅ |
| Caddy 2.11.9 (`caddy` service) | The only browser-facing service: TLS termination with certificates from its local CA, HTTP→HTTPS redirect, reverse proxy to Django and Keycloak | 4 ✅ |
| `caddy-ca-export` (one-shot) | Copies only the **public** root certificate of the local CA to `./certs` (Windows trust, live checks) and to the `ca_certs` volume (app, Jenkins) | 4 ✅ / 6 ✅ |
| Jenkins 2.580.3 LTS (`jenkins` service, profile `ci`) | CI/CD controller: web UI, Keycloak SSO, job `blueportal-pipeline`, build history and test reports. 0 executors, no Docker access | 6 ✅ |
| Jenkins agent (`jenkins-agent` service, profile `ci`) | Runs every pipeline step (validation, tests, image build, deployment, health check) through the Docker socket | 6 ✅ |
| Redis 8.10.3 (`redis` service) | Primary cache for non-sensitive, role-independent data (statistics, reference data, counts); in memory only, 128 MB LRU, ACL users per purpose | 8 ✅ |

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
    ├── tickets/         ✅ HR requests: submission, assignment, status workflow, conversation, internal notes, history
    └── documents/       ✅ HR document repository: validated uploads, private storage, authorized downloads, soft delete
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
| `tickets` | HR requests: `Ticket`, `TicketComment` (with `is_internal`), append-only `TicketEvent` history; a service layer that is the only writer (permission checks + history + audit in one transaction); employee and HR views | `models.py`, `services.py`, `views.py`, `forms.py` |
| `documents` | HR document repository: `Document` metadata, content/size validation, private storage with random names, authorized streaming downloads, soft delete/restore; service layer as the only reader/writer | `models.py`, `validation.py`, `storage.py`, `services.py`, `views.py` |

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
- Statistics, reference data and result counts are cached in **two tiers** (Phase 8, section 3.4):
  **Redis** first, then Django's **database cache** in MySQL (shared by all workers, survives
  restarts). Both are pre-computed at start-up by `warm_hr_cache`. The data is read-only, so the
  cache is always correct.
- MySQL's InnoDB buffer pool is set to 512 MB so the 138 MB data set stays in memory.

Measured on the real data (warm cache): dashboard ~16 ms, directory page ~20–30 ms, profile ~16 ms,
department pages ~10–25 ms. A new filter combination costs 0.2–1.4 s once (its count), then ~20 ms.
Sorting by last name needs a full sort of 240,000 rows (~0.75 s) because there is no name index.
Details and the measurement command are in [database.md](database.md#7-query-performance).

### 3.4 Redis cache (Phase 8)

**Purpose.** Without a cache the HR dashboard needs about 6 s of SQL (2.3 s for the workforce
totals alone; `check_hr_queries`) because the original schema may not get indexes. Before Phase 8
the MySQL database cache solved this. Redis now serves the same entries from memory and takes the
load off MySQL. The database cache was not duplicated: it became Redis' durable second tier.

```
 request ─► view: login + permission check ─► selector / paginator / ticket service
                                                   │ get_or_compute(key, compute, ttl)
                                                   ▼                       apps/core/caching.py
        ┌─ L1 Redis "default" ──────── hit ───────────────────────────────────────► value
        │   (circuit open? skip)       miss / error ─┐
        │                                            ▼
        │  L2 MySQL bp_cache "fallback" ─ hit ─► value (and refill L1)
        │                                 miss ─► compute from MySQL ─► store in L2 and L1 ─► value
        └─ Redis error ─► circuit open for 30 s (doubling to 5 min); one warning per worker
```

| Aspect | Design |
|---|---|
| Backend | Django's built-in `django.core.cache.backends.redis.RedisCache` (redis-py 8.2.0), alias `default`; `DatabaseCache` table `bp_cache`, alias `fallback` |
| Keys | Django prefix `blueportal:1:` + `bp:hr:v1:<statistic>[:<department>]`, `bp:count:<SHA-256 of SQL + parameters>`, `bp:tickets:v1:status-counts`. No key contains a user, session or role |
| TTL | statistics, reference data, counts 24 h (`HR_STATS_CACHE_SECONDS`); ticket counts 5 min (`TICKET_COUNTS_CACHE_SECONDS`) |
| Invalidation | ticket counts: `caching.invalidate()` after the commit of every create, status or assignee change; everything: `manage.py cache --clear` / `--refresh` (namespace-only `SCAN` + `DEL` in Redis, plus the `bp_cache` table) |
| Never cached | salaries, birth dates, gender of individuals, profiles, ticket/document contents, internal notes, audit entries, sessions, tokens |
| Failure handling | every Redis call is wrapped; errors become a fallback to L2 / computation. Socket timeouts 0.5 s. A stopped container still costs ~3.3 s once per worker (failed DNS lookup), then the circuit breaker skips Redis |
| Redis server | `redis:8.10.3-alpine`, user `redis`, `maxmemory 128mb`, `allkeys-lru`, RDB and AOF off, `/data` on tmpfs, container limit 192 MB, healthcheck `PING` as the app user |
| ACL | `default` off; `blueportal`: keys `blueportal:*`, `+@read +@write +@keyspace +@connection +@transaction -@dangerous +info`; `blueportal_test`: same on `blueportal-test:*` (database 1). Written to a private file at start-up, so no password is on a command line |
| CI/CD | Validation starts Redis if needed (`compose up -d --no-deps redis`) and waits for health; Deploy repeats that before replacing the app; Health check runs `manage.py cache --check` in the new container |

Measured over HTTPS as `hr.demo`
([evidence](evidence/redis-cache-measurement.txt)):

| Scenario | Dashboard |
|---|---|
| empty cache | 8,480 ms |
| Redis hit | 216 ms |
| after a Redis restart (L2 refill) | 222 ms |
| Redis stopped: first request per worker | 3,576 ms |
| Redis stopped: later requests | 306 ms |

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
   │──────────────────────►│ check state ── back channel (https via Caddy)►│ token (+code_verifier)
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
| Hostnames (Phase 4) | Browser **and** Django use `https://sso.blueportal.localhost` (Django's token, JWKS and userinfo calls reach Caddy through a Docker network alias and verify its certificate against the local CA). `KC_HOSTNAME=https://sso.blueportal.localhost` gives the single issuer `https://sso.blueportal.localhost/realms/blueportal`; `KC_PROXY_HEADERS=xforwarded` lets Keycloak see the original scheme behind Caddy; realm `sslRequired=all`; client URLs are HTTPS-only |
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

### 4.1a Multi-factor authentication (Phase 9)

MFA is enforced **inside Keycloak**, before any application receives a token, so BluePortal and
Jenkins needed no code change. The full description, enrolment and recovery procedures are in
[authentication.md](authentication.md).

```
 User ─► Keycloak password ─► conditional MFA check ─────────────► OTP verification ─► BluePortal / Jenkins
                              (realm role mfa-required?            (authenticator code,   (OIDC code flow
                               composite of hr and admin)            or "Try Another Way"   as before; RBAC
                                │ no ─► straight on                  → recovery code;       unchanged)
                                │ yes, not enrolled ─► forced setup: QR code + code, then recovery codes
```

| Aspect | Design |
|---|---|
| Policy | realm role `mfa-required`, composite part of `hr` and `admin`, never of `employee`, never assigned directly |
| Browser flow | `blueportal-browser`: cookie, or password, then a role-conditional sub-flow. Enrolled users: OTP **or** recovery code (alternatives). Not enrolled: OTP and recovery codes **required**, which forces their setup (Keycloak only forces setup for required steps). Others: OTP only if they set it up themselves |
| Password grant | `blueportal-direct-grant`: same rule, so the realm's `admin-cli` password grant cannot bypass MFA |
| Credentials | TOTP (HmacSHA1, 6 digits, 30 s, single use) and 12 single-use recovery codes, stored by Keycloak only |
| SSO | one sign-in (with one code) covers BluePortal and Jenkins in the same browser session |
| Exempt | master realm (`kcadmin`), Jenkins break-glass account (local to Jenkins) |
| Provisioning | `scripts/keycloak/setup-mfa.sh`: idempotent update of the running realm (role, composites, flows, required actions), `--status`, `--disable` (rollback without resetting anything); the realm import file contains the role for fresh installations |
| BluePortal | the token's role claim now also contains `mfa-required`; `portal_roles()` ignores it, so groups and permissions are unchanged (tests) |
| Verification | `scripts/sso/verify-mfa.py`, 44 live checks with temporary users in fresh sessions |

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
| Submit and follow own HR requests (`tickets.submit_ticket`) | ✅ | – | ❌ |
| All HR requests: assign, status, priority, respond, internal notes (`tickets.manage_tickets`) | ❌ | ✅ | ❌ |
| Documents shared with all employees (`documents.view_general_documents`) | ✅ | – | ❌ |
| All documents incl. HR-only; upload, edit, remove, restore (`documents.manage_documents`) | ❌ | ✅ | ❌ |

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
- HTTPS everywhere a browser connects, through Caddy (Phase 4, see 4.7): Secure + `__Host-` cookies,
  HSTS, HTTPS CSRF origin checks, no plain-HTTP application traffic.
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
| HR requests (Phase 5) | `ticket.create`, `ticket.assign`, `ticket.status_change`, `ticket.priority_change`, `ticket.employee_comment`, `ticket.hr_response`, `ticket.internal_note`, refused `ticket.view` (ticket id, reference, requester's employee number, from/to values; message length but **never the text**) |
| Documents (Phase 5) | `document.upload` (incl. refused uploads with reason), `document.download`, `document.update` (changed fields), `document.delete`, `document.restore`, refused `document.view`/`document.download` (id, title, visibility, file type, size, SHA-256; **never contents**) |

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
| Redis | 8.10.3 (`redis:8.10.3-alpine`), client redis-py 8.2.0 | Django 5.2 built-in `RedisCache` backend |
| Jenkins | 2.580.3 LTS, JDK 21 | official `jenkins/jenkins:2.580.3-lts-jdk21` |
| Jenkins plugins | oic-auth 4.737, configuration-as-code 2151, matrix-auth 3.3, job-restrictions 242, job-dsl 3752, workflow-aggregator 608, git 5.11.0, junit 1458, pipeline-graph-view 1053 (+ 66 dependencies, all pinned) | resolved by `jenkins-plugin-cli` against 2.580.3; none affected by a published advisory (checked 2026-11-28) |
| Jenkins agent | inbound-agent 3396 (JDK 21), Docker CLI 29.10.1, Compose 5.8.0, Buildx 0.39.1 | Docker engine 29.7.2 (Docker Desktop) |

### 4.6 Testing the security model

- `docker compose run --rm tests` (197 tests): the real OIDC views with simulated Keycloak responses
  (sign-in, rejections, sessions, logout), the full permission matrix per role, IDOR attempts,
  configuration checks (realm file, group permissions), and the Phase 4 HTTPS behaviour. Every test
  request arrives as HTTPS through the proxy (`apps.core.testing.SecureClient`) with production's
  HTTPS hardening switched on. Tests run as a MySQL user without access to real data.
- `python scripts/sso/verify-sso.py` (60 checks): TLS chain and host name against the local CA,
  HTTP→HTTPS redirects, HSTS, issuer/endpoints, closed internal ports, then the three demo accounts
  end to end, including wrong passwords, Secure cookies, role boundaries and single sign-out.

### 4.7 HTTPS and network exposure (Phase 4)

**Termination.** Caddy terminates TLS (1.2 and 1.3, HTTP/1.1 and HTTP/2) for two names:

| Name | Upstream | Why a separate name |
|---|---|---|
| `https://blueportal.localhost` | `app:8000` (Django/gunicorn) | Application cookies are host-only (`__Host-`), so they are never sent to Keycloak, and vice versa |
| `https://sso.blueportal.localhost` | `keycloak:8080` | Identity provider, own origin, own cookies and security headers |

`*.localhost` names resolve to the local computer in browsers (RFC 6761) without editing the
hosts file. Inside Docker, both names are network aliases of the Caddy container, so the app's
back-channel calls take the same HTTPS path as the browser.

**Certificates.** `local_certs` makes Caddy act as a private CA: a root (10 years) and an intermediate
certificate, short-lived site certificates renewed automatically; nothing is requested from the
internet. The root's private key stays in the `caddy_data` volume, which is mounted only into Caddy
(and read-only into the one-shot exporter). The exporter copies only `root.crt` to `./certs`
(git-ignored), where Windows trusts it via `scripts/certs/trust-local-ca.ps1`. It also copies it to
the named volume `ca_certs` (Phase 6), from which the app uses it as the CA bundle for its back
channel (`OIDC_VERIFY_SSL` = that file); Jenkins and its agent use the same volume. A production deployment would point
Caddy at a real domain (public or organisational CA) with no other changes to the application.

**HTTP.** Port 80 answers every request with `308 Permanent Redirect` to the same HTTPS URL; it never
proxies to the application, so no cookie or credential is accepted over HTTP. HSTS (1 year) tells
browsers to use HTTPS directly afterwards. Django's `SECURE_SSL_REDIRECT` is a second line of defence;
only `/healthz/` (internal container healthcheck, no data) is exempt, which rules out redirect loops.

**Proxy trust.** Caddy sets `X-Forwarded-Proto`, `X-Forwarded-For` and `X-Forwarded-Host` itself and
ignores client-supplied values (no trusted upstream proxies). Because the app is reachable only through
Caddy, Django may trust `X-Forwarded-Proto` (`SECURE_PROXY_SSL_HEADER`) and the audit log takes the
right-most `X-Forwarded-For` entry as the client IP. Caddy forwards the original `Host`, so
`USE_X_FORWARDED_HOST` stays off and `ALLOWED_HOSTS` is an explicit list (`blueportal.localhost`,
plus `127.0.0.1` for the healthcheck). Keycloak uses `KC_PROXY_HEADERS=xforwarded` for the same reason.

**Cookies and CSRF.** Session and CSRF cookies are `Secure`, `HttpOnly`, `SameSite=Lax` and named
`__Host-bp_session` / `__Host-csrftoken`; browsers refuse such cookies over HTTP or with a domain or
path attribute. `CSRF_TRUSTED_ORIGINS` contains only the HTTPS origin, and HTTPS POSTs must carry a
same-origin `Origin`/`Referer`.

**Exposure.**

| Service | Published on the host | Reachable from |
|---|---|---|
| Caddy | `127.0.0.1:80` (redirect only), `127.0.0.1:443` | this computer only |
| Django `app:8000` | no | private Docker network (Caddy) |
| Keycloak `keycloak:8080` (HTTP), `:9000` (health) | no | private Docker network (Caddy; healthcheck inside the container) |
| MySQL `mysql:3306` | no (optional `compose.db-port.yml` → `127.0.0.1` only) | app, Keycloak, tests over the private network |
| Jenkins `jenkins:8080` | no (TCP agent port 50000 disabled) | private Docker network (Caddy; the agent over WebSocket) |
| Docker socket | only mounted into `jenkins-agent` | pipeline steps of `blueportal-pipeline` |
| Redis `redis:6379` | no; password-protected ACL users, default user off | the app (user `blueportal`) and the tests (user `blueportal_test`) over the private network |
| HR document files (`document_data` volume) | no, and no URL maps to it | only the app container, through the authorized download view |

**Security headers (Phase 7).** `apps.core.middleware.SecurityHeadersMiddleware` adds to every
response that does not set its own:
- a **Content-Security-Policy**: `default-src 'self'; script-src 'self'; style-src 'self';
  img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self';
  form-action 'self' https://sso.blueportal.localhost; frame-ancestors 'none'`
- a **Permissions-Policy** (camera, microphone, geolocation, payment and USB off)

Document downloads keep their own stricter `default-src 'none'; sandbox`. No `unsafe-inline` is
needed:
- all JavaScript is in static files, and there are no inline event handlers
- the only former inline styles (chart sizes) are now `data-fraction` / `data-share` attributes
  that `blueportal.js` turns into CSS variables (script-set styles are allowed by CSP)

`form-action` includes Keycloak because sign-in and sign-out forms end in a redirect there.
`test_hardening.py` fails if any main page gains an inline script, style or handler. A headless
browser run over 30 BluePortal and Jenkins pages logged no violation. Django's `SecurityMiddleware`
and `XFrameOptionsMiddleware` already send HSTS, `nosniff`, `Referrer-Policy: same-origin`, COOP
`same-origin` and `X-Frame-Options: DENY`.

**Logs.** Caddy's access log redacts `Cookie`, `Set-Cookie` and `Authorization` values (Caddy default)
and filters OIDC secrets out of logged URLs and redirects: `code`, `id_token_hint`, `session_state`,
`session_code` query parameters, the `Location` response header and the `Referer` request header.
Gunicorn logs only the path (no query string) and the client IP from Caddy. Only the public PKCE
`code_challenge` remains visible.

Inside the private network, Caddy → app/Keycloak traffic is plain HTTP on a single-host bridge network
(standard TLS termination); Keycloak → MySQL uses TLS. Database isolation and every Phase 1–3 control
are unchanged.

### 4.8 HR requests and document repository (Phase 5)

**HR request lifecycle.**

```
 Employee: New request ──► OPEN ──► IN PROGRESS ──► WAITING FOR EMPLOYEE ──► RESOLVED
            (category,        ▲   HR: assign to HR staff, set priority,   │      (employee can no
             subject, text)   │   reply, internal note (HR only)          │       longer reply; HR
                              └────────── employee replies ◄──────────────┘       can reopen)
```

Only HR changes status, priority and assignee (any status → any status, so HR can also reopen).
Assignees must be active users holding `tickets.manage_tickets`. Each change writes a `TicketEvent`
(who, when, from → to) and an `AuditEvent` in the same transaction. Employees see their own requests
only, without internal notes, priority or internal-note history entries; anything else is a 404 and an
audited denial. Requests reference the requester's employee number (`requester_emp_no`) as a snapshot;
no foreign key crosses into the read-only `employees` database.

**Document storage and download path.**

```
 HR upload ─► Django form ─► validation.py ─────────────► storage.py ───────────► Docker volume document_data
 (≤25 MB at Caddy)          extension ∈ {pdf, docx}       name = <uuid4 hex>.<ext>   /var/lib/blueportal/documents
                            content: %PDF- header or      mode 0640, app user only   (mounted ONLY into the app)
                            DOCX zip w/o macros/zip bomb
                            size ≤ DOCUMENT_MAX_UPLOAD_MB  metadata + SHA-256 ─────► MySQL blueportal.documents_document

 Download: /documents/<id>/download/ ─► services.download_response(): sign-in + role + visibility + not removed
           ─► safe_path(): name must match ^[0-9a-f]{32}\.(pdf|docx)$ and stay inside the storage root
           ─► FileResponse: attachment, original (sanitised) file name, Cache-Control: private, no-store,
              Content-Security-Policy: default-src 'none'; sandbox  ─► audit document.download
```

No URL maps to the storage directory (no `MEDIA_URL`, not under `STATIC_ROOT`, Caddy only proxies
to Django), so guessing a stored name gives 404. User-supplied file names never touch the file system;
they are kept only as the download name. Removal is a soft delete (`is_deleted`, `deleted_at`,
`deleted_by`): the document disappears for everyone and downloads stop, but the file and the audit
trail remain, and HR can restore it. Since Phase 7 PDFs are also refused if their dictionaries contain
`/JavaScript`, `/JS`, `/Launch`, `/EmbeddedFile(s)` or `/RichMedia` (also `#`-escaped). This is a
heuristic: content inside compressed object streams is not decompressed, so it complements rather
than replaces an antivirus scan. Not included, by decision: antivirus scanning (ClamAV would need
~1 GB+ RAM, online signature updates and another service) and file replacement/versioning.

## 5. CI/CD with Jenkins (Phase 6)

### 5.1 Components and trust boundaries

```
 GitHub main ◄── git ls-remote every ~2 min ── Jenkins controller (jenkins) ── Keycloak (OIDC, client "jenkins")
                                              │  JCasC: realm, matrix permissions, node, job
                                              │  0 executors · no Docker socket · no host port
                                              │  secrets: /run/secrets/* (Compose secrets)
                                              ▼ WebSocket ws://jenkins:8080 (agent secret from a shared volume)
                                    Jenkins agent (jenkins-agent), label blueportal-docker, 1 executor
                                              │  job restriction: ^blueportal-pipeline/part of .+$
                                              │  /run/secrets/blueportal_env = .env (read-only)
                                              ▼ /var/run/docker.sock  (= root on the Docker host)
                                    Docker engine: build images, run "tests", replace "app"
```

- **Controller.** Configured entirely as code (`jenkins/controller/casc/`):
  - `jenkins.yaml`: agent node, job, location, CSRF, plain-text markup
  - `security-oidc.yaml` (normal mode) or `security-local.yaml` (recovery mode), chosen by
    `JENKINS_SECURITY_MODE`
  - `github-credentials.yaml`: only if a GitHub token is configured

  JCasC refuses to start Jenkins on any unknown or invalid setting. The start script
  (`start-jenkins.sh`) builds a Java trust store containing the JDK's public CAs **plus** the
  BluePortal local CA from the `ca_certs` volume, so both Keycloak and GitHub are verified.
- **Agent.** The only place pipeline steps run. Its Docker socket access is equivalent to root on
  the Docker host, so it is isolated from the controller and limited to one job. Developers cannot
  change jobs or replay pipelines, so what runs there comes from `Jenkinsfile` and `scripts/ci/` on `main`.
- **Agent secret.** An init script on the controller writes Jenkins' own HMAC secret for the node
  into the volume `jenkins_agent_secret`. The agent mounts that volume read-only and connects with it.
  Nothing has to be copied by hand, and the secret is never logged.
- **Resources.** Both services are in the Compose profile `ci`: `docker compose up -d` does not
  start them. Limits: controller 1.5 GB (heap 768 MB), 2 CPUs; agent 768 MB, 2 CPUs. Image builds
  run in the Docker engine, not in the agent's memory.

### 5.2 Authentication and authorization

| Piece | Setting |
|---|---|
| Keycloak client | `jenkins`, confidential, code flow + PKCE S256, no password grant, `fullScopeAllowed=false`, redirect `https://jenkins.blueportal.localhost/securityRealm/finishLogin`, post-logout `/OicLogout` |
| Client roles → claim | `jenkins-admin`, `jenkins-developer` → `jenkins_roles` (ID token, userinfo). BluePortal's realm roles stay in `bp_roles` of client `blueportal-web`; neither client sees the other's roles |
| Jenkins realm | `oic` (plugin oic-auth): discovery `https://sso.blueportal.localhost/realms/blueportal/.well-known/openid-configuration`, user = `preferred_username`, groups = `jenkins_roles`, ID token signature/issuer/audience/expiry/nonce verified, TLS verification on, logout from Keycloak |
| Authorization | Matrix: group `jenkins-admin` → Overall/Administer; group `jenkins-developer` → Overall/Read, View/Read, Job/Read, Job/Build, Job/Cancel, Job/Workspace. Nothing for anonymous or merely authenticated users |
| Break-glass | oic-auth *escape hatch* `jenkins-recovery` (group `jenkins-admin`, bcrypt, 1-2 s delay per attempt) via `/login`; recovery mode `JENKINS_SECURITY_MODE=local` = only that local account, Keycloak not contacted |

### 5.3 Pipeline

`Jenkinsfile` (declarative). Stages run strictly in order; a failure skips everything after it.

| Stage | Script | Key guarantees |
|---|---|---|
| Checkout | `checkout scm` | exact commit recorded (`GIT_COMMIT`), shown in the build description |
| Validation | `scripts/ci/validate.sh` | required files present, no secrets tracked, Compose valid, Python/shell parse, realm placeholders only, Caddyfile valid, MySQL/Keycloak/Caddy healthy |
| Automated tests | `scripts/ci/test.sh` | candidate image built from the commit; complete suite in it via the `tests` service (isolated test databases, `blueportal_test` user); JUnit report (`BLUEPORTAL_JUNIT_XML`) published by the `junit` step |
| Build | `scripts/ci/build.sh` | release image `blueportal-app:build-<n>` with the **same image ID** as the tested one (builds without timestamped attestations, so identical inputs give identical IDs), commit label, non-root user, `check --deploy` clean |
| Deploy | `scripts/ci/deploy.sh` | `main` only; `blueportal-app:dev` ← tested image; `docker compose up -d --no-deps --no-build app`; MySQL/Keycloak/Caddy container IDs must be unchanged; previous image remembered |
| Health check | `scripts/ci/healthcheck.sh`, `check_https.py` | container healthy and running the release image; `/healthz/` 200 over HTTPS through Caddy (CA-verified), HSTS, sign-in enforced, HTTP→HTTPS |
| post failure | `scripts/ci/rollback.sh` | only if deployment started: previous image back, wait healthy |
| post always | `scripts/ci/cleanup.sh` | remove the candidate tag, keep the last five release images |

**Why the app can be deployed from a container.** The agent runs Compose with the repository
checked out in its workspace, not the Windows project folder. So the `app` service must not depend
on host paths. Since Phase 6 it has no bind mounts:
- the realm file (placeholders only) is baked into the image from the extra build context `realm`
- the public CA certificate comes from the named volume `ca_certs`

The agent's Compose run therefore produces the same container as `docker compose` on Windows. It
uses the same `.env`, mounted read-only into the agent as a Compose secret.

**What the pipeline never does:**
- `docker compose down` (let alone `-v`)
- touch the `employees` database: no import, and its user stays read-only; the app's start-up only
  migrates `blueportal`
- restart services other than `app`
- deploy an image that has not passed the tests

### 5.4 Triggers

Jenkins runs locally and is not reachable from GitHub, so instead of a webhook the job polls
(`JENKINS_POLL_SCHEDULE`, default `H/2 * * * *`) with `git ls-remote`, without a workspace, and
builds when `main` moved. **Build Now** starts a run manually; builds never run concurrently.
A pipeline job polls the repository recorded by its **last build's checkout**. A new job with no
builds starts its first build at the first poll. After the repository URL changes, one manual build
is needed before polling follows the new URL.

## 6. Deployment environments

| Environment | Where | Notes |
|---|---|---|
| Development | Each developer's laptop, Docker Compose | `.env` per developer |
| CI/Demo | The same Compose stack, redeployed by Jenkins (`app` service) on the demo machine | Same Compose file and `.env` (read-only Compose secret for the agent) |

## Future extensions

These are **intentionally not part of the initial implementation**, to keep the system simple.
The design keeps room for each of them, and they may be added later as selected advanced
enterprise capabilities.

| Extension | Possible use in BluePortal | Design choices made now that keep it possible |
|---|---|---|
| **Apache Kafka** | Publish domain events (ticket created, document uploaded, employee viewed) to other systems such as notification or analytics services | Modules communicate through service functions, so an event publisher can be added in one place. Audit records are already structured events. |
| **Redis** (cache: **implemented in Phase 8**, §3.4) | Still open: a task-queue broker (e.g. Celery for email notifications). Sessions deliberately stay in MySQL, so a Redis outage never signs anyone out | The cache uses Django's cache API behind `apps.core.caching`; a broker would be a separate Redis database and ACL user |
| **Camunda (BPMN)** | Model multi-step HR processes (ticket escalation, onboarding, document approval) as workflows | Ticket status changes go through one service function with explicit allowed transitions (a simple state machine), which maps naturally to BPMN later. |
| **Event-driven architecture** | Decouple modules (e.g. audit and notifications react to events) | Start with in-process events / the transactional outbox pattern, then move to a broker if needed. |
| **Idempotency** | Prevent duplicate ticket submissions or document uploads on retry/double-click | Forms use POST-redirect-GET with CSRF tokens. Idempotency keys can be added to create endpoints. |
| **Compensation patterns (sagas)** | Undo earlier steps when a multi-step process fails across services (e.g. document stored but metadata write failed) | Inside the monolith, DB transactions handle this. Sagas become relevant only if modules are extracted into services. |
| **Multi-tenancy** | Serve several organisations or universities from one deployment | App tables can gain a `tenant_id`, Keycloak supports one realm per tenant, and the `employees` sample data would become per-tenant data. |
| Kubernetes / microservices | Scale and deploy modules independently | Modular boundaries plus containerised services make extraction possible. Not needed at this project's scale. |
