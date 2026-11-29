# BluePortal

**BluePortal** is a secure enterprise HR management portal, built by Team Blue for a
university enterprise systems project. It is designed as a **modular monolith**:
one Django application made of clearly separated modules, backed by MySQL, secured
with Keycloak single sign-on, served over HTTPS by Caddy, and built and deployed by Jenkins.

> **Current status: Phase 5 complete.** Employees submit and follow **HR requests**; HR triages,
> assigns, responds (with internal notes) and resolves them. HR publishes **documents** (PDF/DOCX)
> to all employees or HR only; every download is authorized by Django and audited. Everything runs
> over HTTPS (<https://blueportal.localhost>) with Keycloak single sign-on. 230 automated tests,
> 60 live sign-in/HTTPS checks and 59 live workflow checks pass. (BluePortal does **not** use
> Active Directory; the demo users live in Keycloak.)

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
9. [Roles and permissions](#roles-and-permissions)
10. [URLs](#urls)
11. [Keycloak administration](#keycloak-administration)
12. [Everyday commands](#everyday-commands)
13. [Automated tests](#automated-tests)
14. [Upgrading an existing Phase 3 installation](#upgrading-an-existing-phase-3-installation)
15. [Resetting (destructive)](#resetting-destructive)
16. [Troubleshooting](#troubleshooting)
17. [Security notes](#security-notes)
18. [Roadmap](#roadmap)
19. [Data source and licence](#data-source-and-licence)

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
| 12 | Jenkins CI/CD pipeline: automated testing, building, deployment | 6 | Planned (test suite and Docker builds ready) |
| 13 | Jenkins authentication through Keycloak SSO (target, if practical) | 6 | Planned |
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
| Caching | Django's built-in database cache (no Redis) |
| Document files | Private Docker volume `document_data` (metadata in MySQL `blueportal`) |
| Containers | **Docker Compose** |
| CI/CD | **Jenkins LTS** (Phase 7) |

Deliberately **not** used: Kafka, Redis, Camunda, microservices, Kubernetes (documented as future
extensions in [docs/architecture.md](docs/architecture.md#future-extensions)).

## Architecture overview

```
            https://blueportal.localhost          https://sso.blueportal.localhost
 Browser ─────────────┐                     ┌──────────────────┘
  (TLS, port 443;     ▼                     ▼
   port 80 → 308)  ┌───────────────────────────────┐   the only service published on the host
                   │ Caddy (local CA certificates) │   (127.0.0.1:80 and :443)
                   └──────┬──────────────────┬─────┘
          private Docker  │ app:8000         │ keycloak:8080
          network         ▼                  ▼
                   BluePortal (Django) ──HTTPS via Caddy──► Keycloak (back channel: token, keys, userinfo,
                          │                                  │       verified against the local CA)
                          ▼                                  ▼
                   MySQL 8.4: employees (READ-ONLY) · blueportal · keycloak     (not published)
```

Details: [docs/architecture.md](docs/architecture.md) (HTTPS, authentication and authorization
architecture, modules) and [docs/database.md](docs/database.md).

## Repository layout

```
team-blue/
├── README.md                    ← you are here
├── docker-compose.yml           ← caddy, caddy-ca-export, mysql, keycloak, app, tests
├── compose.db-port.yml          ← OPTIONAL: publish MySQL on 127.0.0.1 for a database GUI
├── .env.example                 ← configuration template (copy to .env)
├── caddy/Caddyfile              ← HTTPS reverse proxy configuration
├── certs/                       ← (generated, git-ignored) PUBLIC root certificate of the local CA
├── docs/                        ← architecture.md, database.md
├── keycloak/                    ← Keycloak image and version-controlled realm
├── scripts/
│   ├── new-env.ps1              ← creates/updates .env with random secrets
│   ├── certs/trust-local-ca.ps1 ← trust / untrust the local CA for your Windows user
│   ├── keycloak/apply-https-settings.sh ← update a realm imported before Phase 4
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

| Username | Person in the employees database | Roles | What it demonstrates |
|---|---|---|---|
| `employee.demo` | Georgi Facello, #10001, Senior Engineer, Development | Employee | Own salary only; directory; no administration |
| `hr.demo` | Karsten Sigstam, #110228, Manager, Human Resources | Employee + HR | All salaries and personal details; HR dashboard |
| `admin.demo` | Lucien Rosenbaum, #10046, Senior Staff, Research | Administrator | Administration and audit log; **no** salary access |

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
| Stop (keeps all data) | `docker compose stop` |

## Automated tests

```powershell
docker compose run --rm tests              # 230 tests, about 15 seconds
python .\scripts\sso\verify-sso.py         # 60 live sign-in and HTTPS checks
python .\scripts\sso\verify-workflows.py   # 59 live HR-request and document checks
```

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

## Upgrading an existing Phase 3 installation

Keycloak keeps its realm in its database, so a realm imported before Phase 4 still allows the old
`http://localhost:8000` URLs. After `docker compose up -d --build`, run once:

```powershell
docker compose exec keycloak bash /opt/blueportal/keycloak-scripts/apply-https-settings.sh
```

It switches the client to HTTPS-only redirect/logout URLs and the realm to "HTTPS required for all
requests". Then trust the local certificate (above). Your `.env` gains `BLUEPORTAL_HOST` and
`KEYCLOAK_HOST` via `new-env.ps1`; `APP_HOST_PORT` and `KEYCLOAK_HOST_PORT` are no longer used.

## Resetting (destructive)

> ⚠️ `docker compose down -v` **deletes ALL data volumes** (databases, uploaded HR documents
> **and** the local CA). Back up `document_data` first (see Everyday commands).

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
| Keycloak page: "Invalid parameter: redirect_uri" | The realm still has pre-Phase 4 URLs: run `apply-https-settings.sh` ([upgrading](#upgrading-an-existing-phase-3-installation)). |
| Keycloak page: "HTTPS required" | You reached Keycloak without TLS (e.g. directly on the internal network). Always use `https://sso.blueportal.localhost`. |
| App not starting, `caddy-ca-export` failed | `docker compose logs caddy caddy-ca-export`; the export waits for Caddy's CA, then the app starts. |
| Sign-in loops back to the sign-in page | Use `https://blueportal.localhost` (cookies are HTTPS-only and host-bound); clear site data if you used older URLs. |
| "Your account is linked to an employee number that does not exist" | Fix the account's `Employee number` in Keycloak; run `verify_identity_mappings`. |
| 403 "You don't have access to this page" | Working as designed for your role. |
| A request or document "can't be found" (404) | You are not allowed to see it (another employee's request, an HR-only or removed document). Existence is deliberately not revealed. |
| Upload refused: "Only PDF and DOCX files…" / "not a valid PDF/DOCX" / "macros are not allowed" | The file's real content is checked; save it as a normal PDF or a macro-free DOCX. |
| Upload refused: "the maximum is 10.0 MB" (or the browser shows *413*) | Larger than `DOCUMENT_MAX_UPLOAD_MB` (Django) or 25 MB (Caddy). Compress the file or raise the limit in `.env` and run `docker compose up -d app`. |
| Nobody can be chosen in "Assignee" | Only HR users who have signed in at least once appear. Sign in once as `hr.demo`. |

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
- **No secrets in logs**: Caddy redacts cookies and authorization headers and strips OIDC codes, ID
  tokens and session parameters from logged URLs and redirects; Gunicorn logs paths without query strings.
- **HR requests and documents (Phase 5)**: every rule enforced in a server-side service layer
  (`apps/tickets/services.py`, `apps/documents/services.py`); other people's requests and forbidden
  documents answer 404 and are audited; internal notes never reach employees; uploads validated by
  content and size, stored under random names in a private volume with no URL, downloaded only through
  an authorized view (`attachment`, `no-store`, sandboxing CSP); soft delete keeps an audit trail.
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
| 6 | Jenkins CI/CD (test → build → deploy), Jenkins login via Keycloak (if practical) | Next |
| 7 | Hardening (e.g. Content Security Policy, malware scanning of uploads), documentation, demo script | Planned |

## Data source and licence

The sample employee data comes from [datacharmer/test_db](https://github.com/datacharmer/test_db)
(about 300,000 fictional employees, 2.8 million salary records), licensed
[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). The data is fabricated and does
not correspond to real people. It is **not** copied into this repository.
