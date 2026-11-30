# BluePortal

**BluePortal** is a secure enterprise HR management portal, built by Team Blue for a
university enterprise systems project. It is designed as a **modular monolith**:
one Django application made of clearly separated modules, backed by MySQL, secured
with Keycloak single sign-on, served over HTTPS by Caddy, and built and deployed by Jenkins.

> **Current status: Phase 9 complete (multi-factor authentication).** BluePortal
> is a secure HR portal over HTTPS with Keycloak single sign-on, role-based access, HR requests, a
> document repository and an audit log, built and deployed from GitHub by **Jenkins**
> (<https://jenkins.blueportal.localhost>), with a **Redis** cache (Phase 8). Phase 9 made Keycloak
> require an **authenticator app (TOTP)**, or a single-use **recovery code**, for every HR and
> administrator sign-in; employees keep password-only sign-in ([authentication](docs/authentication.md)).
> **267 automated tests, 65 live sign-in/HTTPS checks, 44 live MFA checks, 59 live workflow checks
> and 38 live Jenkins checks pass** ([test results](docs/test-results.md)).
> (BluePortal does **not** use Active Directory; the demo users live in Keycloak.)
>
> **Submission documents**: [test results](docs/test-results.md) ·
> [demo runbook](docs/demo-runbook.md) · [requirements checklist](docs/requirements-checklist.md) ·
> [report outline](docs/final-report-outline.md) · [presentation outline](docs/final-presentation-outline.md) ·
> [screenshots](docs/screenshots)

---

## Table of contents

1. [Features (full scope)](#features-full-scope)
2. [Technology stack](#technology-stack)
3. [Architecture overview](#architecture-overview)
4. [Repository layout](#repository-layout)
5. [Prerequisites](#prerequisites)
6. [First-time setup (Windows / PowerShell)](#first-time-setup-windows--powershell)
7. [Trusting the local HTTPS certificate (Windows)](#trusting-the-local-https-certificate-windows)
8. [Signing in: demo accounts](#signing-in-demo-accounts)
9. [Multi-factor authentication (MFA)](#multi-factor-authentication-mfa)
10. [Roles and permissions](#roles-and-permissions)
11. [HR requests and documents](#hr-requests-and-documents)
12. [URLs](#urls)
13. [Keycloak administration](#keycloak-administration)
14. [Redis cache](#redis-cache)
15. [Jenkins CI/CD](#jenkins-cicd)
16. [Everyday commands](#everyday-commands)
17. [Automated tests](#automated-tests)
18. [Upgrading an existing installation](#upgrading-an-existing-installation)
19. [Resetting (destructive)](#resetting-destructive)
20. [Troubleshooting](#troubleshooting)
21. [Security notes](#security-notes)
22. [Roadmap](#roadmap)
23. [Data source and licence](#data-source-and-licence)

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
| 7 | HTTPS/TLS through Caddy | 4 | **Done** |
| 8 | HR support ticketing: submission, assignment, status changes, comments, resolution | 5 | **Done** |
| 9 | HR document repository with access restrictions | 5 | **Done** |
| 10 | Audit logging of important user and administrative actions | 3–5 | **Done** (sign-ins, sensitive data, access changes, tickets, documents) |
| 11 | GitHub repository integration | 0 | **Done** (`Hairsalan/team-blue`) |
| 12 | Jenkins CI/CD pipeline: automated testing, building, deployment | 6 | **Done** |
| 13 | Jenkins authentication through Keycloak SSO | 6 | **Done** (with a break-glass local administrator) |
| — | MySQL 8.4 with validated `employees` sample database | 1 | **Done** |

## Technology stack

| Layer | Technology |
|---|---|
| HTTPS / reverse proxy | **Caddy 2.11.9**: TLS 1.2/1.3 with certificates from Caddy's **local certificate authority** |
| Web application | Python 3.12, **Django 5.2 LTS**, server-rendered templates, own CSS design system |
| Sign-in (client) | **mozilla-django-oidc 5.0.2**, extended by a BluePortal backend |
| Identity provider | **Keycloak 26.8.2**, realm `blueportal`, OpenID Connect authorization-code flow with PKCE |
| Application server | gunicorn 23, static files via WhiteNoise |
| Database | **MySQL 8.4 LTS**: `employees` (read-only), `blueportal` (app), `keycloak` (identity) |
| Caching | **Redis 8.10.3** (primary, in memory, Django's built-in `RedisCache` with redis-py 8.2.0) + Django's database cache in MySQL (durable second tier and outage fallback) |
| Document files | Private Docker volume `document_data` (metadata in MySQL `blueportal`) |
| Containers | **Docker Compose** |
| CI/CD | **Jenkins 2.580.3 LTS** (JDK 21), configuration as code, plugin `oic-auth` 4.737 for Keycloak SSO, separate Docker build agent |

Deliberately **not** used: Kafka, Camunda, microservices, Kubernetes (Redis was added in Phase 8, as a cache only) (documented as future
extensions in [docs/architecture.md](docs/architecture.md#future-extensions)).

## Architecture overview

```
     https://blueportal.localhost   https://sso.blueportal.localhost   https://jenkins.blueportal.localhost
 Browser ─────────────┐                     ┌─────────┘                  ┌───────────┘
  (TLS, port 443;     ▼                     ▼                            ▼
   port 80 → 308)  ┌──────────────────────────────────────────────────────────┐ the only service published
                   │ Caddy (local CA certificates)                            │ (127.0.0.1:80 and :443)
                   └──────┬──────────────────┬───────────────────────┬────────┘
          private Docker  │ app:8000         │ keycloak:8080         │ jenkins:8080   (profile "ci")
          network         ▼                  ▼                       ▼
                   BluePortal (Django) ─►  Keycloak  ◄─OIDC (HTTPS)─ Jenkins controller (0 executors,
                          │   OIDC via Caddy (HTTPS)                 │  no Docker access)
                          ├─► Redis (cache, private; on outage:      │ WebSocket
                          │   MySQL cache table)                     │
                          ▼                                          │
                   MySQL 8.4: employees (READ-ONLY) ·                ▼
                   blueportal · keycloak (not published)       Jenkins agent ── Docker socket ──► builds,
                                                               (blueportal-pipeline only)    tests, deploys "app"
```

Details: [docs/architecture.md](docs/architecture.md) (HTTPS, authentication and authorization
architecture, modules) and [docs/database.md](docs/database.md).

## Repository layout

```
team-blue/
├── README.md                    ← you are here
├── Jenkinsfile                  ← the CI/CD pipeline (stages call scripts/ci/*.sh)
├── docker-compose.yml           ← caddy, caddy-ca-export, mysql, keycloak, app, tests,
│                                  jenkins + jenkins-agent (profile "ci")
├── compose.db-port.yml          ← OPTIONAL: publish MySQL on 127.0.0.1 for a database GUI
├── .env.example                 ← configuration template (copy to .env)
├── caddy/Caddyfile              ← HTTPS reverse proxy configuration
├── certs/                       ← (generated, git-ignored) PUBLIC root certificate of the local CA
├── docs/                        ← architecture.md, database.md, test-results.md, demo-runbook.md,
│                                  requirements-checklist.md, final-report/presentation outlines,
│                                  screenshots/ and evidence/ (captured test output)
├── keycloak/                    ← Keycloak image and version-controlled realm
├── jenkins/
│   ├── controller/              ← Jenkins image: pinned plugins, casc/*.yaml (configuration as code)
│   └── agent/                   ← build agent image: inbound agent + Docker CLI (Compose, Buildx)
├── scripts/
│   ├── new-env.ps1              ← creates/updates .env with random secrets
│   ├── certs/trust-local-ca.ps1 ← trust / untrust the local CA for your Windows user
│   ├── keycloak/apply-https-settings.sh ← update a realm imported before Phase 4
│   ├── keycloak/setup-jenkins-client.sh ← add the Jenkins client to a realm imported before Phase 6
│   ├── ci/                      ← pipeline stage scripts (validate, test, build, deploy, healthcheck, rollback)
│   ├── jenkins/verify-jenkins.py ← live Jenkins checks (HTTPS, SSO, roles, break-glass, agent)
│   ├── db/                      ← database scripts (run inside the MySQL container)
│   └── sso/
│       ├── verify-sso.py        ← live end-to-end HTTPS + sign-in test (standard-library Python)
│       └── verify-workflows.py  ← live HR-request and document workflows with the demo accounts
└── app/                         ← the Django application; modules under app/apps/:
                                   core, hr, accounts, audit, administration, dashboard, directory,
                                   departments, tickets (HR requests), documents (HR documents)
```

## Prerequisites

| Software | Why | Check with |
|---|---|---|
| Docker Desktop (WSL 2 backend), about 3 GB free memory | Runs everything | `docker compose version` |
| **Ports 80 and 443 free** on this computer | Caddy listens on them (127.0.0.1 only) | `Get-NetTCPConnection -LocalPort 80,443 -State Listen` (no output = free) |
| A current browser (Edge, Chrome, Firefox) | They resolve `*.localhost` names to this computer automatically | – |
| Git | Source control | `git --version` |
| A clone of `datacharmer/test_db` **next to** this folder | The sample employee data | `Test-Path ..\test_db\employees.sql` |
| Python 3 on Windows (optional) | Only for the live check `scripts\sso\verify-sso.py` (no packages) | `python --version` |

## First-time setup (Windows / PowerShell)

Run from the `team-blue` folder with Docker Desktop running.

**1. Create or update your private `.env`** (random secrets; existing values are kept):

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\new-env.ps1
```

**2. Start MySQL, create the database users, import the employees data** (import: first time only, about 3 minutes):

```powershell
docker compose up -d mysql
docker compose ps                                                         # wait for "(healthy)"
docker compose exec mysql bash /opt/blueportal/db/setup-app-database.sh   # safe to repeat
docker compose exec mysql bash /opt/blueportal/db/import-employees.sh
```

**3. Start Keycloak** (its first start creates its schema; on Docker Desktop for Windows use the temporary speed-up):

```powershell
docker compose exec mysql bash /opt/blueportal/db/fast-ddl.sh on
docker compose up -d --build keycloak
docker compose ps                                                         # wait for keycloak "(healthy)"
docker compose exec mysql bash /opt/blueportal/db/fast-ddl.sh off
```

**4. Start everything else (Caddy, BluePortal):**

```powershell
docker compose up -d --build
docker compose ps        # caddy, mysql, keycloak, app "(healthy)"; caddy-ca-export "Exited (0)"
```

Caddy creates a private certificate authority on its first start; `caddy-ca-export` copies its
**public** root certificate to `certs\blueportal-local-ca.crt`.

**5. Trust the local certificate** (once per computer, next section), then open
**<https://blueportal.localhost>**.

## Trusting the local HTTPS certificate (Windows)

BluePortal's certificates are issued by Caddy's **local certificate authority (CA)**, which exists
only on your computer. Until Windows trusts that CA, browsers show "Your connection isn't private".

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\certs\trust-local-ca.ps1
```

The script prints the CA's subject, expiry and **thumbprint**, then imports it into
*Current User → Trusted Root Certification Authorities* (no administrator rights needed).
Windows shows a security warning: **check that the thumbprint matches** and click **Yes**.
Restart the browser afterwards.

- **Edge and Chrome** use the Windows store: nothing else to do.
- **Firefox**: it uses this store only when `security.enterprise_roots.enabled` is `true`
  (check in `about:config`), or import the certificate in Firefox's own certificate settings.
- **Remove the trust** when you no longer need it:
  `powershell -ExecutionPolicy Bypass -File .\scripts\certs\trust-local-ca.ps1 -Remove`
- The CA's **private key never leaves** the `caddy_data` Docker volume. Never share `caddy_data`.
  Deleting that volume creates a new CA (you would trust the new one and remove the old one).
- Manual alternative: double-click `certs\blueportal-local-ca.crt` → *Install Certificate* →
  *Current User* → *Place all certificates in the following store* → *Trusted Root Certification Authorities*.

## Signing in: demo accounts

Sign-in happens on Keycloak's page (<https://sso.blueportal.localhost>); BluePortal never sees passwords.

| Username | Person in the employees database | Roles | Sign-in | What it demonstrates |
|---|---|---|---|---|
| `employee.demo` | Georgi Facello, #10001, Senior Engineer, Development | Employee | password | Own salary only; directory; no administration |
| `hr.demo` | Karsten Sigstam, #110228, Manager, Human Resources | Employee + HR | password **+ authenticator code** | All salaries and personal details; HR dashboard |
| `admin.demo` | Lucien Rosenbaum, #10046, Senior Staff, Research | Administrator | password **+ authenticator code** | Administration and audit log; **no** salary access |

`hr.demo` and `admin.demo` must set up an authenticator app at their **first** sign-in (next section).

**Passwords** are random values in your private `.env`:

```powershell
Select-String -Path .env -Pattern '^BLUEPORTAL_DEMO_'
```

They are applied when the realm is **first** imported (later changes in `.env` have no effect; change
them in the Keycloak admin console or reset Keycloak).

**Sign in:** open <https://blueportal.localhost>, click **Sign in with BluePortal SSO**, enter the
username and password on the Keycloak page; you return to the page you asked for.
**Sign out:** click **Sign out** (top right): this ends both the BluePortal and the Keycloak session.
**Sessions** end after 1 hour of inactivity or when the browser closes; every 5 minutes BluePortal
silently re-checks the Keycloak session and roles.

## Multi-factor authentication (MFA)

Keycloak asks for a **second factor** after the password for everyone with the HR or administrator
role. That is a 6-digit code from an authenticator app (TOTP) or, if the phone is not at hand, a
single-use recovery code. Employees sign in with a password only. Details, diagrams and procedures:
[docs/authentication.md](docs/authentication.md).

| | Employee | HR | Administrator (also with HR) |
|---|---|---|---|
| Password | ✅ | ✅ | ✅ |
| Authenticator code (TOTP) | – (only if set up voluntarily) | **required** | **required** |
| Recovery codes (single use) | – | 12, generated at enrolment | 12, generated at enrolment |

The policy is the Keycloak realm role **`mfa-required`**, part of `hr` and `admin` (never `employee`):
- An employee who is given HR must set up MFA at the next sign-in.
- The same Keycloak session covers BluePortal **and** Jenkins: one code per sign-in, not per
  application.
- Not affected: Keycloak's own administrator (`kcadmin`, master realm) and the Jenkins break-glass
  account.

### Enrolling the demo accounts (once, with your phone)

1. Install an authenticator app (Google Authenticator, Microsoft Authenticator, FreeOTP, or the one
   in your password manager). The phone's clock must be correct.
2. Open <https://blueportal.localhost> → **Sign in with BluePortal SSO** → `hr.demo` and its
   password (`Select-String -Path .env -Pattern '^BLUEPORTAL_DEMO_HR'`).
3. **Mobile Authenticator Setup**: scan the QR code. If you can't scan, use **Unable to scan?** and
   type the key into the app (time-based, 6 digits, 30 s, SHA1).
4. Enter the 6-digit code from the app, optionally a **Device Name**, then **Submit**.
5. **Recovery Authentication Codes**: 12 codes, shown **once**. Use **Download**, **Print** or
   **Copy**, store them like a password (password manager or paper), never in the repository or a
   screenshot. Tick **I have saved these codes somewhere safe** → **Complete setup**.
6. You are in. Repeat with `admin.demo` in a separate InPrivate window.

From then on, every new sign-in asks for the password and the current code. With no phone, use
**Try Another Way** → **Recovery Authentication Code**.

**Lost phone or codes, new codes, rollback:** [docs/authentication.md](docs/authentication.md)
sections 5–7. In short, an administrator deletes the user's OTP and recovery-code credentials in
the Keycloak admin console (*Users* → user → *Credentials*) and the user enrols again. The password,
roles and employee mapping are unchanged.

```powershell
docker compose exec keycloak bash /opt/blueportal/keycloak-scripts/setup-mfa.sh --status   # who has enrolled
docker compose exec keycloak bash /opt/blueportal/keycloak-scripts/setup-mfa.sh --disable  # rollback
docker compose exec keycloak bash /opt/blueportal/keycloak-scripts/setup-mfa.sh            # enable / repair
```

## Roles and permissions

Roles come from Keycloak, are additive, and are enforced on the server for every request.

| Capability | Employee | HR | Administrator |
|---|:-:|:-:|:-:|
| Employee directory, profiles (non-sensitive), departments | ✅ | ✅ | ✅ |
| **Own** salary history, date of birth, gender | ✅ | ✅ (via HR) | ❌ |
| **Every employee's** salary history, date of birth, gender | ❌ | ✅ | ❌ |
| HR dashboard (aggregate statistics) | ❌ (home = own profile) | ✅ | ✅ |
| Administration: user access, role overview | ❌ | ❌ | ✅ |
| Audit log | ❌ | ❌ | ✅ |
| Submit HR requests, see and reply to **own** requests | ✅ | ✅ | ❌ |
| See **all** requests; assign, change status/priority, respond, internal notes | ❌ | ✅ | ❌ |
| Browse and download documents shared with **all employees** | ✅ | ✅ | ❌ |
| **HR-only** documents; upload, edit, remove, restore documents | ❌ | ✅ | ❌ |

An **Administrator gets no salary, HR-request or document access** unless Keycloak *also* assigns the
HR role (Administrator + HR = both columns). Every view of salary history or personal details is
audited; if auditing fails, the data is not shown.

## HR requests and documents

**HR requests (employees).** *My HR requests* → **New request**: choose a category (payroll,
benefits, leave, personal data, policy, workplace, other), a subject and a description. The request
page shows the status, who handles it, HR's replies and the history; you can add follow-up messages
until it is resolved. Only you and HR staff can see your requests.

**Ticket management (HR).** All requests with counts per status, search (subject, text, employee
name or number, `HR-000123`) and filters (status: active by default, priority, category, assignee:
me / unassigned / a person). On a request HR can assign it to an HR colleague, set the priority,
move it through **Open → In progress → Waiting for employee → Resolved**, reply to the employee or
add an **internal note** (HR only, never shown to the employee). Every change is in the request's
history with name and time, and in the audit log.

**Document repository (everyone with access).** Search by title/description/file name, filter by
category, open details, download. Employees see only documents shared with *all employees*.

**Document management (HR).** **Upload document**: PDF or DOCX up to 10 MB (`DOCUMENT_MAX_UPLOAD_MB`),
title, description, category and visibility (*all employees* or *HR only*). Edit details or visibility
later; **Remove** hides a document from everyone (soft delete, file kept) and **Restore** brings it back.
Uploads are checked by content (a renamed `.exe` is refused; DOCX with macros is refused), stored under a
random name in the private `document_data` volume, and only ever served through the authorized
download link. Uploading, downloading, editing, removing and refused attempts are audited (metadata
only, never contents).

## URLs

| What | URL | Who |
|---|---|---|
| BluePortal | <https://blueportal.localhost> | everyone (sign-in required) |
| Sign-in page | <https://blueportal.localhost/accounts/login/> | everyone |
| Employee directory / profile | `/employees/`, e.g. `/employees/10001/` | all roles |
| Departments | `/departments/`, e.g. `/departments/d005/` | all roles |
| Administration | `/administration/`, `/users/`, `/audit/` | Administrator |
| My HR requests / new request | `/requests/`, `/requests/new/`, e.g. `/requests/12/` | Employee (own), HR |
| Ticket management | `/requests/manage/` | HR |
| Document repository | `/documents/`, e.g. `/documents/3/`, `/documents/3/download/` | Employee (shared), HR (all) |
| Document management / upload | `/documents/manage/`, `/documents/manage/upload/` | HR |
| Keycloak sign-in pages | <https://sso.blueportal.localhost/realms/blueportal/account/> | demo users (own account page) |
| Keycloak admin console | <https://sso.blueportal.localhost/admin/> | `kcadmin` |
| Jenkins (while the `ci` profile runs) | <https://jenkins.blueportal.localhost> | `admin.demo` (admin), `hr.demo` (build) |
| Jenkins pipeline | <https://jenkins.blueportal.localhost/job/blueportal-pipeline/> | same |
| Jenkins break-glass sign-in | <https://jenkins.blueportal.localhost/login> | `jenkins-recovery` |
| `http://...` versions of the above | redirect permanently (308) to `https://` | – |

The former `http://localhost:8000` and `http://localhost:8080` addresses no longer exist.

## Keycloak administration

Keycloak's own administrator (not a BluePortal user) is `kcadmin`; its password is
`KEYCLOAK_ADMIN_PASSWORD` in `.env`. Admin console: <https://sso.blueportal.localhost/admin/>

**Give an Administrator the HR role:** realm **blueportal** → **Users** → `admin.demo` →
**Role mapping** → **Assign role** → realm role `hr`. It applies at the next sign-in (or within
5 minutes) and is recorded in the BluePortal audit log.

**Link an account to an employee:** Users → user → `Employee number` (administrators only), then
`docker compose exec app python manage.py verify_identity_mappings`.

## Redis cache

Redis (Phase 8) makes the HR statistics fast without changing what anyone may see. It is a
**cache only**: losing its contents, or Redis itself, never loses data or features.

```
  Browser ─HTTPS─► Caddy ─► BluePortal (Django, 3 gunicorn workers)
                                │ 1. permission check (RBAC) FIRST, for every request
                                │ 2. apps/core/caching.py: get_or_compute(key)
                                ▼
            ┌──────────── Redis 8.10.3 (service "redis") ────────────┐  L1: in memory, 128 MB, LRU,
            │ private Docker network only · no host port · no disk   │  no persistence; ACL user
            └────────────────────────────────────────────────────────┘  "blueportal" = keys blueportal:*
                                │ miss, or Redis unreachable (circuit breaker)
                                ▼
            MySQL table bp_cache (Django database cache)                L2: durable, refills Redis,
                                │ miss                                  serves during Redis outages
                                ▼
            MySQL "employees" (read-only) / "blueportal": compute, then store in L2 and L1
```

**What is cached** (identical for every user, never personal):

| Data | Key (namespace `blueportal:1:` + …) | TTL |
|---|---|---|
| Dashboard statistics: workforce totals, average tenure, department overview, headcount per title (all and per department), hires per year, gender split (aggregate), latest hires, data snapshot date | `bp:hr:v1:totals`, `…:avg-tenure`, `…:dept-overview`, `…:titles-headcount:<dept or all>`, `…:hires-by-year`, `…:gender-split`, `…:recent-hires:<n>`, `…:snapshot` | 24 h (`HR_STATS_CACHE_SECONDS`) |
| Reference data: departments, job titles | `bp:hr:v1:departments`, `bp:hr:v1:titles` | 24 h |
| Directory result counts (number only), one entry per distinct filter combination | `bp:count:<SHA-256 of the SQL and every parameter>` | 24 h |
| HR request counts per status (numbers only) | `bp:tickets:v1:status-counts` | 5 min, **and removed whenever a request is created or its status/assignee changes** |

**Never cached**: salaries, birth dates or other personal data, profiles, ticket or document
contents, internal notes, restricted documents, the audit log, sessions (they stay in MySQL), tokens
or passwords. Every page checks permissions **before** reading the cache, and no key depends on the
user, so one user's request can never fill or read another user's data. A test dumps every cached
value after HR and employee activity and checks this.

**TTL and invalidation.** The `employees` data never changes, so statistics live for 24 h (this
bounds memory, not correctness). Ticket counts are invalidated on every change (after the database
commit) and expire after 5 minutes as a safety net. Redis evicts the least recently used keys if
the 128 MB limit is ever reached.

**When Redis is down** (stopped, crashed, restarted), BluePortal keeps working:
- Values come from the MySQL cache table, or are computed.
- The first request per gunicorn worker waits for the failed connection: about 3.5 s when the
  container is stopped, because even the DNS lookup of `redis` fails slowly.
- After that, Redis is skipped for 30 s; repeated failures double the pause up to 5 minutes.
- One warning is logged per worker, and a recovery message when Redis answers again.
- After a Redis restart, the MySQL tier refills Redis immediately.

**Measured** (dashboard as `hr.demo` over HTTPS,
[evidence](docs/evidence/redis-cache-measurement.txt)):

| Scenario | Response time |
|---|---|
| empty cache (everything computed from MySQL) | 8,480 ms |
| Redis hit (median of 10; +80 Redis hits, 0 misses) | 216 ms |
| right after a Redis restart (MySQL tier refills Redis) | 222 ms |
| Redis stopped: first request per worker | 3,576 ms |
| Redis stopped: following requests (MySQL cache tier) | 306 ms |

**Security.**
- Redis is reachable only on the private Docker network; no port is published.
- It runs as the non-root `redis` user, keeps nothing on disk, and holds at most 128 MB.
- The default user is **disabled**. The app's ACL user `blueportal` may only use keys
  `blueportal:*` and only read/write/key commands (no `FLUSHALL`, `CONFIG`, `KEYS`, `DEBUG`…;
  `INFO` is allowed).
- The tests use their own user `blueportal_test`, limited to `blueportal-test:*`, like the
  separate MySQL test user.
- Passwords are `REDIS_PASSWORD` / `REDIS_TEST_PASSWORD` in `.env`, generated by `new-env.ps1`.

**Commands:**

```powershell
docker compose ps redis                                    # (healthy)?
docker compose exec app python manage.py cache             # status: keys, memory, hits/misses, TTLs
docker compose exec app python manage.py cache --check     # exit 1 if the app cannot reach Redis
docker compose exec app python manage.py cache --refresh   # clear both tiers and pre-compute again
docker compose exec app python manage.py cache --clear     # clear both tiers (BluePortal keys only)
```

## Jenkins CI/CD

Jenkins builds, tests and deploys BluePortal from GitHub
([`Hairsalan/team-blue`](https://github.com/Hairsalan/team-blue), branch `main`). It is **not started
by `docker compose up -d`**, so it uses no memory unless you need it.

### Architecture

| Container | Image | Role | Access |
|---|---|---|---|
| `jenkins` | `jenkins/jenkins:2.580.3-lts-jdk21` + 76 pinned plugins | Web UI, Keycloak sign-in, job configuration, build history. **0 executors**: it runs no builds. | No host port, only `https://jenkins.blueportal.localhost` through Caddy. **No Docker socket.** |
| `jenkins-agent` | `jenkins/inbound-agent` (JDK 21) + Docker CLI, Compose, Buildx, Python 3 | Runs every pipeline step. Connects to the controller over WebSocket on the private network. | Docker socket, the agent secret (read-only), `.env` as a read-only Compose secret. Accepts **only** `blueportal-pipeline`. |

Everything about Jenkins is configuration as code: [`jenkins/controller/casc/`](jenkins/controller/casc)
defines the security realm, permissions, agent and job. No setup wizard and no clicking are needed,
and a wrong setting stops Jenkins from starting rather than being half-applied. Data lives in the
`jenkins_home` volume (history, test reports) and `jenkins_agent_work` (workspaces).

**Why a separate agent.** Access to the Docker socket is equivalent to root on the Docker host
(Docker Desktop's Linux VM): whoever controls it can start any container and mount any volume. So
only the agent has it, and the agent is locked down:
- the controller (web UI, credentials, script console) has no Docker access
- the agent accepts only the `blueportal-pipeline` job, enforced by the job-restrictions plugin
- HR/developers can start builds but cannot configure jobs or use *Replay*

What the pipeline runs therefore comes only from the reviewed `Jenkinsfile` and `scripts/ci/` on
`main`. Anyone who can push to `main` controls the agent, so protect that branch on GitHub.

### Starting Jenkins

```powershell
docker compose --profile ci up -d          # BluePortal + Jenkins (first start: ~2-3 minutes)
docker compose --profile ci ps             # wait for jenkins "(healthy)"
docker compose stop jenkins-agent jenkins  # stop Jenkins only; BluePortal keeps running
```

Open <https://jenkins.blueportal.localhost> and choose **Sign in** (Keycloak, same accounts as BluePortal).

### Who can do what (Keycloak client roles of client `jenkins`)

| Account | Keycloak role | Jenkins permissions |
|---|---|---|
| `admin.demo` | `jenkins-admin` | Administrator (Overall/Administer) |
| `hr.demo` | `jenkins-developer` | See jobs, start and cancel builds, read logs, test results and workspaces. No configuration, no Replay, no script console. |
| `employee.demo` | none | **No access**: Jenkins answers 403 ("missing the Overall/Read permission") |
| `jenkins-recovery` | (local break-glass account) | Administrator, also when Keycloak is down |

These are **client roles of the Keycloak client `jenkins`**, sent in the token claim `jenkins_roles`.
They are separate from BluePortal's realm roles (`employee`, `hr`, `admin`, claim `bp_roles`):
being HR in BluePortal grants nothing in Jenkins and vice versa. To give someone Jenkins access, go
to the Keycloak admin console → realm **blueportal** → **Users** → user → **Role mapping** →
**Assign role** → filter by clients → `jenkins` `jenkins-developer` (or `jenkins-admin`).
Anonymous visitors and signed-in users without a Jenkins role get no permissions at all.

**Keycloak client `jenkins`:**
- confidential client using the authorization-code flow with **PKCE (S256)**
- redirect URI exactly `https://jenkins.blueportal.localhost/securityRealm/finishLogin`; after
  sign-out, back to `/OicLogout`
- no password grant
- `fullScopeAllowed=false`, so Jenkins tokens carry only Jenkins roles

Jenkins reads the endpoints and issuer from Keycloak's discovery document over HTTPS, verified
against the local CA (imported into Jenkins' Java trust store at start-up next to the public CAs, so
GitHub stays verified too). It checks every ID token's signature, issuer, audience (`jenkins`),
expiry and nonce. Signing out of Jenkins also ends the Keycloak session.

### Break-glass (emergency) administrator

`JENKINS_RECOVERY_USER` / `JENKINS_RECOVERY_PASSWORD` in `.env` (random, generated by `new-env.ps1`):

- **Keycloak is up but you cannot sign in**: go to <https://jenkins.blueportal.localhost/login>
  and use the username/password form. The account is a Jenkins administrator; the password is
  stored only as a bcrypt hash, and each attempt is slowed by 1-2 s.
- **Keycloak is down or misconfigured**: set `JENKINS_SECURITY_MODE=local` in `.env` and run
  `docker compose --profile ci up -d jenkins`. Jenkins then ignores Keycloak entirely, and only the
  break-glass account can sign in (at `/login`). Set it back to `oidc` and run the same command when fixed.

The Phase 6 set-up followed this order: Jenkins first ran in `local` mode, the break-glass sign-in
was verified, and only then was SSO enabled.

### GitHub integration

- **Job**: `blueportal-pipeline` (*BluePortal CI/CD*) = *Pipeline script from SCM*:
  `BLUEPORTAL_GIT_URL` (default `https://github.com/Hairsalan/team-blue.git`), branch `main`,
  script path `Jenkinsfile`.
- **Trigger**: Jenkins runs locally and GitHub cannot reach it, so there is **no webhook**. Instead
  Jenkins **polls** GitHub every ~2 minutes (`JENKINS_POLL_SCHEDULE=H/2 * * * *`) and starts a build
  when `main` has a new commit. **Build Now** starts one manually.
- **Credentials**: the repository is public and needs none. If it becomes private, create a
  fine-grained GitHub token for this one repository with **Contents: Read-only**, put it in
  `GITHUB_READONLY_TOKEN` in `.env`, and run `docker compose --profile ci up -d jenkins`. Jenkins
  then stores it encrypted as credential `github-readonly` and the job uses it. No token is ever
  written into the `Jenkinsfile` or the repository.

### The pipeline

[`Jenkinsfile`](Jenkinsfile) runs these stages on the agent. Each one must succeed before the next
starts; the stage logic is in [`scripts/ci/`](scripts/ci):

| Stage | What happens |
|---|---|
| **1. Checkout** | Clones the new commit of `main`; prints commit, author and message. |
| **2. Validation** | Checks:<br>• required files are present<br>• no `.env`/keys/certificates are tracked by Git<br>• `docker compose config` is valid<br>• every Python file and shell script parses<br>• the realm JSON is valid with placeholder-only secrets<br>• the Caddyfile is valid (`caddy validate`)<br>• MySQL, Keycloak and Caddy are healthy |
| **3. Automated tests** | Builds the candidate image `blueportal-app:ci-<n>` and runs the **full test suite** in it through the existing `tests` service. The suite uses the isolated test databases and the restricted `blueportal_test` MySQL user, which cannot touch `employees` or `blueportal`. Results are published as a JUnit report. **Any failure stops the pipeline: nothing is built or deployed.** |
| **4. Build** | Builds and tags the release image `blueportal-app:build-<n>`. It must have the **same image ID as the tested image**, carry the commit label, and run as the non-root user. `manage.py check --deploy` must report no warnings. |
| **5. Deploy** | `main` only. Tags the tested image as `blueportal-app:dev`, then runs `docker compose up -d --no-deps --no-build app`. **Only the app container is replaced**, and the stage verifies that MySQL, Keycloak and Caddy were not restarted. No volume is removed (there is no `down`, and never `down -v`). The `employees` database is never imported or written; the app only migrates its own `blueportal` database. |
| **6. Health check** | Checks that:<br>• the container is `healthy` and runs exactly the release image<br>• through Caddy over HTTPS (certificate verified), `/healthz/` answers 200 with HSTS<br>• pages require sign-in<br>• HTTP redirects to HTTPS |

If **Deploy** or **Health check** fails, the previously running image is put back automatically
(rollback) and the build is marked failed. Every build's number and commit are shown in
BluePortal's page footer (*build Jenkins #12 (3f2a…)*), so you can see what is live.

### Triggering a build and reading the results

- **Automatically**: push to `main`. Within ~2 minutes the job shows a new build "Started by an SCM
  change"; **Polling Log** on the job page shows each check.
- **Manually**: job page → **Build Now** (`admin.demo` or `hr.demo`).
- **Progress**: build → **Pipeline Overview** (stage graph) or **Console Output**.
- **Test results**: build → **Tests** (all tests with durations and failure details); the job page
  shows the test trend across builds.
- **Deployment**: the build ends with `DEPLOYMENT SUCCESSFUL: Jenkins #<n> (<commit>) is live at
  https://blueportal.localhost`; the BluePortal footer shows the new build number.

### Demonstration: from commit to deployment

1. Start everything: `docker compose --profile ci up -d`. Sign in to Jenkins as `admin.demo` and
   open **BluePortal CI/CD**. Before the demo, make sure the last build is green and came from
   GitHub (if not, press **Build Now** once and wait for SUCCESS).
2. Make a visible change, for example the footer text in `app/apps/core/templates/core/base.html`.
3. `git commit -am "Demo: footer text"` and `git push`.
4. Within ~2 minutes Jenkins starts a build: **Started by an SCM change** (*Polling Log* shows the new commit).
5. Watch the stages: Checkout → Validation → Automated tests (see **Tests**) → Build → Deploy → Health check.
6. The build ends **SUCCESS** with `DEPLOYMENT SUCCESSFUL`.
7. Reload <https://blueportal.localhost>: the change is live and the footer shows the new build number.
8. Optional: make a test fail (e.g. change an expected value in a test), push, and show that the
   build stops at **Automated tests**, the Tests page names the failing test, and the live site is unchanged.

## Everyday commands

| Task | Command |
|---|---|
| Start everything | `docker compose up -d` |
| Rebuild and restart the app after code changes | `docker compose up -d --build app` |
| Status / health | `docker compose ps` |
| Logs | `docker compose logs app --tail 50` · `logs keycloak` · `logs caddy` |
| Run the automated tests | `docker compose run --rm tests` |
| **Live HTTPS + sign-in test** (all three demo accounts) | `python .\scripts\sso\verify-sso.py` |
| **Live HR-request + document workflows** (creates a resolved test request and two removed test documents) | `python .\scripts\sso\verify-workflows.py` |
| Back up the document files | `docker run --rm -v blueportal_document_data:/d -v ${PWD}:/b alpine tar czf /b/documents-backup.tgz -C /d .` (store outside the repo) |
| Check demo account → employee mappings | `docker compose exec app python manage.py verify_identity_mappings` |
| Time the main queries (read-only) | `docker compose exec app python manage.py check_hr_queries` |
| Validate `employees` (counts + SHA-2 + schema) | `docker compose exec mysql bash /opt/blueportal/db/verify-employees.sh` |
| Prove each database user's isolation | `verify-app-database.sh` · `verify-test-database-user.sh` · `verify-keycloak-database-user.sh` |
| Open a MySQL shell (no host port needed) | `docker compose exec mysql mysql -uroot -p` |
| Optional: MySQL on 127.0.0.1 for a database GUI | `docker compose -f docker-compose.yml -f compose.db-port.yml up -d mysql` |
| **Start Jenkins too** (controller + agent) | `docker compose --profile ci up -d` |
| Stop only Jenkins | `docker compose stop jenkins-agent jenkins` |
| **Live Jenkins checks** (HTTPS, SSO roles, break-glass, agent, job) | `python .\scripts\jenkins\verify-jenkins.py` (add `--build` to also start the pipeline as `hr.demo`) |
| Jenkins logs | `docker compose logs jenkins --tail 50` · `docker compose logs jenkins-agent --tail 50` |
| **Redis cache status** (keys, memory, hit ratio) | `docker compose exec app python manage.py cache` |
| Refresh / clear the cache (both tiers) | `docker compose exec app python manage.py cache --refresh` · `--clear` |
| Simulate a Redis outage (BluePortal keeps working) | `docker compose stop redis`, later `docker compose start redis` |
| Stop (keeps all data) | `docker compose stop` |

## Automated tests

```powershell
docker compose run --rm tests              # 267 tests, about 25 seconds (needs Redis running)
python .\scripts\sso\verify-mfa.py         # 44 live MFA checks (temporary test users)
python .\scripts\sso\verify-sso.py         # 65 live sign-in and HTTPS checks
python .\scripts\sso\verify-workflows.py   # 59 live HR-request and document checks
python .\scripts\jenkins\verify-jenkins.py # 38 live Jenkins checks (needs: docker compose --profile ci up -d)
```

Jenkins runs the same automated suite in every pipeline build and publishes it as a JUnit report
(set `BLUEPORTAL_JUNIT_XML` to get the XML file outside Jenkins too).

- **Live scripts and MFA (Phase 9)**:
  - `hr.demo` and `admin.demo` need a second factor, so in a terminal the scripts ask for the
    current code (hidden input, never stored).
  - Before those accounts are enrolled, `--temporary-demo-enrolment` lets the scripts enrol them
    in memory for the run and delete exactly those credentials again at exit.
  - `verify-mfa.py` uses its own temporary users and needs neither.
- **Phase 9 tests (4 automated + 44 live)**:
  - automated: the `mfa-required` role in the token changes no BluePortal permission, and alone
    grants none; the realm file has the role in `hr`/`admin` only, never assigned directly
  - live, `verify-mfa.py` with temporary users in fresh sessions: forced enrolment that cannot be
    skipped, wrong codes refused, valid codes accepted, recovery codes single-use and
    regeneration, role changes, the password-grant path, SSO between BluePortal and Jenkins
    without a second prompt, permissions unchanged, demo accounts, Jenkins break-glass
- **Phase 8 tests (17)**: run against the real Redis as the restricted `blueportal_test` user:
  - connectivity and ACL (the test user cannot read app keys)
  - miss then hit with TTL, cached `None`, TTL expiry
  - the MySQL tier refilling Redis
  - invalidation of both tiers, and namespace-only clearing
  - the `cache` command
  - dashboard repeat visits with zero HR queries
  - directory count keys per filter
  - ticket counts invalidated on create and status change
  - permissions never bypassed by a warm cache
  - no salary, birth date, ticket text or user name in any cached value
  - Redis outage: every page works, one warning, zero HR queries on the MySQL tier, the `--check`
    failure, and the retry pause doubling and resetting
- **Phase 7 tests (8)**: the Content-Security-Policy (no `unsafe-inline`, `frame-ancestors 'none'`) and
  Permissions-Policy on pages, redirects and the sign-in page; every main page for all roles is free
  of inline scripts, inline styles, event handlers and `javascript:` URLs; PDFs with JavaScript,
  launch actions or embedded files are refused (also with `#`-escaped names) while ordinary PDFs pass.
  The live sign-in script checks both headers on the running stack (62 checks).
- **Phase 6 tests (8)**: the Keycloak client `jenkins` (confidential, PKCE, exact HTTPS redirect and
  logout URLs, placeholder-only secret, no full scope, roles only in `jenkins_roles`, demo role
  assignments: none for `employee.demo`), the JUnit report (every outcome incl. subtests), the realm
  file baked into the image, and the build label in the footer.
- **Live Jenkins checks (38)**:
  - certificate and HTTPS redirect, HSTS, closed ports 8080/50000
  - anonymous refused; break-glass sign-in works, wrong password refused, Secure + HttpOnly session cookie
  - Keycloak sign-in with PKCE for each demo account:
    - `admin.demo` is administrator
    - `hr.demo` can build but not configure, administer or use the script console
    - `employee.demo` is refused
  - agent connected, controller has 0 executors, job reads `Jenkinsfile` from `main` with polling,
    agent restricted to the job, no secret on the System Information page
  - single sign-out
- **Phase 5 tests (33)**: tickets (submission and validation, own-tickets-only lists, 404 + audited
  denial for another employee's ticket, employees cannot change status/priority/assignee or add internal
  notes, HR filters/search, assignment only to HR staff, internal notes and priority hidden from the
  employee, ordered history, no message text in the audit log, admin without HR refused, admin + HR
  allowed, navigation per role) and documents (PDF/DOCX upload with checksum and random storage name,
  rejection of wrong types, renamed files, macros, empty and oversized files with nothing written to
  disk, path-traversal names, general vs HR-only access, downloads only through Django with
  attachment/no-store/sandbox headers, admin without HR refused, storage not reachable by any URL,
  metadata edit, soft delete and restore, audit records for every action).
- **Earlier phases**: the 104 Phase 2 and 76 Phase 3 tests, plus 17 Phase 4 tests: HTTP → HTTPS
  redirect without loops, healthcheck exemption, HSTS, Secure/`__Host-` session and CSRF cookies,
  HTTPS CSRF origin checks, HTTPS-only OIDC callback/logout/next URLs, runtime HTTPS settings
  (every OIDC endpoint https, verification never off), and the audit client IP behind the proxy.
  Since Phase 4 every test request arrives as an HTTPS request through the proxy (`SecureClient`),
  exactly like production traffic, with the production HTTPS hardening switched on.
- **Live script**: certificates verified against the local CA (chain and host name, TLS 1.2+),
  HTTP → HTTPS redirects for both hosts, HSTS, the HTTPS issuer and endpoints, closed internal
  ports, then the three demo accounts end to end (PKCE, https callback, Secure cookies that are never
  sent over HTTP, role boundaries, single sign-out).

Tests never touch real data (separate MySQL user without access to `employees` or `blueportal`).

## Upgrading an existing installation

**From Phase 8 to Phase 9 (MFA)**, in PowerShell (also on a fresh installation, once):

```powershell
docker compose exec keycloak bash /opt/blueportal/keycloak-scripts/setup-mfa.sh
```

It updates the **running** realm without touching users, passwords, clients or credentials:
role `mfa-required` in `hr`/`admin`, the MFA flows, and the enrolment actions. A fresh realm import
already contains the role. Then enrol `hr.demo` and `admin.demo` (above).

**From Phase 7 to Phase 8 (Redis)**, in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\new-env.ps1   # adds REDIS_PASSWORD, REDIS_TEST_PASSWORD
docker compose up -d --build        # starts Redis, then the app (which now uses it)
docker compose exec app python manage.py cache
```

Through Jenkins: after Phase 8 is merged into `main`, the pipeline starts Redis itself if it is not
running (Validation) and checks that the new app version reaches it (Health check).

**From Phase 5 to Phase 6 (Jenkins)**, in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\new-env.ps1   # adds JENKINS_* settings and secrets
docker compose up -d --build        # app now uses named volumes; Caddy gets the Jenkins site
docker compose exec keycloak bash /opt/blueportal/keycloak-scripts/setup-jenkins-client.sh
docker compose --profile ci up -d --build                       # Jenkins controller + agent
python .\scripts\jenkins\verify-jenkins.py
```

`setup-jenkins-client.sh` adds the `jenkins` client and its roles from the realm file. It skips
anything that already exists, so BluePortal's client, roles and users are unchanged. It is safe to
run again. A fresh installation imports the client automatically.

**From Phase 3 (HTTPS settings).** Keycloak keeps its realm in its database, so a realm imported
before Phase 4 still allows the old `http://localhost:8000` URLs. After `docker compose up -d --build`, run once:

```powershell
docker compose exec keycloak bash /opt/blueportal/keycloak-scripts/apply-https-settings.sh
```

It switches the client to HTTPS-only redirect/logout URLs and the realm to "HTTPS required for all
requests". Then trust the local certificate (above). Your `.env` gains `BLUEPORTAL_HOST` and
`KEYCLOAK_HOST` via `new-env.ps1`; `APP_HOST_PORT` and `KEYCLOAK_HOST_PORT` are no longer used.

## Resetting (destructive)

> ⚠️ `docker compose down -v` **deletes ALL data volumes** (databases, uploaded HR documents,
> Jenkins history **and** the local CA). Back up `document_data` first (see Everyday commands).
> The Jenkins pipeline never runs `down` at all.

**Reset only Jenkins** (configuration is code, so only build history is lost):
`docker compose stop jenkins-agent jenkins`, then
`docker compose rm -f jenkins jenkins-agent`, then
`docker volume rm blueportal_jenkins_home blueportal_jenkins_agent_secret blueportal_jenkins_agent_work`,
then `docker compose --profile ci up -d`.

**Reset only Keycloak** (re-imports the realm with the passwords currently in `.env`):

```powershell
docker compose stop keycloak app
docker compose exec mysql bash -c '. /opt/blueportal/db/lib.sh; mysql_root -e "DROP DATABASE keycloak"'
docker compose exec mysql bash /opt/blueportal/db/setup-app-database.sh
docker compose exec mysql bash /opt/blueportal/db/fast-ddl.sh on
docker compose up -d keycloak       # wait for "(healthy)", then:
docker compose exec mysql bash /opt/blueportal/db/fast-ddl.sh off
docker compose up -d
```

**New local CA** (e.g. if `caddy_data` was lost): `docker compose up -d` creates and exports a new
one; run `trust-local-ca.ps1` again and remove the old CA in `certmgr.msc` (Current User →
Trusted Root Certification Authorities → "Caddy Local Authority").

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Browser: "Your connection isn't private" / `NET::ERR_CERT_AUTHORITY_INVALID` | The local CA is not trusted yet: run `scripts\certs\trust-local-ca.ps1`, restart the browser. |
| Certificate warning only in Firefox | Enable `security.enterprise_roots.enabled` in `about:config`, or import `certs\blueportal-local-ca.crt` in Firefox's certificate settings. |
| `blueportal.localhost` "can't be reached" | Make sure `caddy` is running (`docker compose ps`). Browsers resolve `*.localhost` themselves; non-browser tools may not (see next row). |
| A command-line tool cannot resolve `*.localhost` | Windows' resolver does not handle these names. curl resolves them itself; for other tools add `127.0.0.1 blueportal.localhost sso.blueportal.localhost` to `C:\Windows\System32\drivers\etc\hosts` (administrator). |
| `curl` on Windows: `CERT_TRUST_REVOCATION_STATUS_UNKNOWN` | Windows' TLS library wants a revocation list, which a private CA does not publish. Use `curl --ssl-revoke-best-effort --cacert certs\blueportal-local-ca.crt https://blueportal.localhost/` (chain and host name are still verified). |
| `port is already allocated` for 80 or 443 | Another program (IIS, Skype, another proxy) uses the port; stop it. BluePortal needs 443 (and 80 for the redirect). |
| Keycloak page: "Invalid parameter: redirect_uri" | The realm still has pre-Phase 4 URLs: run `apply-https-settings.sh` ([upgrading](#upgrading-an-existing-installation)). |
| Keycloak page: "HTTPS required" | You reached Keycloak without TLS (e.g. directly on the internal network). Always use `https://sso.blueportal.localhost`. |
| App not starting, `caddy-ca-export` failed | `docker compose logs caddy caddy-ca-export`; the export waits for Caddy's CA, then the app starts. |
| Sign-in loops back to the sign-in page | Use `https://blueportal.localhost` (cookies are HTTPS-only and host-bound); clear site data if you used older URLs. |
| "Your account is linked to an employee number that does not exist" | Fix the account's `Employee number` in Keycloak; run `verify_identity_mappings`. |
| 403 "You don't have access to this page" | Working as designed for your role. |
| A request or document "can't be found" (404) | You are not allowed to see it (another employee's request, an HR-only or removed document). Existence is deliberately not revealed. |
| Upload refused: "Only PDF and DOCX files…" / "not a valid PDF/DOCX" / "macros are not allowed" | The file's real content is checked; save it as a normal PDF or a macro-free DOCX. |
| Upload refused: "PDF files with scripts, launch actions or attached files…" | The PDF contains active content. Print or export it again as a plain PDF (e.g. *Microsoft Print to PDF*). |
| A page looks unstyled or a chart is empty after a code change | Check the browser console for a *Content Security Policy* message: templates must not use inline `<script>`, `style=""` or `on…=` handlers (a test enforces this). |
| Upload refused: "the maximum is 10.0 MB" (or the browser shows *413*) | Larger than `DOCUMENT_MAX_UPLOAD_MB` (Django) or 25 MB (Caddy). Compress the file or raise the limit in `.env` and run `docker compose up -d app`. |
| "Invalid authenticator code" although the code is current | Check the phone's clock (automatic time). Each code works only once: wait for the next one. After 5 wrong attempts the account is locked for a while (see authentication.md §6). |
| HR/admin sign-in goes straight in without a code | MFA is not enabled on this Keycloak: run `setup-mfa.sh` (above) and check `setup-mfa.sh --status`. |
| A live check script stops with "needs a one-time code" | `hr.demo`/`admin.demo` are enrolled: run the script in a terminal (it asks for the code), or use `verify-mfa.py`, which needs no demo-account codes. |
| `docker compose up` says `REDIS_PASSWORD` must be set | Run `scripts\new-env.ps1` once (adds the Phase 8 settings), then retry. |
| `manage.py cache` says Redis is NOT reachable | `docker compose ps redis`; `docker compose up -d redis`; `docker compose logs redis`. BluePortal keeps working on the MySQL cache meanwhile. |
| The dashboard is slow (several seconds) once | The cache was empty (first start, after `cache --clear`) or Redis just went down; later requests are fast again. `cache --refresh` pre-computes everything. |
| `NOPERM` errors in `docker compose logs app` | The Redis ACL refused a command or key, by design (only `blueportal:*` keys, no dangerous commands). The app falls back to MySQL; report it as a bug. |
| Nobody can be chosen in "Assignee" | Only HR users who have signed in at least once appear. Sign in once as `hr.demo`. |
| `https://jenkins.blueportal.localhost` shows *502 Bad Gateway* | Jenkins is not running (it is in the `ci` profile): `docker compose --profile ci up -d`, wait for `(healthy)` (~2 min). |
| `docker compose up` says `JENKINS_OIDC_CLIENT_SECRET` must be set | Run `scripts\new-env.ps1` once (adds the Phase 6 settings), then retry. |
| Jenkins keeps restarting | `docker compose logs jenkins`: a line `SEVERE … ConfigurationAsCode` names the wrong setting in `jenkins/controller/casc/`; JCasC refuses to start with an invalid configuration. |
| Jenkins: "employee.demo is missing the Overall/Read permission" | Working as designed: the account has no Jenkins role. Assign `jenkins-developer` in Keycloak if it should have access. |
| Keycloak: "Invalid parameter: redirect_uri" when signing in to Jenkins | The `jenkins` client is missing or outdated: run `setup-jenkins-client.sh` ([upgrading](#upgrading-an-existing-installation)). |
| Cannot sign in to Jenkins at all (Keycloak broken) | Break-glass: <https://jenkins.blueportal.localhost/login> with `jenkins-recovery`, or `JENKINS_SECURITY_MODE=local` ([break-glass](#break-glass-emergency-administrator)). |
| Build stays "Waiting for next available executor" | The agent is offline: `docker compose --profile ci up -d jenkins-agent`; `docker compose logs jenkins-agent` must show `Connected`. Other jobs are refused by the agent by design. |
| Pipeline fails in **Validation** at "Target environment" | Start the stack first: `docker compose up -d`. |
| Pipeline fails in **Automated tests** | Open the build's **Tests** page for the failing test; nothing was deployed. |
| Pipeline fails in **Deploy/Health check** | It rolled back automatically; see the console output of the stage and `docker compose logs app`. |
| A push is not picked up | Polling runs every ~2 minutes: check the job's **Polling Log**. Was the commit pushed to `main` on GitHub? Jenkins polls the repository **that the last build checked out**. After changing `BLUEPORTAL_GIT_URL`, or if the last build failed before its checkout (e.g. no `Jenkinsfile` yet), start one build with **Build Now**; polling follows from then on. |

## Security notes

- **HTTPS everywhere a browser connects**: Caddy terminates TLS (1.2/1.3) for both hosts; HTTP only
  answers with a 308 redirect; HSTS (1 year) on both hosts; no `Server` header; HTTP/3 not exposed.
- **Minimal exposure**: only Caddy is published, and only on `127.0.0.1`. Django, Keycloak and MySQL
  are reachable solely on the private Docker network (MySQL optionally via `compose.db-port.yml`).
- **Cookies**: session and CSRF cookies are `Secure`, `HttpOnly`, `SameSite=Lax` and use the
  `__Host-` prefix (host-only, never set or sent over HTTP); Keycloak's cookies are Secure too.
- **Proxy trust**: Django trusts `X-Forwarded-Proto` (and the audit log `X-Forwarded-For`) only because
  Caddy overwrites those headers and is the only route to Django. `ALLOWED_HOSTS` is an explicit list.
  `SECURE_SSL_REDIRECT` is on as a second line of defence (the internal healthcheck is exempt, so no loops).
- **OIDC over TLS end to end**: the browser flow and Django's back channel (token, keys, userinfo)
  both use `https://sso.blueportal.localhost`, verified against the local CA, with a single issuer.
  Certificate verification is never disabled. Keycloak requires HTTPS for every request (`sslRequired=all`).
- **Multi-factor authentication (Phase 9)**:
  - Keycloak-native TOTP for every HR and administrator sign-in, with single-use recovery codes
  - enrolment forced at first sign-in, with no way to skip it
  - password grants cannot bypass it
  - brute-force protection covers codes
  - secrets and codes never leave Keycloak (the live scripts keep test secrets in memory only)
  - the master-realm administrator and the Jenkins break-glass account stay independent recovery paths
- **Redis (Phase 8)**:
  - private network only, no host port, no disk persistence, non-root
  - the default user is disabled; least-privilege ACL users per purpose (key prefix and command
    categories), with separate users for the app and the tests
  - caches only role-independent, non-sensitive values, read after the permission check
  - a Redis failure falls back to MySQL instead of failing
- **Content Security Policy (Phase 7)**: `default-src 'self'`, `script-src 'self'`, `style-src 'self'`
  (no `unsafe-inline` for scripts or styles), `object-src 'none'`, `frame-ancestors 'none'`,
  `base-uri 'self'`, `form-action` only BluePortal and Keycloak; plus a Permissions-Policy
  switching off camera, microphone, geolocation, payment and USB. Verified in a real browser:
  0 violations on 30 pages.
- **No secrets in logs**: Caddy redacts cookies and authorization headers and strips OIDC codes, ID
  tokens and session parameters from logged URLs and redirects; Gunicorn logs paths without query strings.
- **HR requests and documents (Phase 5)**: every rule enforced in a server-side service layer
  (`apps/tickets/services.py`, `apps/documents/services.py`); other people's requests and forbidden
  documents answer 404 and are audited; internal notes never reach employees; uploads validated by
  content and size, stored under random names in a private volume with no URL, downloaded only through
  an authorized view (`attachment`, `no-store`, sandboxing CSP); soft delete keeps an audit trail.
- **Jenkins (Phase 6)**:
  - **Exposure**: only through Caddy over HTTPS; no host port; the TCP agent port is disabled.
  - **Sign-in**: Keycloak OIDC with PKCE and full token validation, TLS verification on. A separate
    client with its own roles, so BluePortal and Jenkins permissions never mix. No access without a
    Jenkins role, and nothing for anonymous users.
  - **Break-glass account**: bcrypt hash, rate-limited.
  - **Secrets**: delivered as files in `/run/secrets`, so none appear in Jenkins' environment, its
    System Information page or any build. Nothing is in the `Jenkinsfile` or Git.
  - **Builds**: the controller has no Docker access. Only the dedicated agent has the Docker socket,
    and only the `blueportal-pipeline` job may run there.
  - **Deployment**: only of `main` and only of the tested image. It replaces only the app container,
    never removes volumes, and rolls back automatically.
  - **Plugins**: all 76 pinned and checked against Jenkins security advisories.
- **Unchanged from Phase 3**: PKCE, issuer/audience checks, employee mapping, exact role sync, RBAC,
  audited sensitive access, POST + CSRF logout, database least privilege, read-only original data.
- The local CA is for development/demonstration. A real deployment would use a public or
  organisational CA (Caddy obtains public certificates automatically for real domain names).

## Roadmap

| Phase | Scope | Status |
|---|---|---|
| **0** | Repository structure, README, `.gitignore`, `.env.example`, Docker Compose | ✅ Done |
| **1** | MySQL 8.4, import + validate `employees`, separate `blueportal` DB, restricted user | ✅ Done |
| **2** | Django app: HR dashboard, directory, profiles, departments, design system, tests | ✅ Done |
| **3** | Keycloak SSO (OIDC), roles, backend RBAC, salary access, audit foundation, administration | ✅ Done |
| **4** | HTTPS/TLS via Caddy, secure cookies, proxy hardening, reduced exposure | ✅ Done |
| **5** | HR ticketing and HR document repository, extended audit logging | ✅ Done |
| **6** | Jenkins CI/CD (checkout → validation → tests → build → deploy → health check), GitHub polling, Jenkins login via Keycloak | ✅ Done |
| **7** | Final hardening (Content Security Policy, Permissions-Policy, active-content PDF rejection), full verification, evidence, demo runbook, report and presentation outlines | ✅ Done |
| **8** | Redis cache (two-tier with MySQL fallback, least-privilege ACL, pipeline support) | ✅ Done |
| **9** | Role-based MFA in Keycloak (TOTP, recovery codes, forced enrolment, idempotent provisioning, rollback) | ✅ Done |

**Known limitations** (by decision, see [requirements checklist](docs/requirements-checklist.md#4-outstanding-items-not-implemented-by-decision)):
- no Active Directory (Keycloak only)
- no antivirus scanning of uploads
- no document versioning
- HR staff appear in the assignee list after their first sign-in
- local development CA and a single Docker host
- Redis is a single, non-replicated cache instance (by design: its loss costs speed, never data)

## Data source and licence

The sample employee data comes from [datacharmer/test_db](https://github.com/datacharmer/test_db)
(about 300,000 fictional employees, 2.8 million salary records), licensed
[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). The data is fabricated and does
not correspond to real people. It is **not** copied into this repository.
