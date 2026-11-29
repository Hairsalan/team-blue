"""
End-to-end single sign-on check against the RUNNING BluePortal stack.

Behaves like a browser: follows the real redirects to Keycloak, submits the
Keycloak login form, returns through /oidc/callback/, checks what each role
may and may not see, then signs out (BluePortal + Keycloak) and confirms the
single sign-on session is really gone.

Uses only the Python standard library (nothing to install). Demo passwords
are read from .env and never printed.

    python scripts\\sso\\verify-sso.py
"""

import http.cookiejar
import re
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
APP = f"http://localhost:{ENV.get('APP_HOST_PORT', '8000')}"
KEYCLOAK = f"http://localhost:{ENV.get('KEYCLOAK_HOST_PORT', '8080')}"


class LocalhostCookiePolicy(http.cookiejar.DefaultCookiePolicy):
    """Browsers treat http://localhost as a secure context; do the same."""

    def return_ok_secure(self, cookie, request):
        return True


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


class Browser:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar(policy=LocalhostCookiePolicy())
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def request(self, url, data=None):
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        try:
            with self.opener.open(urllib.request.Request(url, data=body), timeout=30) as response:
                return response.status, response.geturl(), response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as error:
            return error.code, error.geturl(), error.read().decode("utf-8", "replace")

    def get(self, path):
        return self.request(path if path.startswith("http") else APP + path)

    def forms(self, html):
        parser = FormParser()
        parser.feed(html)
        return parser.forms


results = []


def check(label, condition, detail=""):
    results.append(bool(condition))
    print(f"  {'PASS' if condition else 'FAIL'}  {label}{'' if condition else '  -> ' + detail}")


def sign_in(username, password, next_path="/employees/"):
    browser = Browser()
    status, url, html = browser.get(next_path)
    check("unauthenticated request is sent to the BluePortal sign-in page",
          url.startswith(APP + "/accounts/login/") and "Sign in with BluePortal SSO" in html, url)
    status, url, html = browser.get("/oidc/authenticate/?" + urllib.parse.urlencode({"next": next_path}))
    login_form = next((f for f in browser.forms(html) if f["id"] == "kc-form-login"), None)
    check("redirected to the Keycloak login form", url.startswith(KEYCLOAK) and login_form is not None, url)
    if login_form is None:
        return None, None
    query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    check("authorization request uses PKCE (S256)", query.get("code_challenge_method") == ["S256"])
    fields = dict(login_form["inputs"], username=username, password=password)
    status, url, html = browser.request(login_form["action"], fields)
    return browser, (status, url, html)


def has_salary(html):
    return 'data-sensitive="salary-history"' in html


def sign_out(browser, name):
    status, url, html = browser.get("/employees/")
    token = next((f["inputs"].get("csrfmiddlewaretoken") for f in browser.forms(html)
                  if f["action"] == "/accounts/logout/"), None)
    check(f"{name}: sign-out form carries a CSRF token", bool(token))
    status, url, html = browser.request(APP + "/accounts/logout/", {"csrfmiddlewaretoken": token or ""})
    check(f"{name}: sign-out returns to the signed-out page via Keycloak",
          url.startswith(APP + "/accounts/logged-out/") and "You are signed out" in html, url)
    status, url, html = browser.get("/employees/")
    check(f"{name}: BluePortal session is gone", url.startswith(APP + "/accounts/login/"), url)
    status, url, html = browser.get("/oidc/authenticate/?next=/employees/")
    check(f"{name}: Keycloak SSO session is gone (login form shown again)",
          url.startswith(KEYCLOAK) and 'id="kc-form-login"' in html, url)


def main():
    accounts = {
        "employee.demo": ENV.get("BLUEPORTAL_DEMO_EMPLOYEE_PASSWORD"),
        "hr.demo": ENV.get("BLUEPORTAL_DEMO_HR_PASSWORD"),
        "admin.demo": ENV.get("BLUEPORTAL_DEMO_ADMIN_PASSWORD"),
    }
    if not all(accounts.values()):
        sys.exit("Demo passwords are missing from .env (run scripts/new-env.ps1).")

    print(f"BluePortal {APP}  |  Keycloak {KEYCLOAK}\n")

    print("[wrong password]")
    browser, (status, url, html) = sign_in("employee.demo", "definitely-not-the-password")
    check("wrong password is refused by Keycloak", url.startswith(KEYCLOAK) and "Invalid username or password" in html, url)
    check("no BluePortal session was created", browser.get("/employees/")[1].startswith(APP + "/accounts/login/"))

    print("\n[employee.demo - Georgi Facello #10001, role: employee]")
    browser, (status, url, html) = sign_in("employee.demo", accounts["employee.demo"])
    check("signed in and returned to the requested page", status == 200 and url == APP + "/employees/", url)
    check("top bar shows the signed-in employee and role", "Georgi Facello" in html and ">Employee<" in html)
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
    status, url, html = browser.get("/employees/10001/")
    check("sees ANOTHER employee's salary history (Georgi: 88,958)", has_salary(html) and "88,958" in html)
    check("sees date of birth and gender", "Personal details" in html and "Male" in html)
    check("cannot open administration (403)", browser.get("/administration/")[0] == 403)
    sign_out(browser, "hr.demo")

    print("\n[admin.demo - Lucien Rosenbaum #10046, role: admin]")
    browser, (status, url, html) = sign_in("admin.demo", accounts["admin.demo"], next_path="/administration/")
    check("signed in to administration", status == 200 and "Role permissions" in html, url)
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
