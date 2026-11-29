# BluePortal: final project report (outline)

An outline for the written report, chapter by chapter: what to write, and where the facts
already are. Suggested length: 15–25 pages plus appendices. All numbers are from the verified
results in [test-results.md](test-results.md). Write the prose in your own words; this outline
lists the content, it is not the report.

---

## 1. Project overview (1 page)

- **Problem**: HR data (employee records, salaries) is sensitive; an HR portal needs convenient
  access for employees and HR staff, and strong protection of who can see what.
- **Solution**: BluePortal, a secure enterprise HR portal with:
  - single sign-on
  - role-based access
  - encrypted transport
  - HR request handling
  - a document repository
  - an audit trail
  - automated CI/CD
- **Team, course and repository** (`github.com/Hairsalan/team-blue`).
- **Key results**: 246 automated tests, 159 live end-to-end checks, original data verified unchanged.

## 2. Requirements and methodology (2 pages)

- **Requirements**: R1–R10 from [requirements-checklist.md](requirements-checklist.md), each with
  its status (state clearly: Keycloak OIDC yes, **Active Directory no**).
- **Grading rubric** and how the work maps to it (checklist §3).
- **Methodology**: incremental delivery in phases 0–7, each phase implemented, tested and
  documented before the next. Table: phase → scope → tests at the end of the phase
  (104 → 180 → 197 → 230 → 238 → 246; see README *Roadmap* and git history).
- **Working practices**:
  - version control with one commit per phase
  - configuration as code
  - secrets kept out of Git
  - verification scripts
  - every security claim backed by a test

## 3. Architecture and design patterns (3–4 pages)

- **Architectural style**: modular monolith (one Django application, ten modules with clear
  boundaries) and why it was chosen over microservices (team size, scope; see
  `docs/architecture.md` §1).
- **Components** (Diagram 1): Caddy, Django/gunicorn, Keycloak, MySQL, Jenkins controller and
  agent, GitHub.
- **Design patterns used** (with the file to cite):

| Pattern | Where |
|---|---|
| Reverse proxy / TLS termination | `caddy/Caddyfile` |
| Service layer (business rules, permissions, history and audit in one transaction) | `apps/tickets/services.py`, `apps/documents/services.py` |
| Database router (two databases, one read-only) | `blueportal/db_routers.py` |
| Selector / query objects for read models | `apps/hr/selectors.py` |
| Read-only model guard (unmanaged models over a legacy schema) | `apps/hr/readonly.py`, `apps/hr/models.py` |
| Middleware chain (login required, session refresh, security headers) | `blueportal/settings.py` `MIDDLEWARE`, `apps/core/middleware.py` |
| Role → permission mapping (RBAC via Django groups) | `apps/accounts/roles.py` |
| Append-only audit log; fail closed (no audit, no sensitive data) | `apps/audit/` |
| Soft delete | `apps/documents/models.py` |
| Configuration as code / infrastructure as code | `docker-compose.yml`, `keycloak/realm/`, `jenkins/controller/casc/` |
| Pipeline as code | `Jenkinsfile`, `scripts/ci/` |

- **Technology choices and versions**: README *Technology stack*; architecture §4.5.

**Diagram 1: deployment / component view**

```mermaid
flowchart LR
  B[Browser] -- HTTPS 443 --> C[Caddy<br/>TLS, local CA]
  C --> A[BluePortal<br/>Django + gunicorn]
  C --> K[Keycloak<br/>OIDC]
  C --> J[Jenkins controller<br/>0 executors]
  A -- OIDC back channel, HTTPS --> C
  J -- OIDC, HTTPS --> C
  A --> M[(MySQL 8.4<br/>employees RO · blueportal · keycloak)]
  K --> M
  J -- WebSocket --> G[Jenkins agent]
  G -- Docker socket --> D[Docker engine]
  J -- polls --> H[GitHub main]
```

## 4. Database design (2–3 pages)

- **The original `employees` schema**: six tables, row counts, keys, views. Use the table in
  `docs/database.md` §2. Why it stays unchanged: checksum validation, no added indexes.
- **Separation**:
  - `employees` (read-only to the app)
  - `blueportal` (application tables)
  - `keycloak` (identity)
  - one MySQL user per purpose, plus an isolated test user (§3 of database.md)
- **Read-only in three layers**: privileges, read-only session, model guard (database.md §6a).
- **Application tables** (Diagram 2): `tickets_ticket`, `tickets_ticketcomment`, `tickets_ticketevent`,
  `documents_document`, `audit_auditevent`, `accounts_userprofile`, Django auth tables.
- **Performance**: buffer pool sizing, bounded query counts, cached statistics (database.md §7).
- **Backups**: `blueportal` database plus the `document_data` volume together.

**Diagram 2: application data model (simplified)**

```mermaid
erDiagram
  USER ||--o| USERPROFILE : has
  USER ||--o{ TICKET : requests
  USER |o--o{ TICKET : "is assigned"
  TICKET ||--o{ TICKETCOMMENT : has
  TICKET ||--o{ TICKETEVENT : "history of"
  USER ||--o{ DOCUMENT : uploads
  USER |o--o{ AUDITEVENT : "acts in"
  USERPROFILE }o..|| EMPLOYEES_EMPLOYEE : "employee_number (no FK, other database)"
  TICKET }o..|| EMPLOYEES_EMPLOYEE : "requester_emp_no snapshot"
```

## 5. Security and authentication (3–4 pages)

- **Authentication**: Keycloak realm `blueportal`, OIDC authorization code + PKCE (Diagram 3);
  token validation; employee-number mapping; exact role sync at every sign-in; session
  timeout and single sign-out.
- **Authorization**: the permission matrix (README *Roles and permissions*); server-side
  enforcement; 403 vs 404 (existence not revealed); Administrator ≠ HR.
- **Transport and headers**: TLS via Caddy, HSTS, secure cookies; the Phase 7 Content Security
  Policy without `unsafe-inline` (how inline styles were removed) and Permissions-Policy.
- **Files**: upload validation, active-content PDF rejection, private storage, sandboxed downloads.
- **Audit and accountability**: what is logged, what is never logged.
- **Secrets management**: `.env`, Compose secrets, realm placeholders, secret scans.
- **CI/CD security**: Jenkins SSO with separate client roles; controller vs agent and the Docker
  socket trade-off; job restriction; deployment safety rules.
- **Defence in depth table**: requirements-checklist §2.

**Diagram 3: sign-in sequence**

```mermaid
sequenceDiagram
  actor U as User
  participant B as BluePortal
  participant K as Keycloak
  U->>B: open page (HTTPS)
  B-->>U: redirect to Keycloak (state, nonce, PKCE challenge)
  U->>K: username + password (HTTPS)
  K-->>U: redirect to /oidc/callback/ with one-time code
  U->>B: code
  B->>K: code + PKCE verifier + client secret (back channel, verified TLS)
  K-->>B: ID token + access token (signed)
  B->>B: verify signature, issuer, audience, nonce; map employee number; sync roles; audit
  B-->>U: session cookie (__Host-, Secure, HttpOnly) and the page
```

## 6. Implemented enterprise features (3 pages)

One subsection each, with a screenshot:
- dashboard and statistics (`20`)
- employee directory and profiles (`21`, `22`, `10`, `11`)
- departments (`23`)
- HR ticketing: lifecycle diagram, internal notes, history (`12`, `24`, `25`)
- document repository: visibility, validation, soft delete (`14`, `26`, `27`)
- administration and audit log (`30`, `31`)
- CI/CD pipeline (`41`–`46`)

## 7. Use cases and diagrams (2 pages)

**Diagram 4: use cases by actor**

```mermaid
flowchart LR
  E((Employee)) --> U1[Sign in with SSO]
  E --> U2[View own profile and salary]
  E --> U3[Browse directory and departments]
  E --> U4[Submit and follow HR requests]
  E --> U5[Download shared documents]
  H((HR)) --> U1
  H --> U6[View any employee incl. salary]
  H --> U7[Manage HR requests: assign, respond, internal notes, resolve]
  H --> U8[Upload and manage documents]
  H --> U9[Start CI/CD builds in Jenkins]
  A((Administrator)) --> U1
  A --> U10[Manage user access]
  A --> U11[Read the audit log]
  A --> U12[Administer Jenkins]
  D((Developer)) --> U13[Push to GitHub main] --> U14[Pipeline tests and deploys]
```

Further diagrams to include (sources already in the repo):
- the ticket lifecycle (`docs/architecture.md` §4.8)
- the document upload/download path (§4.8)
- the pipeline stages (Diagram 5)

**Diagram 5: CI/CD pipeline**

```mermaid
flowchart LR
  P[Push to GitHub main] --> Q[Jenkins polls ~2 min] --> C1[Checkout] --> C2[Validation] --> C3[Automated tests<br/>isolated test DBs]
  C3 -- fail --> X[Stop: nothing deployed]
  C3 -- pass --> C4[Build<br/>same image ID as tested] --> C5[Deploy<br/>app service only] --> C6[Health check<br/>HTTPS via Caddy]
  C6 -- fail --> R[Automatic rollback]
  C6 -- pass --> OK[Live]
```

## 8. Testing results (2 pages)

- **Strategy**:
  - automated tests in isolated databases (unit, integration, security rules)
  - live end-to-end checks against the real HTTPS stack with real Keycloak sign-ins
  - database checksum validation
  - pipeline scenarios
  - a browser CSP check
- **Results table**: test-results §1, plus screenshots `50`–`54`.
- **Pipeline scenarios**: success, failing test blocked, rollback (test-results §5).
- **Defects found by the tests during development and how they were fixed** (examples: the job
  restriction matched no pipeline step; reproducible image IDs; HTTPS cookie host in tests;
  secrets in proxy logs). The git history and earlier phase reports describe them.

## 9. Limitations and future enhancements (1 page)

Use requirements-checklist §4 verbatim as the base:
- no Active Directory
- no antivirus scanning
- no document versioning
- just-in-time accounts (assignee list)
- local CA and single host

Future work:
- AD/LDAP federation in Keycloak
- ClamAV scanning
- document versions
- Keycloak admin API sync of HR staff
- production hosting with public certificates and a GitHub webhook
- branch protection and code review gates
- monitoring/metrics
- database backups on a schedule

## 10. Conclusion (½ page)

What was achieved against the requirements; lessons learned (incremental phases, security tests
as executable specifications, configuration as code).

## References

- Django 5.2 documentation: https://docs.djangoproject.com/en/5.2/
- Keycloak 26 documentation: https://www.keycloak.org/documentation
- OpenID Connect Core 1.0: https://openid.net/specs/openid-connect-core-1_0.html
- RFC 7636, Proof Key for Code Exchange (PKCE): https://www.rfc-editor.org/rfc/rfc7636
- RFC 6797, HTTP Strict Transport Security: https://www.rfc-editor.org/rfc/rfc6797
- W3C Content Security Policy Level 3: https://www.w3.org/TR/CSP3/
- OWASP Top 10: https://owasp.org/www-project-top-ten/
- OWASP Application Security Verification Standard: https://owasp.org/www-project-application-security-verification-standard/
- MySQL 8.4 Reference Manual: https://dev.mysql.com/doc/refman/8.4/en/
- datacharmer/test_db (sample data, CC BY-SA 3.0): https://github.com/datacharmer/test_db
- Caddy documentation: https://caddyserver.com/docs/
- Docker Compose documentation: https://docs.docker.com/compose/
- Jenkins documentation (Pipeline, Configuration as Code): https://www.jenkins.io/doc/
- Jenkins OpenID Connect Authentication plugin (oic-auth): https://plugins.jenkins.io/oic-auth/
- mozilla-django-oidc: https://mozilla-django-oidc.readthedocs.io/

## Appendices

- **A.** Installation and start-up (README *First-time setup*)
- **B.** Demo runbook (`docs/demo-runbook.md`)
- **C.** Full test evidence (`docs/evidence/`) and screenshots (`docs/screenshots/`)
- **D.** Permission matrix
