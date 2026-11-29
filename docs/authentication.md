# BluePortal: authentication and multi-factor authentication (MFA)

BluePortal and Jenkins sign users in through **Keycloak** (realm `blueportal`, OpenID Connect,
authorization code flow with PKCE). Since Phase 9, Keycloak also enforces **role-based
multi-factor authentication** with an authenticator app (TOTP) and single-use **recovery codes**.
Everything is Keycloak-native: no separate authentication service, and no change to BluePortal's
or Jenkins' login code.

> Accounts live in Keycloak. There is **no Active Directory** integration.

## 1. Who needs what

| Account | Realm roles | Second factor | Why |
|---|---|---|---|
| `employee.demo` | `employee` | **none** (password only) | Employees are not subject to the MFA policy |
| `hr.demo` | `employee` + `hr` | **mandatory**: authenticator code, or a recovery code | `hr` includes `mfa-required` |
| `admin.demo` | `admin` | **mandatory** | `admin` includes `mfa-required` |
| an administrator who also gets `hr` | `admin` + `hr` | **mandatory** | both include `mfa-required` |
| an employee who is given `hr` later | `employee` + `hr` | **mandatory** from the next sign-in (setup is forced) | role-based, not account-based |
| `kcadmin` (Keycloak's own administrator, *master* realm) | – | unchanged (password) | the policy exists only in realm `blueportal` |
| `jenkins-recovery` (Jenkins break-glass) | – | unchanged (local Jenkins account) | does not use Keycloak at all |

The rule is the realm role **`mfa-required`**:
- It is a *composite* part of `hr` and `admin`, and never of `employee`.
- It is never assigned to a user directly, so removing HR or admin removes the requirement too.
- It grants no permission by itself: BluePortal ignores it (only `employee`, `hr` and `admin` map to
  permissions), and Jenkins only reads its own client roles.

Anyone **not** subject to the policy who sets up an authenticator voluntarily (in the Keycloak
account console) is asked for it too, which is Keycloak's default behaviour. That includes a user
whose HR role was removed: their authenticator stays configured until an administrator deletes it.

## 2. Authentication sequence

```
 User            BluePortal / Jenkins          Keycloak (realm blueportal)
  │  open page          │                              │
  │────────────────────►│ not signed in                │
  │                     │── redirect (state, nonce, PKCE) ───────────►│
  │  ◄──────────────────────────────── login page ─────────────────────│
  │  username + password ─────────────────────────────────────────────►│ 1. password
  │                     │                              │ 2. conditional MFA check:
  │                     │                              │    role mfa-required?
  │                     │                              │      no  ─► done (employee)
  │                     │                              │      yes ─► enrolled?
  │                     │                              │        no  ─► QR code setup + code,
  │                     │                              │               then recovery codes
  │                     │                              │        yes ─► authenticator code
  │  6-digit code (or "Try Another Way" → recovery code) ─────────────►│ 3. OTP verification
  │  ◄─────────────── redirect with one-time authorization code ───────│
  │────────────────────►│── code + PKCE verifier (HTTPS) ────────────►│
  │                     │◄───────────── ID token (roles) ─────────────│
  │  signed in          │  RBAC as before                              │
  │                                                                    │
  │  later: the other application (Jenkins ↔ BluePortal) in the same browser
  │────────────────────►│── redirect ────────────────────────────────►│ SSO cookie: no password,
  │  ◄────────────────────────────────────────── signed in ────────────│ no second code
```

```mermaid
sequenceDiagram
  actor U as User
  participant A as BluePortal / Jenkins
  participant K as Keycloak
  U->>A: open a page
  A-->>U: redirect to Keycloak (OIDC, PKCE)
  U->>K: username + password
  K->>K: Conditional MFA check: role mfa-required?
  alt employee (no mfa-required)
    K-->>U: redirect back with code
  else HR / admin, not enrolled yet
    K-->>U: QR code: set up the authenticator app
    U->>K: first 6-digit code (proves the setup)
    K-->>U: recovery codes (shown once, must be confirmed)
    K-->>U: redirect back with code
  else HR / admin, enrolled
    K-->>U: ask for the authenticator code
    U->>K: 6-digit code, or "Try Another Way" + recovery code
    K-->>U: redirect back with code
  end
  U->>A: authorization code
  A->>K: code + PKCE verifier (back channel, verified TLS)
  K-->>A: signed ID token with roles
  A-->>U: signed in; permissions unchanged (RBAC)
```

## 3. Keycloak configuration

`scripts/keycloak/setup-mfa.sh` builds the following and binds it as the realm's **browser flow**.
The browser flow is used by BluePortal, Jenkins, the account console and the realm's admin console.

```
blueportal-browser
├─ Cookie                                     ALTERNATIVE  an existing SSO session: no prompt
└─ blueportal-forms                           ALTERNATIVE
   ├─ Username Password Form                  REQUIRED
   ├─ blueportal-mfa-required                 CONDITIONAL
   │  ├─ Condition - user role: mfa-required  REQUIRED
   │  ├─ blueportal-mfa-sign-in               CONDITIONAL  (enrolled users)
   │  │  ├─ Condition - user configured       REQUIRED
   │  │  ├─ OTP Form                          ALTERNATIVE
   │  │  └─ Recovery Authentication Code Form ALTERNATIVE  ("Try Another Way")
   │  └─ blueportal-mfa-enrolment             CONDITIONAL  (not enrolled yet)
   │     ├─ Condition - sub-flow executed: blueportal-mfa-sign-in = not-executed
   │     ├─ OTP Form                          REQUIRED → forces CONFIGURE_TOTP
   │     └─ Recovery Authentication Code Form REQUIRED → forces CONFIGURE_RECOVERY_AUTHN_CODES
   └─ blueportal-optional-2fa                 CONDITIONAL  (everyone else)
      ├─ Condition - user role: NOT mfa-required
      ├─ Condition - user configured
      └─ OTP Form / Recovery Authentication Code Form  ALTERNATIVE
```

**Why two sub-flows.** In Keycloak an *alternative* step whose credential is missing fails with
"credential setup required"; only a *required* step makes Keycloak force the setup. So the enrolled
path offers OTP **or** a recovery code (alternatives). The not-yet-enrolled path *requires* both,
which forces setup. Users cannot skip the setup: no Keycloak session exists until it is finished, and
starting the sign-in again leads back to it (verified).

**Password grant.** The realm's built-in `admin-cli` client allows password grants. The flow
`blueportal-direct-grant` applies the same rule there: users with `mfa-required` get no token
without a valid code, and accounts without an OTP credential get none at all.

**Settings.**
- **TOTP**: HmacSHA1, 6 digits, 30 seconds, look-ahead 1 step; every code works only once
  (`otpPolicyCodeReusable=false`). Compatible with Google Authenticator, Microsoft Authenticator,
  FreeOTP and any RFC 6238 app.
- **Recovery codes**: 12 single-use codes, generated by Keycloak at enrolment and stored hashed.
  They are entered in order (Keycloak asks for code *#n*).
- **Brute-force protection**: wrong codes count like wrong passwords (5 failures, then a growing
  temporary lockout).

**Persistence and fresh installations.**
- The realm lives in Keycloak's database, so editing the import file alone would not change a
  running system. `setup-mfa.sh` therefore updates the live realm and is idempotent: it creates the
  role and composites only if missing, rebuilds the flows only if their version marker differs, and
  never touches users, passwords, clients or credentials.
- The realm import file (`keycloak/realm/blueportal-realm.json`) contains the `mfa-required` role and
  the composites, so a fresh installation has them from the start. Running `setup-mfa.sh` once then
  adds the flows, exactly as on an existing installation.

```powershell
docker compose exec keycloak bash /opt/blueportal/keycloak-scripts/setup-mfa.sh            # enable / repair
docker compose exec keycloak bash /opt/blueportal/keycloak-scripts/setup-mfa.sh --status   # flows, roles, who enrolled
docker compose exec keycloak bash /opt/blueportal/keycloak-scripts/setup-mfa.sh --disable  # rollback (see section 7)
```

`--status` lists each user who needs MFA with their second-factor credential *types* (never secrets).

## 4. Enrolment: first sign-in of an HR or admin account

You need an authenticator app on your phone, for example Google Authenticator, Microsoft
Authenticator, FreeOTP, or the authenticator of a password manager. Your phone's clock must be
correct.

1. Open <https://blueportal.localhost> (or Jenkins) and choose **Sign in with BluePortal SSO**.
2. Enter your username and password.
3. Keycloak shows **Mobile Authenticator Setup** with a **QR code**. Scan it with the app.
   - Cannot scan? Choose **Unable to scan?** and type the key into the app: *time-based*,
     6 digits, 30 seconds, SHA1.
4. Type the **6-digit code** the app shows. Optionally name the device (e.g. "Phone"). Click
   **Submit**. A wrong code is refused, and the setup only completes with a correct code.
5. Keycloak shows **12 recovery codes**. Save them now; they are shown only once:
   - use **Download**, **Print** or **Copy**, and keep them in a password manager or on paper in a
     safe place
   - never in the repository, an e-mail, a chat, a screenshot or a shared document
6. Tick **I have saved these codes somewhere safe** and click **Complete setup**. You are signed in.
   There is no way to skip or cancel this setup.

From then on, every **new** sign-in (a fresh browser session) asks for the password, then the
current 6-digit code. Within one browser session, switching between BluePortal and Jenkins needs
neither again (single sign-on).

## 5. Recovery codes

- **Using one**: on the code page choose **Try Another Way** → **Recovery Authentication Code**.
  Enter the code Keycloak asks for (code *#1* first, then *#2*, …). Each code works **once**.
- **Getting new codes**: an administrator sets the required action *Recovery Authentication Codes*
  on your account. Keycloak admin console → realm *blueportal* → **Users** → user → **Details** →
  *Required user actions* → **Recovery Authentication Codes** → **Save**. At your next sign-in, after
  the authenticator code, Keycloak shows a **new set of 12**; all old codes stop working (verified).
- **Storage**: like a password. Keycloak keeps them hashed only. BluePortal's scripts never print,
  log or store them, and they must never appear in screenshots or the repository.

## 6. Account recovery

| Situation | What to do |
|---|---|
| Phone lost, recovery codes available | Sign in with a recovery code. Then ask an administrator to delete the old authenticator (below); at the next sign-in you set up the new phone. Regenerate the codes (section 5). |
| Phone **and** recovery codes lost | An administrator verifies your identity outside the system (in person or by a known phone number), then removes your second factors: Keycloak admin console → *blueportal* → **Users** → user → **Credentials** → delete **OTP** and **Recovery Authentication Codes**. At your next sign-in the setup is forced again (QR code + new codes). Nothing else changes: password, roles and employee mapping stay. |
| Too many wrong codes ("account temporarily disabled") | Wait (brute-force protection, starts at 1 minute), or an administrator clears it: **Users** → user → **Details** → *Temporarily locked* off. |
| Keycloak itself unavailable | BluePortal sign-in is impossible (by design, there is no bypass). Jenkins: the break-glass account `jenkins-recovery` (README *Break-glass*). Keycloak's own administrator (`kcadmin`, master realm) is not affected by the policy. |

Administrators can see who has enrolled without seeing any secret, with `setup-mfa.sh --status`.

## 7. Rollback (no reset of users or the database)

```powershell
docker compose exec keycloak bash /opt/blueportal/keycloak-scripts/setup-mfa.sh --disable
```

This binds Keycloak's built-in browser and direct-grant flows again. HR and admin accounts that never
enrolled sign in with a password only (verified). Accounts that did enrol keep their authenticator
and are still asked for it, which is Keycloak's default behaviour. To remove that too, delete their
OTP credential as in section 6.

The custom flows, the role and all credentials stay, so running `setup-mfa.sh` again restores the
policy within seconds. Nothing is deleted from the database and no account is recreated.

## 8. Testing

| What | How | Result |
|---|---|---|
| BluePortal's handling of the new role (ignored for permissions; HR/admin permissions unchanged; `mfa-required` alone grants nothing; realm file: role in `hr`/`admin` only, never assigned directly) | `docker compose run --rm tests` (`accounts` tests) | part of 267/267 |
| The whole MFA behaviour against the real Keycloak with **temporary** users in fresh sessions (section 9) | `python scripts\sso\verify-mfa.py` | 44/44 |
| Existing live suites with MFA in the loop | `verify-sso.py`, `verify-workflows.py`, `verify-jenkins.py` | 65/65, 59/59, 38/38 |

**Running the existing live scripts after you enrolled `hr.demo` / `admin.demo`.** In a terminal,
the scripts ask for the current 6-digit code (input hidden; it is never stored) whenever Keycloak
asks. Each new sign-in needs a code from a **new** 30-second window.

For an automated run *before* the demo accounts are enrolled, add `--temporary-demo-enrolment`:
- the script enrols the account with a secret held only in memory
- at exit it deletes exactly the credentials it created, so the account still has to set up its
  own authenticator at the next sign-in
- it refuses to run if the account is already enrolled and no terminal is available

## 9. What `verify-mfa.py` checks (44)

- **Configuration**: flows bound; `mfa-required` in `hr` and `admin` only; TOTP policy (6 digits,
  30 s, SHA1, single use); enrolment actions enabled; master realm unchanged.
- **Employee**: signs in with a password only; permissions unchanged.
- **HR, first sign-in**:
  - QR setup forced; not signed in before it is finished
  - starting again leads back to the setup
  - a wrong setup code is refused; a valid code leads to 12 recovery codes that must be confirmed
  - then signed in, with OTP and recovery codes stored
  - HR permissions unchanged
- **HR, fresh session**: a code is required (no new setup); a wrong code is refused; a valid code
  works; Jenkins in the same session needs no password and no code.
- **Recovery codes**: sign-in with a code works; reusing it is refused; the next code works; the
  regeneration procedure issues 12 new codes, old unused codes stop working, new ones work.
- **Administrator**:
  - first sign-in through Jenkins forces enrolment
  - after enrolment: Jenkins administrator; BluePortal administration in the same session without
    another prompt
  - still no salaries
  - fresh sign-in needs a code
- **Password grant**: an HR user without a code is refused, with a code accepted; an employee needs
  none.
- **Role changes**:
  - an employee given HR must enrol at the next sign-in and gets HR access
  - after HR is removed, HR access is gone and their own authenticator is still asked for
  - an administrator given HR stays subject to MFA and gains HR access while keeping administration
- **Demo accounts** (never enrolled by the script): `employee.demo` signs in with a password only;
  `hr.demo` and `admin.demo` are stopped at their second-factor step.
- **Jenkins break-glass**: still works without Keycloak or MFA.
