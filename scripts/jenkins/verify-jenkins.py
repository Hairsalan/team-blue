"""
Live checks of Jenkins (Phase 6) through Caddy over HTTPS, like a browser.

    python scripts\\jenkins\\verify-jenkins.py            # checks only
    python scripts\\jenkins\\verify-jenkins.py --build    # also starts the pipeline as hr.demo

Adapts to JENKINS_SECURITY_MODE in .env:
  local  recovery mode: only the break-glass account can sign in
  oidc   Keycloak single sign-on: admin.demo = administrator, hr.demo =
         developer (build), employee.demo = refused; break-glass still works

TLS verification is always on (certs/blueportal-local-ca.crt). Passwords are
read from .env and never printed. Reuses the helpers of scripts/sso/verify-sso.py.
"""

import importlib.util
import json
import sys
import time
import urllib.parse
from pathlib import Path

spec = importlib.util.spec_from_file_location("verify_sso", Path(__file__).parents[1] / "sso" / "verify-sso.py")
sso = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sso)
check, info, ENV, KEYCLOAK = sso.check, sso.info, sso.ENV, sso.KEYCLOAK

JENKINS_HOST = ENV.get("JENKINS_HOST", "jenkins.blueportal.localhost")
JENKINS = f"https://{JENKINS_HOST}"
MODE = ENV.get("JENKINS_SECURITY_MODE", "oidc")
RECOVERY_USER = ENV.get("JENKINS_RECOVERY_USER", "jenkins-recovery")
RECOVERY_PASSWORD = ENV["JENKINS_RECOVERY_PASSWORD"]
JOB = "/job/blueportal-pipeline/"


class Jenkins(sso.Browser):
    def get(self, path):
        return self.request(path if path.startswith("http") else JENKINS + path)

    def json(self, path):
        status, _, body = self.get(path)
        return status, (json.loads(body) if status == 200 else None)

    def crumb(self):
        status, data = self.json("/crumbIssuer/api/json")
        return {data["crumbRequestField"]: data["crumb"]} if data else {}

    def post(self, path, fields=None):
        return self.request(JENKINS + path, dict(fields or {}, **self.crumb()), referer=JENKINS + "/")


def who(browser):
    status, data = browser.json("/whoAmI/api/json")
    return data or {}


# ----------------------------------------------------------------- checks
def transport():
    print("[Jenkins transport security]")
    try:
        cert, version = sso.peer_certificate(JENKINS_HOST)
        names = [v for k, v in cert.get("subjectAltName", []) if k == "DNS"]
        check(f"{JENKINS_HOST}: certificate verified against the local CA ({version})", JENKINS_HOST in names, names)
    except OSError as exc:
        check(f"{JENKINS_HOST}: certificate verified against the local CA", False, exc)
    status, headers = sso.raw_status(f"http://{JENKINS_HOST}/login?from=%2F")
    check("http:// redirects to https://", status in (301, 308) and
          headers.get("Location", "") == f"{JENKINS}/login?from=%2F", (status, headers.get("Location")))
    status, headers = sso.raw_status(JENKINS + "/whoAmI/")
    check("HSTS is sent for Jenkins", "max-age=" in headers.get("Strict-Transport-Security", ""))
    for port, name in ((8080, "Jenkins/Keycloak HTTP"), (50000, "Jenkins TCP agent")):
        check(f"{name} port {port} is not reachable from the host (only via Caddy)", sso.port_closed(port))


def anonymous():
    print("\n[anonymous visitor]")
    browser = Jenkins()
    status, url, html = browser.get("/api/json")
    check("anonymous API access is refused", status in (401, 403), status)
    status, url, html = browser.get(JOB)
    check("anonymous cannot see the pipeline job", status in (401, 403, 404) and "blueportal-pipeline" not in url
          or status in (401, 403), (status, url))
    me = who(browser)
    check("an unauthenticated visitor is only 'anonymous'", me.get("name") == "anonymous"
          and not set(me.get("authorities", [])) - {"anonymous"}, me)


def recovery_login(password):
    """Break-glass sign-in through Jenkins' own login form (both modes)."""
    browser = Jenkins()
    status, url, html = browser.get("/login?from=%2F")
    form = next((f for f in browser.forms(html) if "j_username" in f["inputs"]), None)
    if form is None:
        return browser, None, url
    action = urllib.parse.urljoin(url, form["action"])
    fields = dict(form["inputs"], j_username=RECOVERY_USER, j_password=password)
    status, url, html = browser.request(action, fields, referer=url)
    return browser, action, url


def recovery_checks():
    print(f"\n[break-glass administrator '{RECOVERY_USER}' ({MODE} mode)]")
    browser, action, url = recovery_login(RECOVERY_PASSWORD)
    check("Jenkins login page offers the local username/password form", action is not None, url)
    me = who(browser)
    check("break-glass account signs in", me.get("name") == RECOVERY_USER and me.get("authenticated"), me)
    status, _, _ = browser.get("/manage/")
    check("break-glass account is a Jenkins administrator (/manage)", status == 200, status)
    session = next((c for c in browser.cookies_for(JENKINS_HOST) if c.name.startswith("JSESSIONID")), None)
    check("Jenkins session cookie is Secure and HttpOnly",
          session is not None and session.secure and session.has_nonstandard_attr("HttpOnly"),
          [(c.name, c.secure) for c in browser.cookies_for(JENKINS_HOST)])
    wrong, _, url = recovery_login(RECOVERY_PASSWORD + "-wrong")
    check("a wrong break-glass password is refused", who(wrong).get("name") != RECOVERY_USER, url)
    return browser


def keycloak_sign_in(username, password):
    browser = Jenkins()
    status, url, html = browser.get("/securityRealm/commenceLogin?from=%2F")
    form = next((f for f in browser.forms(html) if f["id"] == "kc-form-login"), None)
    query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    check(f"{username}: Jenkins sends the browser to the Keycloak login (client 'jenkins', PKCE S256, https callback)",
          url.startswith(KEYCLOAK + "/realms/blueportal/") and form is not None
          and query.get("client_id") == ["jenkins"] and query.get("code_challenge_method") == ["S256"]
          and query.get("redirect_uri") == [JENKINS + "/securityRealm/finishLogin"], url)
    if form is None:
        return browser, (status, url, html)
    fields = dict(form["inputs"], username=username, password=password)
    status, url, html = browser.request(form["action"], fields, referer=url)
    # Phase 9: second factor for accounts that need MFA (see verify-sso.py).
    return browser, sso.MFA.complete(browser, username, status, url, html, allow_enrolment=sso.MFA.temporary)


def oidc_checks(trigger_build):
    passwords = {name: ENV[f"BLUEPORTAL_DEMO_{key}_PASSWORD"]
                 for name, key in (("admin.demo", "ADMIN"), ("hr.demo", "HR"), ("employee.demo", "EMPLOYEE"))}

    print("\n[admin.demo: Jenkins administrator]")
    admin, (status, url, html) = keycloak_sign_in("admin.demo", passwords["admin.demo"])
    me = who(admin)
    check("admin.demo is signed in to Jenkins via Keycloak", me.get("name") == "admin.demo" and url.startswith(JENKINS),
          (me.get("name"), url))
    check("admin.demo receives the Keycloak role jenkins-admin", "jenkins-admin" in me.get("authorities", []),
          me.get("authorities"))
    check("admin.demo can administer Jenkins (/manage)", admin.get("/manage/")[0] == 200)
    status, node = admin.json("/computer/blueportal-docker/api/json")
    check("build agent 'blueportal-docker' is connected", node is not None and node.get("offline") is False,
          node and node.get("offline"))
    status, builtin = admin.json("/computer/(built-in)/api/json")
    check("the controller itself has 0 executors (no builds on the controller)",
          builtin is not None and builtin.get("numExecutors") == 0, builtin and builtin.get("numExecutors"))
    status, _, job_xml = admin.get(JOB + "config.xml")
    check("pipeline job uses the repository Jenkinsfile from main",
          status == 200 and "<scriptPath>Jenkinsfile</scriptPath>" in job_xml and "*/main" in job_xml
          and ENV.get("BLUEPORTAL_GIT_URL", "https://github.com/Hairsalan/team-blue.git") in job_xml, status)
    check("pipeline job polls the repository (SCM polling trigger)", "SCMTrigger" in job_xml and "<spec>" in job_xml)
    status, _, node_xml = admin.get("/computer/blueportal-docker/config.xml")
    check("Docker agent accepts only the blueportal-pipeline job (job restriction)",
          "RegexNameRestriction" in node_xml and "^blueportal-pipeline/part of .+$" in node_xml, status)
    status, _, sysinfo = admin.get("/manage/systemInfo")
    secrets = [ENV[k] for k in ("JENKINS_OIDC_CLIENT_SECRET", "JENKINS_RECOVERY_PASSWORD", "MYSQL_ROOT_PASSWORD",
                                "BLUEPORTAL_DB_PASSWORD", "KEYCLOAK_ADMIN_PASSWORD")]
    check("no secret appears on Jenkins' System Information page",
          status == 200 and not any(s and s in sysinfo for s in secrets), status)

    print("\n[hr.demo: Jenkins developer]")
    hr, (status, url, html) = keycloak_sign_in("hr.demo", passwords["hr.demo"])
    me = who(hr)
    check("hr.demo is signed in with the role jenkins-developer",
          me.get("name") == "hr.demo" and "jenkins-developer" in me.get("authorities", []), me.get("authorities"))
    status, _, job_html = hr.get(JOB)
    check("hr.demo can see the pipeline and start it ('Build Now')", status == 200 and "Build Now" in job_html, status)
    check("hr.demo cannot administer Jenkins (/manage is 403)", hr.get("/manage/")[0] == 403)
    check("hr.demo cannot change the job (configure is 403)", hr.get(JOB + "configure")[0] == 403)
    check("hr.demo cannot use the script console (403)", hr.get("/script")[0] == 403)
    check("hr.demo does not hold the jenkins-admin role", "jenkins-admin" not in me.get("authorities", []))

    print("\n[employee.demo: no Jenkins access]")
    employee, (status, url, html) = keycloak_sign_in("employee.demo", passwords["employee.demo"])
    me = who(employee)
    check("employee.demo is authenticated by Keycloak but has no Jenkins role",
          me.get("name") == "employee.demo" and not {"jenkins-admin", "jenkins-developer"} & set(me.get("authorities", [])),
          me)
    status, _, page = employee.get("/")
    check("employee.demo is refused (403, missing Overall/Read)", status == 403 and "Overall/Read" in page, status)
    check("employee.demo cannot see the pipeline job", employee.get(JOB)[0] in (403, 404))
    check("employee.demo cannot use the API", employee.get("/api/json")[0] == 403)

    if trigger_build:
        print("\n[manual build as hr.demo]")
        status, url, _ = hr.post(JOB + "build?delay=0sec")
        check("hr.demo starts the pipeline manually (queued)", status in (200, 201), status)

    print("\n[single sign-out]")
    status, url, html = admin.post("/logout")
    check("Jenkins sign-out goes through Keycloak and back to Jenkins",
          url.startswith(JENKINS + "/OicLogout") or url.startswith(JENKINS + "/"), url)
    check("Jenkins session is gone", who(admin).get("name") != "admin.demo")
    status, url, html = admin.get("/securityRealm/commenceLogin?from=%2F")
    check("Keycloak SSO session is gone (login form shown again)",
          url.startswith(KEYCLOAK + "/") and 'id="kc-form-login"' in html, url)


def main():
    info(f"Jenkins at {JENKINS}, security mode '{MODE}'")
    transport()
    anonymous()
    recovery_checks()
    if MODE == "oidc":
        oidc_checks("--build" in sys.argv)
    else:
        print("\n[recovery mode]")
        status, url, html = Jenkins().get("/securityRealm/commenceLogin?from=%2F")
        check("Keycloak sign-in is not active in recovery mode", not url.startswith(KEYCLOAK), url)

    passed = sum(sso.results)
    print(f"\nRESULT: {passed}/{len(sso.results)} checks passed")
    sys.exit(0 if passed == len(sso.results) else 1)


if __name__ == "__main__":
    main()
