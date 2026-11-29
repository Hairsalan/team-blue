"""
End-to-end check of the RUNNING BluePortal stack over HTTPS.

Behaves like a browser: follows the real redirects to Keycloak, submits the
Keycloak login form, returns through /oidc/callback/, checks what each role
may and may not see, then signs out (BluePortal + Keycloak) and confirms the
single sign-on session is really gone. It also checks the transport security
added in Phase 4: certificates, HTTP->HTTPS redirects, HSTS, secure cookies,
and that the internal ports are closed.

TLS verification is always ON: the certificate chain and host name are
verified against Caddy's exported local root CA (certs/blueportal-local-ca.crt).

Uses only the Python standard library (nothing to install). Demo passwords
are read from .env and never printed.

    python scripts\\sso\\verify-sso.py
"""

import http.cookiejar
import json
import socket
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read_env():
    values = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


ENV = read_env()
APP_HOST = ENV.get("BLUEPORTAL_HOST", "blueportal.localhost")
SSO_HOST = ENV.get("KEYCLOAK_HOST", "sso.blueportal.localhost")
APP = f"https://{APP_HOST}"
KEYCLOAK = f"https://{SSO_HOST}"
CA_FILE = ROOT / "certs" / "blueportal-local-ca.crt"

# Browsers resolve every *.localhost name to the loopback address by themselves;
# Windows' own resolver does not, so do what the browser does.
_real_getaddrinfo = socket.getaddrinfo


def _getaddrinfo(host, *args, **kwargs):
    if isinstance(host, str) and host.endswith(".localhost"):
        host = "127.0.0.1"
    return _real_getaddrinfo(host, *args, **kwargs)


socket.getaddrinfo = _getaddrinfo

if not CA_FILE.exists():
    sys.exit(f"{CA_FILE} not found. Start the stack first: docker compose up -d")
TLS = ssl.create_default_context(cafile=str(CA_FILE))  # verify chain + host name; TLS 1.2+
TLS.minimum_version = ssl.TLSVersion.TLSv1_2


class FormParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.forms, self._current = [], None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self._current = {"id": attrs.get("id"), "action": attrs.get("action"), "inputs": {}}
            self.forms.append(self._current)
        elif tag == "input" and self._current is not None and attrs.get("name"):
            self._current["inputs"][attrs["name"]] = attrs.get("value", "")

    def handle_endtag(self, tag):
        if tag == "form":
            self._current = None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Browser:
    def __init__(self):
        # Standard cookie policy: Secure cookies are only ever sent over https.
        self.jar = http.cookiejar.CookieJar()
        self.last_headers = {}
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=TLS), urllib.request.HTTPCookieProcessor(self.jar)
        )

    def request(self, url, data=None, referer=None):
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        request = urllib.request.Request(url, data=body)
        if referer:
            request.add_header("Referer", referer)  # browsers send it on same-origin POSTs
        try:
            with self.opener.open(request, timeout=30) as response:
                self.last_headers = response.headers
                return response.status, response.geturl(), response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as error:
            self.last_headers = error.headers
            return error.code, error.geturl(), error.read().decode("utf-8", "replace")

    def get(self, path):
        return self.request(path if path.startswith("http") else APP + path)

    def forms(self, html):
        parser = FormParser()
        parser.feed(html)
        return parser.forms

    def cookies_for(self, host):
        return [c for c in self.jar if c.domain.lstrip(".") in (host, host + ".local")]


results = []

# ---------------------------------------------------------------- MFA (Phase 9)
# hr.demo and admin.demo need a second factor. In a terminal the scripts ask for
# the current code from your authenticator app. With --temporary-demo-enrolment
# (only for an account that has not enrolled yet) the script enrols it with a
# secret kept in memory, and at exit deletes exactly the credentials it created,
# so the account still has to set up its own authenticator at the next sign-in.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import atexit  # noqa: E402
import types  # noqa: E402

import mfa  # noqa: E402

MFA = mfa.MfaSolver(temporary_demo_enrolment="--temporary-demo-enrolment" in sys.argv)


def _remove_temporary_enrolments():
    if not MFA.enrolled_now:
        return
    admin = mfa.KeycloakAdmin(types.SimpleNamespace(ENV=ENV, KEYCLOAK=KEYCLOAK, TLS=TLS))
    for username, since in MFA.enrolled_now.items():
        admin.delete_credentials(username, {"otp", "recovery-authn-codes"}, created_after_ms=since)
    print(f"\n  INFO  temporary MFA enrolment removed again for {', '.join(sorted(MFA.enrolled_now))} "
          "(they set up their own authenticator at the next sign-in)")
    MFA.forget()


atexit.register(_remove_temporary_enrolments)


def mfa_steps(username):
    return {kind for user, kind in MFA.events if user == username}


def check(label, condition, detail=""):
    results.append(bool(condition))
    print(f"  {'PASS' if condition else 'FAIL'}  {label}{'' if condition else '  -> ' + str(detail)}")


def info(label):
    print(f"  INFO  {label}")


# --------------------------------------------------------------- transport
def raw_status(url):
    opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=TLS))
    try:
        with opener.open(url, timeout=15) as response:
            return response.status, response.headers
    except urllib.error.HTTPError as error:
        return error.code, error.headers


def peer_certificate(host):
    with socket.create_connection((host, 443), timeout=10) as raw:
        with TLS.wrap_socket(raw, server_hostname=host) as tls:
            return tls.getpeercert(), tls.version()


def port_closed(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            return False
    except OSError:
        return True


def transport_checks():
    print("[transport security]")
    for host in (APP_HOST, SSO_HOST):
        try:
            cert, version = peer_certificate(host)
            issuer = dict(x[0] for x in cert["issuer"])
            names = [v for k, v in cert.get("subjectAltName", []) if k == "DNS"]
            check(f"{host}: certificate verified against the local CA ({version}, issuer '{issuer.get('commonName')}')",
                  host in names, names)
        except (ssl.SSLError, OSError) as exc:
            check(f"{host}: certificate verified against the local CA", False, exc)
        status, headers = raw_status(f"http://{host}/some/path?x=1")
        check(f"http://{host} redirects to https", status in (301, 308) and
              headers.get("Location", "") == f"https://{host}/some/path?x=1", (status, headers.get("Location")))
    try:
        windows_trust = ssl.create_default_context()
        with socket.create_connection((APP_HOST, 443), timeout=10) as raw:
            with windows_trust.wrap_socket(raw, server_hostname=APP_HOST):
                info("the local CA is trusted by this Windows user (browsers will show a padlock)")
    except ssl.SSLError:
        info("the local CA is NOT yet trusted by Windows: run scripts\\certs\\trust-local-ca.ps1 for browsers")

    status, headers = raw_status(APP + "/accounts/login/")
    check("BluePortal sends HSTS", "max-age=" in headers.get("Strict-Transport-Security", ""))
    csp = headers.get("Content-Security-Policy", "")
    check("BluePortal sends a strict Content-Security-Policy (scripts/styles only from itself, no 'unsafe-inline')",
          "script-src 'self'" in csp and "style-src 'self'" in csp and "frame-ancestors 'none'" in csp
          and "unsafe-inline" not in csp, csp)
    check("BluePortal sends a Permissions-Policy (camera, microphone, geolocation off)",
          all(f"{feature}=()" in headers.get("Permissions-Policy", "") for feature in ("camera", "microphone", "geolocation")))
    with urllib.request.urlopen(KEYCLOAK + "/realms/blueportal/.well-known/openid-configuration",
                                context=TLS, timeout=15) as response:
        discovery = json.load(response)
    check("Keycloak issuer is the public HTTPS URL", discovery["issuer"] == f"{KEYCLOAK}/realms/blueportal",
          discovery["issuer"])
    endpoints = [discovery[k] for k in ("authorization_endpoint", "token_endpoint", "userinfo_endpoint",
                                        "jwks_uri", "end_session_endpoint")]
    check("every advertised OIDC endpoint is https", all(e.startswith(KEYCLOAK + "/") for e in endpoints), endpoints)
    for port, name in ((8000, "Django"), (8080, "Keycloak"), (3306, "MySQL")):
        check(f"{name} port {port} is not reachable from the host (only via Caddy)", port_closed(port))


# --------------------------------------------------------------- sign-in
def sign_in(username, password, next_path="/employees/"):
    browser = Browser()
    status, url, html = browser.get(next_path)
    check("unauthenticated request is sent to the BluePortal sign-in page",
          url.startswith(APP + "/accounts/login/") and "Sign in with BluePortal SSO" in html, url)
    status, url, html = browser.get("/oidc/authenticate/?" + urllib.parse.urlencode({"next": next_path}))
    login_form = next((f for f in browser.forms(html) if f["id"] == "kc-form-login"), None)
    check("redirected to the Keycloak login form (https)", url.startswith(KEYCLOAK + "/") and login_form is not None, url)
    if login_form is None:
        return None, (None, None, None)
    query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    check("authorization request uses PKCE (S256) and an https callback",
          query.get("code_challenge_method") == ["S256"] and query.get("redirect_uri") == [APP + "/oidc/callback/"])
    check("Keycloak login form posts over https", login_form["action"].startswith(KEYCLOAK + "/"))
    fields = dict(login_form["inputs"], username=username, password=password)
    status, url, html = browser.request(login_form["action"], fields, referer=url)
    # Phase 9: authenticator code (or a temporary enrolment) for accounts that need MFA.
    status, url, html = MFA.complete(browser, username, status, url, html, allow_enrolment=MFA.temporary)
    return browser, (status, url, html)


def has_salary(html):
    return 'data-sensitive="salary-history"' in html


def cookie_checks(browser, name):
    app_cookies = browser.cookies_for(APP_HOST)
    session = next((c for c in app_cookies if c.name == "__Host-bp_session"), None)
    check(f"{name}: session cookie is __Host-, Secure and HttpOnly",
          session is not None and session.secure and session.has_nonstandard_attr("HttpOnly"),
          [c.name for c in app_cookies])
    check(f"{name}: every BluePortal cookie is Secure", app_cookies and all(c.secure for c in app_cookies),
          [(c.name, c.secure) for c in app_cookies])
    kc_cookies = browser.cookies_for(SSO_HOST)
    check(f"{name}: every Keycloak cookie is Secure", kc_cookies and all(c.secure for c in kc_cookies),
          [(c.name, c.secure) for c in kc_cookies])
    probe = urllib.request.Request(f"http://{APP_HOST}/employees/")
    browser.jar.add_cookie_header(probe)
    check(f"{name}: no cookie would be sent over plain http", not probe.has_header("Cookie"))


def sign_out(browser, name):
    status, url, html = browser.get("/employees/")
    token = next((f["inputs"].get("csrfmiddlewaretoken") for f in browser.forms(html)
                  if f["action"] == "/accounts/logout/"), None)
    check(f"{name}: sign-out form carries a CSRF token", bool(token))
    status, url, html = browser.request(APP + "/accounts/logout/", {"csrfmiddlewaretoken": token or ""},
                                        referer=APP + "/employees/")
    check(f"{name}: sign-out returns to the signed-out page via Keycloak",
          url.startswith(APP + "/accounts/logged-out/") and "You are signed out" in html, url)
    status, url, html = browser.get("/employees/")
    check(f"{name}: BluePortal session is gone", url.startswith(APP + "/accounts/login/"), url)
    status, url, html = browser.get("/oidc/authenticate/?next=/employees/")
    check(f"{name}: Keycloak SSO session is gone (login form shown again)",
          url.startswith(KEYCLOAK + "/") and 'id="kc-form-login"' in html, url)


def main():
    accounts = {
        "employee.demo": ENV.get("BLUEPORTAL_DEMO_EMPLOYEE_PASSWORD"),
        "hr.demo": ENV.get("BLUEPORTAL_DEMO_HR_PASSWORD"),
        "admin.demo": ENV.get("BLUEPORTAL_DEMO_ADMIN_PASSWORD"),
    }
    if not all(accounts.values()):
        sys.exit("Demo passwords are missing from .env (run scripts/new-env.ps1).")

    print(f"BluePortal {APP}  |  Keycloak {KEYCLOAK}  |  CA {CA_FILE.name}\n")
    transport_checks()

    print("\n[wrong password]")
    browser, (status, url, html) = sign_in("employee.demo", "definitely-not-the-password")
    check("wrong password is refused by Keycloak",
          url and url.startswith(KEYCLOAK) and "Invalid username or password" in html, url)
    check("no BluePortal session was created", browser.get("/employees/")[1].startswith(APP + "/accounts/login/"))

    print("\n[employee.demo - Georgi Facello #10001, role: employee]")
    browser, (status, url, html) = sign_in("employee.demo", accounts["employee.demo"])
    check("signed in and returned to the requested page", status == 200 and url == APP + "/employees/", url)
    check("employee: password only, no second factor asked (Phase 9)", not mfa_steps("employee.demo"),
          mfa_steps("employee.demo"))
    check("top bar shows the signed-in employee and role", "Georgi Facello" in html and ">Employee<" in html)
    cookie_checks(browser, "employee.demo")
    status, url, html = browser.get("/")
    check("home page is the employee's own profile", url == APP + "/employees/10001/", url)
    check("sees OWN salary history (88,958)", has_salary(html) and "88,958" in html)
    status, url, html = browser.get("/employees/110228/")
    check("cannot see another employee's salary", status == 200 and not has_salary(html) and "data-restricted" in html)
    check("cannot open administration (403)", browser.get("/administration/")[0] == 403)
    check("cannot open the audit log (403)", browser.get("/administration/audit/")[0] == 403)
    sign_out(browser, "employee.demo")

    print("\n[hr.demo - Karsten Sigstam #110228, roles: employee + hr]")
    browser, (status, url, html) = sign_in("hr.demo", accounts["hr.demo"], next_path="/")
    check("signed in to the HR dashboard", status == 200 and "Current workforce" in html, url)
    check("HR: a second factor was required after the password (Phase 9)",
          bool(mfa_steps("hr.demo") & {"configure-totp", "otp"}), mfa_steps("hr.demo"))
    status, url, html = browser.get("/employees/10001/")
    check("sees ANOTHER employee's salary history (Georgi: 88,958)", has_salary(html) and "88,958" in html)
    check("sees date of birth and gender", "Personal details" in html and "Male" in html)
    check("cannot open administration (403)", browser.get("/administration/")[0] == 403)
    sign_out(browser, "hr.demo")

    print("\n[admin.demo - Lucien Rosenbaum #10046, role: admin]")
    browser, (status, url, html) = sign_in("admin.demo", accounts["admin.demo"], next_path="/administration/")
    check("signed in to administration", status == 200 and "Role permissions" in html, url)
    check("administrator: a second factor was required after the password (Phase 9)",
          bool(mfa_steps("admin.demo") & {"configure-totp", "otp"}), mfa_steps("admin.demo"))
    status, url, html = browser.get("/administration/audit/")
    check("audit log shows the other demo sign-ins",
          "employee.demo" in html and "hr.demo" in html and "employee_sensitive.view" in html)
    status, url, html = browser.get("/employees/10001/")
    check("CANNOT see salary history without the HR role", status == 200 and not has_salary(html))
    status, url, html = browser.get("/employees/10046/")
    check("cannot see salary even on own record (no employee role)", not has_salary(html))
    status, url, html = browser.get("/")
    check("can see the HR dashboard (aggregate statistics only)", "Current workforce" in html)
    sign_out(browser, "admin.demo")

    passed = sum(results)
    print(f"\nRESULT: {passed}/{len(results)} checks passed")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
