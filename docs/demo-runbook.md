# BluePortal: live demonstration runbook

A step-by-step script for demonstrating BluePortal live (Windows, Docker Desktop, PowerShell, in
the project folder). Plan **about 12 minutes** for the demo itself plus preparation the day before.

## 1. Preparation (the day before, and again 30 minutes before)

| Step | Command / action | Expected |
|---|---|---|
| 1 | Start Docker Desktop and wait until it is running | whale icon steady |
| 2 | `docker compose --profile ci up -d` | all services start |
| 3 | `docker compose --profile ci ps` | `app`, `caddy`, `keycloak`, `mysql`, `jenkins` **(healthy)**, `jenkins-agent` Up (first Jenkins start ~2–3 min) |
| 4 | `python .\scripts\sso\verify-sso.py` | `RESULT: 62/62 checks passed` and "the local CA is trusted by this Windows user" |
| 5 | `python .\scripts\jenkins\verify-jenkins.py` | `RESULT: 38/38 checks passed` |
| 6 | Open Jenkins as `admin.demo` → **BluePortal CI/CD**: the last build is green and from GitHub | otherwise press **Build Now** once and wait for SUCCESS (~4 min) |
| 7 | Plan the small visible code change for the pipeline demo (section 3, act 5), make sure `git status` is clean, and keep a PDF ready for the upload demo | |
| 8 | Look up the demo passwords privately: `Select-String -Path .env -Pattern '^BLUEPORTAL_DEMO_'` | **never show this on the projector** |
| 9 | Browser: one normal window and two **InPrivate** windows (one per account, so sessions don't mix). Zoom 110–125 % for the projector | |

Do **not** run `verify-workflows.py` right before the demo unless you want its extra "[verify]"
records in the lists (it creates a resolved test request and two removed test documents).

## 2. Demo accounts and roles

| Account | Person (employee number) | BluePortal role(s) | Jenkins role |
|---|---|---|---|
| `employee.demo` | Georgi Facello (#10001) | Employee | none (refused) |
| `hr.demo` | Karsten Sigstam (#110228) | Employee + HR | developer: start/cancel builds, read results |
| `admin.demo` | Lucien Rosenbaum (#10046) | Administrator | administrator |
| `jenkins-recovery` | – (local break-glass account) | – | administrator, works without Keycloak |

Passwords: `.env` (`BLUEPORTAL_DEMO_*_PASSWORD`, `JENKINS_RECOVERY_PASSWORD`). Accounts live in
Keycloak (realm `blueportal`); there is **no Active Directory** (if asked, see section 6).

## 3. Recommended live sequence (~12 minutes)

Each act shows a feature **and** a security property. Times are a guide.

**Act 1: HTTPS and single sign-on (2 min).** *Presenter B*
1. Open `http://blueportal.localhost`: the browser is sent to **https** (308) and shows the padlock.
   Click the padlock: certificate from the BluePortal local CA.
2. **Sign in with BluePortal SSO** → Keycloak login page (`sso.blueportal.localhost`). Point out:
   the password is typed into Keycloak, never into BluePortal (OIDC + PKCE).
3. Sign in as `hr.demo` → HR dashboard (240,124 current employees, charts from the original
   `employees` database).

**Act 2: Employee database and role-based access (3 min).** *Presenter B*
1. **Employee directory** → search `Facello` → open Georgi Facello (#10001): HR sees salary
   history, birth date and gender.
2. In an InPrivate window sign in as `employee.demo`: home is **My profile** with **own** salary.
   Open another employee (e.g. `/employees/10002/`): no salary, no personal data.
3. As `employee.demo` open `https://blueportal.localhost/requests/manage/` → **403**.
   Explain: every rule is enforced on the server, not just hidden in the menu.
4. (Optional) As `admin.demo`: **Administration** (accounts, roles, live permission matrix) and
   **Audit log**: the views just made appear here. The Administrator sees **no salaries**
   (`/employees/10001/`), because IT administration is not HR.

**Act 3: HR ticketing (2 min).** *Presenter A*
1. As `employee.demo`: **My HR requests → New request** (category *Leave*, a subject, a question)
   → submit; the request shows status **Open**.
2. As `hr.demo`: **Ticket management** → open it → assign to yourself, priority *High*, status
   *Waiting for employee*, reply, and add an **internal note**.
3. Back as `employee.demo`: reload the request → the reply and new status are visible, the
   **internal note is not**. Show the history timeline.

**Act 4: Document repository (2 min).** *Presenter A*
1. As `hr.demo`: **Document management → Upload document**: a PDF, visibility *All employees*;
   upload a second one as *HR only*.
2. Try to upload a renamed `.exe` or a `.txt` → refused ("Only PDF and DOCX files…").
3. As `employee.demo`: **Document repository** → only the general document → **Download**.
   The HR-only document does not exist for this user (404 if the URL is guessed).
4. As `admin.demo`: **Audit log**, filter *Documents*: uploads, downloads and the refused upload.

**Act 5: CI/CD with Jenkins (3 min).** *Presenter A*
1. Open `https://jenkins.blueportal.localhost` → **Sign in** → Keycloak (same SSO) as `admin.demo`.
   Show **BluePortal CI/CD** and the last build's stage view: Checkout → Validation → Automated
   tests → Build → Deploy → Health check, and **Tests** (246 tests).
2. Make the prepared visible change (e.g. footer text in
   `app/apps/core/templates/core/base.html`), then `git commit -am "Demo: footer text"` and `git push`.
3. While Jenkins polls (≤ 2 min), explain: tests run in an isolated database; a failing test
   stops the pipeline before deployment (show the failed **build #5**); a failed health check
   rolls back automatically.
4. When the build is green, reload BluePortal: the change is live and the footer shows the new
   build number (*build Jenkins #N (commit)*).
5. (Optional) Sign in to Jenkins as `employee.demo` → refused (no Jenkins role).

> Pushing to GitHub during the demo is your decision: it publishes the change. If you prefer
> not to push live, press **Build Now** instead and show build #5 and build #9 as recorded
> evidence. Revert the demo change afterwards (`git revert HEAD`, push).

**Fallback** if something fails live: the screenshots in `docs/screenshots/` cover every act
(see [test-results.md](test-results.md#6-screenshots)).

## 4. Talking points for questions

- **"Is the employee data safe from the application?"** `employees` is read-only three times:
  MySQL privileges (SELECT only), a read-only database session, and model guards. Checksums
  still match the published test_db values.
- **"Where are passwords stored?"** In Keycloak (hashed). BluePortal never sees them. Secrets are
  in `.env`, which is git-ignored; Jenkins gets its secrets as files, not environment variables.
- **"Why a separate Jenkins agent?"** Docker socket access equals root on the Docker host, so only
  a dedicated agent restricted to one job has it; the Jenkins web UI has none.
- **"What does the CSP do?"** It stops injected scripts from running: the browser only executes
  scripts and styles served by BluePortal itself (verified: 0 violations on 30 pages).

## 5. Troubleshooting during the demo

| Symptom | Quick fix |
|---|---|
| Certificate warning in the browser | `scripts\certs\trust-local-ca.ps1`, then restart the browser |
| `blueportal.localhost` unreachable | `docker compose ps`; `docker compose up -d` |
| Jenkins shows **502** | Jenkins not running: `docker compose --profile ci up -d`, wait ~2 min |
| Signed in as the wrong user | Sign out (top right), or use a separate InPrivate window per account |
| Keycloak "Invalid username or password" | Check the password in `.env`; Keycloak locks an account briefly after repeated failures (brute-force protection): wait 1 minute |
| Jenkins build does not start after a push | Polling runs every ~2 minutes; or press **Build Now** |
| Jenkins build waits for an executor | `docker compose --profile ci up -d jenkins-agent` |
| Pipeline fails at "Target environment" | `docker compose up -d` (MySQL, Keycloak, Caddy must be healthy) |
| Keycloak down, Jenkins sign-in impossible | `https://jenkins.blueportal.localhost/login` with `jenkins-recovery` (break-glass) |
| Anything else | Show the recorded evidence in `docs/screenshots/` and `docs/evidence/` |

More: README → *Troubleshooting*.

## 6. Honest scope statements

- Single sign-on is **Keycloak with OpenID Connect**. **Active Directory is not integrated**;
  Keycloak can federate an LDAP/AD directory (User Federation), which would be configuration in
  a real deployment, but it was not built or tested here.
- Certificates come from a **local development CA** (Caddy), not a public CA.
- Uploaded documents are checked by type and content (including active-content PDFs) but **not
  scanned by an antivirus engine**.
- Everything runs on one machine with Docker Compose; this is not a production deployment.
