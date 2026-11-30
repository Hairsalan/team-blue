# BluePortal: test results and security verification

Results of the final verification run (Phase 7), executed on the development machine (Windows 10,
Docker Desktop, engine 29.7.2) against the running stack. Every number below comes from captured
output in [`docs/evidence/`](evidence) and the screenshots in [`docs/screenshots/`](screenshots).
The run date is in each evidence file's first line.

## Latest run: Phase 9 (multi-factor authentication)

Same machine and stack, after Phase 8 (Redis) and Phase 9 (MFA). The tables in sections 1–6
below are the Phase 7 baseline and are kept unchanged.

| Suite | Command | Result | Evidence |
|---|---|---|---|
| Automated test suite | `docker compose run --rm tests` | **267 / 267 passed** (246 + 17 Redis + 4 MFA) | [automated-tests-phase9.txt](evidence/automated-tests-phase9.txt) |
| Live MFA checks (temporary users, fresh sessions) | `python scripts\sso\verify-mfa.py` | **44 / 44 passed** | [live-mfa.txt](evidence/live-mfa.txt) |
| Live sign-in and HTTPS (incl. 3 MFA checks) | `python scripts\sso\verify-sso.py --temporary-demo-enrolment` | **65 / 65 passed** | [live-sso-https-phase9.txt](evidence/live-sso-https-phase9.txt) |
| Live HR-request and document workflows | `python scripts\sso\verify-workflows.py --temporary-demo-enrolment` | **59 / 59 passed** | [live-workflows-phase9.txt](evidence/live-workflows-phase9.txt) |
| Live Jenkins checks (SSO with MFA, break-glass) | `python scripts\jenkins\verify-jenkins.py --temporary-demo-enrolment` | **38 / 38 passed** | [live-jenkins-phase9.txt](evidence/live-jenkins-phase9.txt) |
| Redis connectivity and fallback | Redis stopped and started during a session | `cache --check` OK; every page 200 while stopped; reachable again | [redis-fallback-phase9.txt](evidence/redis-fallback-phase9.txt) |
| Original `employees` database and account isolation | `verify-*.sh` | **PASS** (CRC OK, counts OK; 3/3 isolation); `test_db` 0 changed files | [database-validation-phase9.txt](evidence/database-validation-phase9.txt) |
| MFA rollback | `setup-mfa.sh --disable`, then `setup-mfa.sh` | disabled: `hr.demo` (not enrolled) signs in with password only; re-enabled: setup forced again; credentials untouched | run during Phase 9 |

**How the demo accounts were tested.**
- `--temporary-demo-enrolment` enrolled `hr.demo` and `admin.demo` with secrets held only in the
  scripts' memory, and deleted exactly those credentials at exit. Afterwards both accounts had only
  their password again, checked through the Keycloak admin API.
- The real enrolment with a phone is left to the account owners (README *Enrolling the demo accounts*).
- No OTP secret or recovery code appears in any evidence file or log.

**MFA behaviour verified live** (details in [authentication.md](authentication.md#9-what-verify-mfapy-checks-44)):
- forced enrolment that cannot be skipped; wrong codes refused, valid codes accepted
- recovery codes single-use, and regeneration invalidates old codes
- role changes: employee → HR requires MFA; admin + HR keeps MFA
- the password grant cannot bypass MFA
- one SSO session for BluePortal and Jenkins without a second prompt
- permissions unchanged
- `kcadmin` (master realm) and the Jenkins break-glass account unaffected

## 1. Summary

| Suite | Command | Result | Evidence |
|---|---|---|---|
| Automated test suite (Django) | `docker compose run --rm tests` | **246 / 246 passed** (0 failures, 0 errors, 0 skipped) | [automated-tests.txt](evidence/automated-tests.txt), [screenshot](screenshots/50-automated-tests.png) |
| Live sign-in and HTTPS checks | `python scripts\sso\verify-sso.py` | **62 / 62 passed** | [live-sso-https.txt](evidence/live-sso-https.txt), [screenshot](screenshots/51-live-sso-https.png) |
| Live HR-request and document workflows | `python scripts\sso\verify-workflows.py` | **59 / 59 passed** | [live-workflows.txt](evidence/live-workflows.txt), [screenshot](screenshots/52-live-workflows.png) |
| Live Jenkins checks | `python scripts\jenkins\verify-jenkins.py` | **38 / 38 passed** | [live-jenkins.txt](evidence/live-jenkins.txt), [screenshot](screenshots/53-live-jenkins.png) |
| Original `employees` database | `verify-employees.sh` (row counts + official SHA-2 checksums) | **PASS**, CRC OK, counts OK | [database-validation.txt](evidence/database-validation.txt), [screenshot](screenshots/54-database-validation.png) |
| Database account isolation | `verify-app-database.sh`, `verify-test-database-user.sh`, `verify-keycloak-database-user.sh` | **PASS** (3/3) | same file |
| Original `test_db` clone | `git -C ../test_db status --porcelain` | **0 changed files** | same file |
| Browser check of the strict CSP | headless Microsoft Edge, 30 pages (BluePortal + Jenkins) | **0 CSP violations**; 27/27 chart bars rendered | section 4 |
| CI/CD pipeline (Jenkins) | builds from GitHub `main` | build #9 (commit `1d1dba2`, from GitHub) **SUCCESS**; failure, blocking and rollback scenarios verified (section 5) | [screenshots 40–49](screenshots) |

Test counts grew with each phase: 104 (Phase 2), 180 (Phase 3), 197 (Phase 4), 230 (Phase 5),
238 (Phase 6), 246 (Phase 7).

## 2. Automated test suite (246 tests)

Run in an isolated container as the MySQL user `blueportal_test`, which can only use the
throw-away databases `test_blueportal` and `test_blueportal_employees` (MySQL refuses it everything
else, see `verify-test-database-user.sh`). The test runner also refuses to start with the
production settings or with a database name or user that could reach real data.

| Module | Tests | What is covered |
|---|---:|---|
| `accounts` | 72 | OIDC sign-in (PKCE, state, nonce, issuer/audience, wrong client, expired tokens), role mapping and exact role sync, employee-number mapping, session hint, logout (POST + CSRF), realm file (both Keycloak clients) |
| `hr` | 54 | read-only guards on the `employees` models, test-database isolation (the test user cannot read real data), profiles and timelines, directory selectors and filters, bounded query counts |
| `core` | 39 | HTTPS hardening (redirects, HSTS, `__Host-` Secure cookies, CSRF origin), CSP and Permissions-Policy, CSP-compatible templates, JUnit report, build label, navigation |
| `directory` | 22 | search, filters, pagination, profiles, salary visibility per role |
| `documents` | 18 | upload validation (type by content, macros, size, path traversal, active-content PDFs), visibility, authorized downloads, soft delete, audit |
| `tickets` | 17 | own-ticket isolation, HR management, internal notes, assignment, history, audit, role boundaries |
| `administration` | 9 | enable/disable access (POST + CSRF, not on oneself), live permission matrix, user list with mappings, audit log page and filter, append-only audit events |
| `departments` | 8 | department list and detail |
| `dashboard` | 7 | statistics and charts, caching and cache warm-up, bounded query count, never salary data |

## 3. Live end-to-end checks against the running stack

These scripts behave like a browser over real HTTPS (certificates verified against the local CA)
and sign in through the real Keycloak login form with the three demo accounts.

**Sign-in and HTTPS (62):**
- **Transport**: certificates for both hosts, HTTP → HTTPS redirects, HSTS, **Content-Security-Policy
  and Permissions-Policy (new in Phase 7)**, HTTPS issuer and endpoints, internal ports closed.
- **Wrong password**: refused, and no session is created.
- **Per role**:
  - PKCE and HTTPS callback
  - cookie flags (`__Host-`, Secure, HttpOnly, never sent over HTTP)
  - salary visibility: the employee sees only their own, HR sees all, the Administrator sees none
  - administration access refused for non-admins
  - single sign-out from BluePortal and Keycloak

**Workflows (59):**
- **HR request**: the employee submits it. HR assigns, prioritises, replies and adds an internal
  note. The employee sees the reply but never the internal note, follows up, and HR resolves it.
- **Documents**: HR uploads a general PDF and an HR-only DOCX, and an `.exe` is rejected. The
  employee downloads only the general document, byte-identical to the upload. The Administrator is
  refused, removal stops downloads, and guessed storage URLs return 404.
- **Audit**: the Administrator sees every ticket and document event, never message text.

**Jenkins (38):**
- **Transport and exposure**: HTTPS, HSTS, closed ports 8080/50000.
- **Anonymous**: refused.
- **Break-glass account**: sign-in works, a wrong password is refused, Secure + HttpOnly cookie.
- **Keycloak SSO with PKCE**:
  - `admin.demo` is administrator
  - `hr.demo` can build but not configure, administer or use the script console
  - `employee.demo` is refused
- **Agent and job**: agent connected, controller with 0 executors, job from `Jenkinsfile` on
  `main` with polling, agent restricted to the job.
- **Secrets**: none on the System Information page.
- **Sign-out**: single sign-out.

## 4. Security verification (Phase 7 review)

| Area | Verified | How |
|---|---|---|
| Authentication | Keycloak OIDC, authorization-code flow + PKCE S256, signed ID tokens (issuer, audience, expiry, nonce) | `accounts` tests; live checks |
| Authorization | Backend RBAC on every view; 403/404 for forbidden pages and objects; Administrator has no salary, ticket or document access without HR | tests in every module; live checks for all 3 roles |
| HTTPS | Only Caddy published (127.0.0.1:80/443); TLS 1.2/1.3; HTTP → 308; HSTS | live checks; `docker ps` |
| Security headers | `Content-Security-Policy` without `unsafe-inline` (scripts and styles), `frame-ancestors 'none'`, `object-src 'none'`; `Permissions-Policy`; `X-Frame-Options: DENY`; `nosniff`; `Referrer-Policy: same-origin`; COOP | `test_hardening.py`; live check; browser run below |
| CSP in a real browser | 20 BluePortal pages (all roles, every main screen) and 10 Jenkins pages opened in headless Edge: **0 CSP violations** in the browser log; all 27 dashboard chart bars rendered (sizes now set by script, not inline styles) | Phase 7 screenshot run |
| File uploads | Type checked by content; DOCX macros, zip bombs and oversized files refused; **PDFs with JavaScript, launch actions or embedded files refused (Phase 7)**; random storage names; no URL to storage; downloads as attachment with a sandbox CSP | `documents` tests; live workflow checks |
| Database | `employees` read-only in 3 layers (privileges, read-only session, model guard); separate users per purpose; checksums unchanged | database validation |
| Secrets | `.env` git-ignored; Jenkins secrets as Compose secret files; no secret on Jenkins' System Information page; secret scan of every committed file before each commit | Jenkins checks; secret scan |
| Jenkins | No Docker access on the controller; Docker socket only on the agent, restricted to one job; developers cannot configure jobs or replay; deploy only of `main` and only of the tested image; app service only; never `down` | Jenkins checks; pipeline runs below |
| Audit | Sign-ins, sensitive-data views, access changes, ticket and document actions; contents and message text never logged; data is not shown if auditing fails | tests; live workflow checks |

## 5. CI/CD pipeline evidence (Jenkins)

| Build | Trigger | Scenario | Outcome |
|---|---|---|---|
| #4 | SCM change (polling) | normal change | **SUCCESS**: tests 238/238, release image identical to tested image, only `app` replaced, HTTPS health check passed |
| #5 | SCM change | a deliberately failing test | **FAILURE at Automated tests**; Build/Deploy/Health check **skipped**; live application unchanged ([screenshot](screenshots/46-jenkins-failed-tests-blocked-deploy.png)) |
| #7 | SCM change | visible footer change | **SUCCESS**; change live, footer showed `build Jenkins #7 (138bd07dce9d)` |
| #8 | SCM change | release passes tests but cannot start | deployed, container `unhealthy` → **automatic rollback** to #7's image within 20 s |
| #9 | Build Now, **from GitHub** (`1d1dba2`) | Phase 6 release | **SUCCESS**: all six stages ([stages](screenshots/42-jenkins-pipeline-stages.png), [tests](screenshots/43-jenkins-test-results.png), [console](screenshots/44-jenkins-console-deployment.png)) |

Builds #2–#8 ran against a temporary local Git server holding snapshots of the Phase 6 work (the
`Jenkinsfile` was not yet on GitHub); #9 and later run from GitHub. A probe job asking for the
Docker agent was never scheduled on it (job restriction). Phase 7 changes are committed locally
and have not been pushed, so Jenkins has not built them; they were deployed with
`docker compose up -d --build app` and verified by the runs above.

## 6. Screenshots

| File | Shows |
|---|---|
| `01`, `02` | BluePortal sign-in page; Keycloak login form (HTTPS) |
| `10`–`15` | Employee: own profile with own salary; another profile without salary; my HR requests; new request; document repository; 403 on ticket management |
| `20`–`27` | HR: dashboard; directory; profile with salary history; departments; ticket management; ticket with internal note and history; document management; upload |
| `30`–`33` | Administrator: administration; audit log; profile without salary; 403 on documents |
| `40`–`49` | Jenkins: dashboard; pipeline job; stage view (#9); test results; console with deployment; agent; failed build #5 blocked before deployment; HR developer view; HR refused administration; employee refused |
| `50`–`54` | Captured output of the five verification suites above |

No screenshot or evidence file contains a password, client secret, token or key; demo passwords
live only in `.env` (git-ignored).
