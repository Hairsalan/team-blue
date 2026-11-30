"""
Helpers for live MFA checks (Phase 9): TOTP codes, Keycloak's MFA pages and a
small Keycloak admin client for temporary test users.

Security rules followed here:
- OTP secrets and recovery codes exist only in memory while a script runs.
  They are never printed, logged or written to disk.
- Test users are temporary (prefix "mfa-test.") and deleted at the end.
- Demo accounts are never enrolled automatically unless a script is started
  with --temporary-demo-enrolment; that mode removes the credentials it created
  again, so the account keeps "setup at next sign-in" for its real owner.

Standard library only. Uses the browser helpers of verify-sso.py.
"""

import base64
import getpass
import hashlib
import hmac
import json
import re
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# ------------------------------------------------------------------ TOTP (RFC 6238)
OTP_DIGITS, OTP_PERIOD = 6, 30          # Keycloak realm OTP policy (HmacSHA1)


def totp(secret: bytes, at=None, period=OTP_PERIOD, digits=OTP_DIGITS):
    counter = int((time.time() if at is None else at) // period)
    digest = hmac.new(secret, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10 ** digits).zfill(digits)


def fresh_totp(secret: bytes, used: set):
    """A code from a time step not used before (Keycloak refuses re-used codes)."""
    while True:
        step = int(time.time() // OTP_PERIOD)
        if step not in used:
            used.add(step)
            return totp(secret)
        time.sleep(OTP_PERIOD - time.time() % OTP_PERIOD + 0.5)


# ------------------------------------------------------------------ Keycloak pages
def form(browser, html, form_id):
    return next((f for f in browser.forms(html) if f["id"] == form_id), None)


def page_kind(browser, html):
    """Which Keycloak MFA page this is (None if none)."""
    for kind, form_id in (("configure-totp", "kc-totp-settings-form"),
                          ("otp", "kc-otp-login-form"),
                          ("recovery-setup", "kc-recovery-codes-settings-form"),
                          ("recovery-code", "kc-recovery-code-login-form"),
                          ("select-authenticator", "kc-select-credential-form")):
        if form(browser, html, form_id):
            return kind
    return None


def submit(browser, page_url, html, form_id, **fields):
    f = form(browser, html, form_id)
    action = urllib.parse.urljoin(page_url, f["action"])
    return browser.request(action, dict(f["inputs"], **fields), referer=page_url)


def try_another_way(browser, page_url, html, label="Recovery"):
    """OTP page -> 'Try another way' -> choose the option whose text contains label."""
    status, url, page = submit(browser, page_url, html, "kc-select-try-another-way-form")
    # Each option is a list item: a small form plus its label (outside the form).
    for block in re.findall(r'<li[^>]*>(?:(?!</li>).)*?id="kc-select-credential-form".*?</li>', page, re.S):
        text = re.sub(r"<[^>]+>", " ", block)
        if label.lower() in text.lower():
            action = re.search(r'action="([^"]+)"', block).group(1).replace("&amp;", "&")
            execution = re.search(r'name="authenticationExecution"\s+value="([^"]+)"', block).group(1)
            return browser.request(urllib.parse.urljoin(url, action), {"authenticationExecution": execution}, referer=url)
    raise RuntimeError(f"no '{label}' option on the 'Try another way' page")


def recovery_codes_on_page(html):
    """The codes Keycloak shows once on the setup page (kept in memory only)."""
    match = re.search(r'name="generatedRecoveryAuthnCodes"\s+value="([^"]*)"', html)
    return [c for c in (match.group(1).split(",") if match else []) if c]


# ------------------------------------------------------------------ Keycloak admin API
class KeycloakAdmin:
    """Admin REST client (master realm admin over HTTPS, CA-verified)."""

    def __init__(self, sso, realm="blueportal"):
        self.sso, self.realm = sso, realm
        self.token, self.expires = None, 0.0
        self._login()

    def _login(self):
        # Master-realm admin tokens live 60 s: renew shortly before they expire.
        data = urllib.parse.urlencode({
            "grant_type": "password", "client_id": "admin-cli",
            "username": self.sso.ENV.get("KEYCLOAK_ADMIN_USER", "kcadmin"),
            "password": self.sso.ENV["KEYCLOAK_ADMIN_PASSWORD"],
        }).encode()
        with urllib.request.urlopen(f"{self.sso.KEYCLOAK}/realms/master/protocol/openid-connect/token",
                                    data=data, context=self.sso.TLS, timeout=30) as response:
            token = json.load(response)
        self.token, self.expires = token["access_token"], time.time() + token.get("expires_in", 60) - 15

    def call(self, method, path, body=None, _retry=True):
        if time.time() >= self.expires:
            self._login()
        request = urllib.request.Request(f"{self.sso.KEYCLOAK}/admin/realms/{self.realm}{path}", method=method,
                                         data=json.dumps(body).encode() if body is not None else None)
        request.add_header("Authorization", f"Bearer {self.token}")
        request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, context=self.sso.TLS, timeout=30) as response:
                raw = response.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as error:
            if error.code == 401 and _retry:
                self._login()
                return self.call(method, path, body, _retry=False)
            if error.code == 404 and method in ("GET", "DELETE"):
                return None
            raise

    def user_id(self, username):
        users = self.call("GET", f"/users?username={urllib.parse.quote(username)}&exact=true") or []
        return users[0]["id"] if users else None

    def create_user(self, username, password, realm_roles=(), employee_number=None, first="MFA", last="Test"):
        self.delete_user(username)
        body = {"username": username, "enabled": True, "emailVerified": True, "firstName": first,
                "lastName": last, "email": f"{username}@blueportal.test",
                "credentials": [{"type": "password", "value": password, "temporary": False}]}
        if employee_number:
            body["attributes"] = {"employee_number": [str(employee_number)]}
        self.call("POST", "/users", body)
        for role in realm_roles:
            self.add_realm_role(username, role)
        return self.user_id(username)

    def delete_user(self, username):
        user_id = self.user_id(username)
        if user_id:
            self.call("DELETE", f"/users/{user_id}")

    def add_realm_role(self, username, role):
        role_rep = self.call("GET", f"/roles/{role}")
        self.call("POST", f"/users/{self.user_id(username)}/role-mappings/realm", [role_rep])

    def remove_realm_role(self, username, role):
        role_rep = self.call("GET", f"/roles/{role}")
        self.call("DELETE", f"/users/{self.user_id(username)}/role-mappings/realm", [role_rep])

    def add_client_role(self, username, client_id, role):
        client = self.call("GET", f"/clients?clientId={client_id}")[0]
        role_rep = self.call("GET", f"/clients/{client['id']}/roles/{role}")
        self.call("POST", f"/users/{self.user_id(username)}/role-mappings/clients/{client['id']}", [role_rep])

    def credential_types(self, username):
        return sorted(c["type"] for c in self.call("GET", f"/users/{self.user_id(username)}/credentials") or [])

    def delete_credentials(self, username, types, created_after_ms=0):
        """Delete second-factor credentials (only those created after a time, if given)."""
        user_id = self.user_id(username)
        for credential in self.call("GET", f"/users/{user_id}/credentials") or []:
            if credential["type"] in types and credential.get("createdDate", 0) >= created_after_ms:
                self.call("DELETE", f"/users/{user_id}/credentials/{credential['id']}")


# ------------------------------------------------------------------ completing MFA in a sign-in
class MfaSolver:
    """Completes Keycloak MFA pages during a scripted sign-in.

    secrets: username -> TOTP secret (bytes) known to this run (test users, or demo
             accounts enrolled temporarily by this run); in memory only.
    prompt:  ask a person for codes of accounts whose secret this run does not know.
    """

    def __init__(self, prompt=sys.stdin.isatty(), temporary_demo_enrolment=False):
        self.secrets, self.used_steps, self.recovery = {}, {}, {}
        self.prompt, self.temporary = prompt, temporary_demo_enrolment
        self.enrolled_now = {}            # username -> enrolment start time (ms), for clean-up
        self.events = []                  # (username, page kind) seen, for checks

    def complete(self, browser, username, status, url, html, allow_enrolment=True):
        for _ in range(8):
            kind = page_kind(browser, html)
            if kind is None:
                return status, url, html
            self.events.append((username, kind))
            if kind == "configure-totp":
                if not allow_enrolment:
                    raise RuntimeError(f"{username}: MFA enrolment required. Sign in once in a browser and "
                                       "scan the QR code (see README), or use --temporary-demo-enrolment.")
                self.enrolled_now.setdefault(username, int(time.time() * 1000) - 5000)
                secret = form(browser, html, "kc-totp-settings-form")["inputs"]["totpSecret"].encode()
                self.secrets[username] = secret
                status, url, html = submit(browser, url, html, "kc-totp-settings-form",
                                           totp=fresh_totp(secret, self.used_steps.setdefault(username, set())),
                                           userLabel="BluePortal check")
            elif kind == "recovery-setup":
                self.recovery[username] = recovery_codes_on_page(html)
                status, url, html = submit(browser, url, html, "kc-recovery-codes-settings-form",
                                           kcRecoveryCodesConfirmationCheck="on")
            elif kind == "otp":
                status, url, html = submit(browser, url, html, "kc-otp-login-form", otp=self.code_for(username))
            else:
                raise RuntimeError(f"{username}: unexpected MFA page '{kind}' at {url}")
        raise RuntimeError(f"{username}: MFA pages did not end")

    def code_for(self, username):
        if username in self.secrets:
            return fresh_totp(self.secrets[username], self.used_steps.setdefault(username, set()))
        if self.prompt:
            return getpass.getpass(f"  One-time code for {username} from the authenticator app (not shown): ").strip()
        raise RuntimeError(f"{username} needs a one-time code: run this script in a terminal (it will ask), "
                           "or with --temporary-demo-enrolment before the account is enrolled.")

    def forget(self):
        self.secrets.clear()
        self.recovery.clear()
