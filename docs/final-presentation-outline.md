# BluePortal: final presentation (outline)

**Length**: about 14 minutes plus questions (fits a 10–15 minute slot; the timing column shows where
to cut). **Presenters**: exactly two, **Presenter A** and **Presenter B** (fill in names). Each
owns clearly separated topics, so hand-overs are natural, and speaks roughly half the time.

| | Presenter A | Presenter B |
|---|---|---|
| Owns | Motivation, enterprise features, CI/CD, outcomes | Architecture, security and SSO, database, testing |
| Live demo parts | HR ticketing, documents, Jenkins pipeline | HTTPS + SSO, database browsing + roles |
| Speaking time | ≈ 7¾ min (slides 1, 2, 6, 8, 10, half of 11; 3 min of the demo) | ≈ 6¼ min (slides 3, 4, 5, 9, half of 11; 2 min of the demo) |

If the **live demonstration** is graded as a separate session, run the full
[demo-runbook.md](demo-runbook.md) there, and keep slide 7 here to a 2-minute highlight.

---

## Slide plan

| # | Time | Speaker | Slide | Content and speaker notes | Visual |
|---|---|---|---|---|---|
| 1 | 0:00–0:30 | A | **Title** | BluePortal, a secure enterprise HR portal; team, course; one sentence: "single sign-on, role-based access, encryption, audited HR workflows, delivered by an automated pipeline". | Logo / dashboard screenshot `20` |
| 2 | 0:30–1:30 | A | **Motivation** | HR data is among the most sensitive data in a company (salaries, personal data). Employees need self-service, HR needs tools, IT needs control. Requirements in one line each: portal, database browsing, SSO + roles, TLS, GitHub, Jenkins with SSO, extra enterprise features, layered security. | Requirement icons |
| 3 | 1:30–2:30 | B | **Architecture** | Modular monolith (why not microservices); Caddy as the only entrance; Django + MySQL; Keycloak; Jenkins controller + agent; everything in Docker Compose as code. | Report Diagram 1 |
| 4 | 2:30–3:30 | B | **Identity and access** | Keycloak OIDC with PKCE: BluePortal never sees passwords; three roles; one permission matrix enforced on the server; Administrator ≠ HR (no salaries). **Be explicit: no Active Directory; Keycloak could federate it.** | Sign-in sequence (Diagram 3) + matrix |
| 5 | 3:30–4:30 | B | **Data protection** | Original `employees` DB (300,024 employees) read-only in three layers; checksums verified unchanged; one MySQL user per purpose; TLS everywhere; strict CSP (0 violations on 30 pages). | Layer diagram / requirements-checklist §2 |
| 6 | 4:30–5:30 | A | **Enterprise features** | HR requests: lifecycle, assignment, internal notes, history. Document repository: visibility, content validation, private storage. Audit log: who did what, never contents. | Screenshots `25`, `26`, `31` |
| 7 | 5:30–10:30 | B → A | **Live demonstration** | **B (2 min)**: http → https padlock; SSO login as `hr.demo`; dashboard; directory with salary; `employee.demo` sees own salary only, 403 on HR pages. **A (3 min)**: employee submits a request, HR replies + internal note, employee sees reply not note; HR uploads a document, employee downloads it; push a small change → Jenkins pipeline (show the stage view; the build completes while slides 8–9 run). | Live (fallback: screenshots) |
| 8 | 10:30–11:30 | A | **CI/CD** | Pipeline stages; failing tests never deploy (build #5); deploy only the tested image, only the app service; automatic rollback (build #8); Jenkins SSO roles; why the Docker socket is only on an isolated agent. Return to the browser: the change is live, the footer shows the build number. | Screenshots `42`, `46` or live |
| 9 | 11:30–12:30 | B | **Testing and verification** | 246 automated tests in isolated databases; 159 live end-to-end checks against the real HTTPS stack (62 SSO/HTTPS, 59 workflows, 38 Jenkins); database checksum validation; security tests as executable specifications. | Screenshot `50`/`51`, results table |
| 10 | 12:30–13:30 | A | **Outcomes and limitations** | All requirements met except Active Directory; honest limitations (no antivirus scan, no document versions, local CA, single host); future work (AD federation, ClamAV, production hosting with webhook and public certificates). | requirements-checklist §1 and §4 |
| 11 | 13:30–14:00 | A + B | **Summary and questions** | One sentence each: A, "what users get"; B, "how it is protected". Invite questions. | Title slide |

## Rehearsal checklist

- Run the runbook's preparation steps; do one complete rehearsal **with the timer**, including the
  live pipeline (≈ 4 minutes per build, so start the push during slide 7, A's part).
- Decide beforehand who drives the keyboard during each demo part, and use one InPrivate window
  per account.
- Never show `.env` or any password on the projector; type passwords off-screen or use a
  password manager.
- Prepare answers for the likely questions in demo-runbook §4 (data safety, passwords, Jenkins
  agent, CSP) and the scope statements in §6 (Active Directory, certificates, antivirus).
- Keep `docs/screenshots/` open in a second window as the fallback for every demo step.
