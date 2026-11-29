# BluePortal: requirements and grading checklist

Status of every project requirement, with the evidence that supports it. "Evidence" points to
code, tests, live checks ([test-results.md](test-results.md)) or screenshots
([docs/screenshots/](screenshots)). Legend: ✅ implemented and verified · ⚠️ partly / with a stated
limitation · ❌ not implemented.

## 1. Original project requirements

| # | Requirement | Status | What was built | Evidence |
|---|---|---|---|---|
| R1 | Enterprise HR web portal | ✅ | Django 5.2 modular monolith: dashboard, directory, profiles, departments, HR requests, document repository, administration, audit log | screenshots `20`–`33`; 246 automated tests |
| R2 | Employee database browsing | ✅ | Original `employees` sample database (300,024 employees, 6 tables) in MySQL 8.4, read-only; search, filters, pagination, profiles with career timeline, department pages, statistics | `directory`, `departments`, `dashboard`, `hr` tests; screenshots `20`–`23`; checksum validation |
| R3 | Single sign-on | ✅ | Keycloak 26.8.2, OpenID Connect authorization code + PKCE; one sign-in for BluePortal **and** Jenkins; single sign-out | `accounts` tests (72); live checks 62 + 38; screenshots `01`, `02` |
| R3a | Active Directory | ❌ | **Not integrated.** Accounts live in Keycloak. Keycloak could federate AD/LDAP (User Federation) in a real deployment; not built or tested | stated in README and runbook |
| R4 | Role-based access | ✅ | Roles Employee, HR, Administrator from Keycloak; mapped to Django permissions; enforced on the server for every page and object; salary data HR-only, own salary for employees; Administrator has no HR data | tests in every module; live checks per role; screenshots `11`, `15`, `32`, `33` |
| R5 | SSL/TLS encryption | ✅ | Caddy reverse proxy, TLS 1.2/1.3, local CA, HTTP → HTTPS 308, HSTS, Secure `__Host-` cookies; only Caddy published (127.0.0.1); OIDC back channel over verified TLS | `core` HTTPS tests; live transport checks; screenshot `51` |
| R6 | GitHub integration | ✅ | Repository `Hairsalan/team-blue`; Jenkins polls `main` and builds the repository's `Jenkinsfile`; optional read-only token support | build #9 from GitHub commit `1d1dba2`; polling log; screenshot `42` |
| R7 | Jenkins integrated with GitHub | ✅ | Pipeline: Checkout → Validation → Automated tests → Build → Deploy → Health check; failing tests block deployment; automatic rollback | builds #4–#9 (test-results §5); screenshots `41`–`46` |
| R8 | Jenkins integrated with SSO | ✅ | Keycloak client `jenkins` (oic-auth plugin), client roles → Jenkins matrix permissions; break-glass local administrator | live Jenkins checks (38); screenshots `40`, `47`–`49` |
| R9 | Additional enterprise features | ✅ | HR ticketing (assignment, status workflow, internal notes, history); HR document repository (visibility, validation, private storage, soft delete); audit logging; administration area | `tickets`, `documents`, `administration` tests; live workflows (59); screenshots `12`–`14`, `24`–`31` |
| R10 | Layered security | ✅ | See section 2 | test-results §4 |

## 2. Security layers (defence in depth)

| Layer | Control | Evidence |
|---|---|---|
| Network | Only Caddy published, on 127.0.0.1; app, Keycloak, Jenkins, MySQL on the private Docker network | live port checks |
| Transport | TLS everywhere a browser connects; HSTS; verified TLS for the OIDC back channel and Jenkins → Keycloak | live checks |
| Identity | Keycloak: PKCE, brute-force protection, password policy, HTTPS required; tokens fully validated | `accounts` tests |
| Application | Login required by default; RBAC per view and per object (403/404); POST + CSRF for every change | tests in all modules |
| Browser | Strict CSP (no `unsafe-inline`), Permissions-Policy, X-Frame-Options DENY, nosniff, Referrer-Policy, COOP | `test_hardening.py`; browser run with 0 violations |
| Data | `employees` read-only in 3 layers; one MySQL user per purpose; isolated test databases | database validation |
| Files | Type checked by content; macros, active-content PDFs, oversized files refused; random names; no URL to storage; sandboxed downloads | `documents` tests; live workflows |
| Accountability | Append-only audit log; sensitive data not shown if auditing fails; no contents or secrets in logs | `audit`/`administration` tests |
| Secrets | `.env` git-ignored; placeholders in the realm file; Jenkins secrets as files; secret scan before commits | Jenkins checks |
| CI/CD | Controller without Docker; agent limited to one job; developers cannot change jobs; deploys only tested images from `main`; never removes volumes | Jenkins checks; builds #4–#9 |

## 3. Grading rubric (33 points)

| Category | Points | What supports it | Ready? |
|---|---:|---|---|
| **Features and code** | 15 | R1–R10 above; 10 Django modules with a service layer; configuration as code for Keycloak, Jenkins and Docker Compose; 246 automated tests + 159 live checks; documented code and architecture | ✅ |
| **Live demonstration** | 12 | [demo-runbook.md](demo-runbook.md): 5 acts (~12 min) covering HTTPS + SSO, database browsing + RBAC, ticketing, documents, CI/CD from commit to deployment; preparation checklist; fallback screenshots | ✅ (rehearse once with the runbook) |
| **Project report** | 3 | [final-report-outline.md](final-report-outline.md) with sources for every chapter (README, architecture, database, test results) | ⚠️ outline ready; prose to be written by the team |
| **Project presentation** | 3 | [final-presentation-outline.md](final-presentation-outline.md): 10–15 minutes, two presenters, slide-by-slide | ⚠️ outline ready; slides to be built and rehearsed |

## 4. Outstanding items (not implemented, by decision)

| Item | Why not now | Mitigation in place |
|---|---|---|
| Active Directory integration | No AD available; out of scope | Keycloak is the identity provider; federation documented as a future step |
| Antivirus scanning of uploads | ClamAV needs ~1 GB+ RAM, online signature updates and another service; disproportionate for a local demo | content-type checks, macro and active-content rejection, size limits, attachment-only sandboxed downloads, HR-only upload |
| Document versioning (replace file, keep history) | New feature with data-model changes | soft delete + restore; audit trail of every change |
| HR assignee list before first sign-in | Accounts are created at first sign-in (just-in-time); listing Keycloak users would need an admin service account | explained under the Assignee field; HR staff appear after one sign-in |
| Public certificates, production hosting | Local development environment | Caddy obtains public certificates automatically for real domain names |
| GitHub branch protection | GitHub repository setting, owner's decision | documented: whoever can push to `main` controls the deploy agent |
| Phase 7 commit on GitHub | Not pushed (by instruction) | committed locally; push when the team decides |
