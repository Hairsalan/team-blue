"""
Live check of role-based multi-factor authentication (Phase 9), over HTTPS
through Caddy, with real Keycloak sign-ins in fresh sessions.

    python scripts\\sso\\verify-mfa.py

Creates TEMPORARY Keycloak users (random passwords) and deletes them at the end,
including their BluePortal accounts:
    mfa-test.employee   employee                 (employee number 10020)
    mfa-test.hr         employee + hr            (10021, Jenkins developer)
    mfa-test.admin      admin                    (Jenkins administrator)
Their authenticator secrets and recovery codes exist only in this process's
memory (never printed or stored). The demo accounts are only checked up to
their MFA step; this script never enrols them.

Needs the stack running with Jenkins: docker compose --profile ci up -d
Requires KEYCLOAK_ADMIN_PASSWORD in .env (used for the temporary users only).
"""

import importlib.util
import json
import re
import secrets
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
spec = importlib.util.spec_from_file_location("verify_sso", HERE / "verify-sso.py")
sso = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sso)
sys.path.insert(0, str(HERE))
import mfa  # noqa: E402

check, APP, KEYCLOAK, ENV = sso.check, sso.APP, sso.KEYCLOAK, sso.ENV
JENKINS = f"https://{ENV.get('JENKINS_HOST', 'jenkins.blueportal.localhost')}"
REALM_URL = f"{KEYCLOAK}/realms/blueportal"

EMPLOYEE, HR, ADMIN = "mfa-test.employee", "mfa-test.hr", "mfa-test.admin"
PASSWORDS = {name: secrets.token_urlsafe(18) for name in (EMPLOYEE, HR, ADMIN)}
solver = mfa.MfaSolver(prompt=False)      # in-memory secrets of the temporary users


# ----------------------------------------------------------------------------- helpers
def start_url(app):
    return f"{APP}/oidc/authenticate/?next=/" if app == "portal" else f"{JENKINS}/securityRealm/commenceLogin?from=%2F"


def password_step(username, password, app="portal", browser=None):
    """Fresh session (unless a browser is given) up to the page after the password."""
    browser = browser or sso.Browser()
    status, url, html = browser.request(start_url(app))
    login = mfa.form(browser, html, "kc-form-login")
    if login is None:                       # an existing SSO session: no login form at all
        return browser, (status, url, html)
    return browser, browser.request(login["action"], dict(login["inputs"], username=username, password=password),
                                    referer=url)


def kind(browser, html):
    return mfa.page_kind(browser, html)


def signed_in_portal(browser):
    status, url, html = browser.request(APP + "/employees/")
    return status == 200 and url.startswith(APP + "/employees/")


def jenkins_who(browser):
    status, url, body = browser.request(JENKINS + "/whoAmI/api/json")
    return json.loads(body) if status == 200 else {}


def otp_login(browser, url, html, username):
    return mfa.submit(browser, url, html, "kc-otp-login-form", otp=solver.code_for(username))


def recovery_login(browser, url, html, code):
    status, url, html = mfa.try_another_way(browser, url, html, "Recovery")
    f = mfa.form(browser, html, "kc-recovery-code-login-form")
    field = next((name for name in f["inputs"] if "recovery" in name.lower()), "recoveryCodeInput") if f else None
    if f is None:
        return status, url, html, False
    return (*mfa.submit(browser, url, html, "kc-recovery-code-login-form", **{field: code}), True)


def password_grant(username, password, otp=None):
    """Status of a password grant (realm client admin-cli) and Keycloak's error text, if any."""
    data = {"grant_type": "password", "client_id": "admin-cli", "username": username, "password": password}
    if otp:
        data["totp"] = otp
    try:
        with urllib.request.urlopen(f"{REALM_URL}/protocol/openid-connect/token", data=urllib.parse.urlencode(data).encode(),
                                    context=sso.TLS, timeout=30) as response:
            return response.status, ""
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}").get("error_description", "")


def remove_blueportal_accounts():
    code = ("from django.contrib.auth import get_user_model; "
            "n = get_user_model().objects.filter(username__startswith='mfa-test.').delete()[0]; print(n)")
    result = subprocess.run(["docker", "compose", "exec", "-T", "app", "python", "manage.py", "shell", "-c", code],
                            cwd=ROOT, capture_output=True, text=True)
    return result.returncode == 0


# ----------------------------------------------------------------------------- checks
def configuration(admin):
    print("[Keycloak configuration]")
    realm = admin.call("GET", "")
    check("realm uses the BluePortal MFA flows (browser + password grant)",
          (realm["browserFlow"], realm["directGrantFlow"]) == ("blueportal-browser", "blueportal-direct-grant"),
          (realm["browserFlow"], realm["directGrantFlow"]))
    names = {r: {c["name"] for c in admin.call("GET", f"/roles/{r}/composites") or []} for r in ("employee", "hr", "admin")}
    check("role mfa-required is part of hr and admin, never employee",
          "mfa-required" in names["hr"] and "mfa-required" in names["admin"] and "mfa-required" not in names["employee"], names)
    check("TOTP policy: 6 digits, 30 s, HmacSHA1, a code can be used only once",
          (realm["otpPolicyType"], realm["otpPolicyDigits"], realm["otpPolicyPeriod"], realm["otpPolicyAlgorithm"],
           realm["otpPolicyCodeReusable"]) == ("totp", 6, 30, "HmacSHA1", False))
    actions = {a["alias"]: a["enabled"] for a in admin.call("GET", "/authentication/required-actions")}
    check("enrolment actions enabled (authenticator setup, recovery codes)",
          actions.get("CONFIGURE_TOTP") and actions.get("CONFIGURE_RECOVERY_AUTHN_CODES"))
    admin.realm = "master"
    master = admin.call("GET", "")
    admin.realm = "blueportal"
    check("master realm (Keycloak's own administrator) is unchanged", master["browserFlow"] == "browser", master["browserFlow"])


def employee_checks():
    print("\n[employee: password only]")
    browser, (status, url, html) = password_step(EMPLOYEE, PASSWORDS[EMPLOYEE])
    check("employee signs in with username and password only (no OTP page)",
          kind(browser, html) is None and signed_in_portal(browser), url)
    status, url, _ = browser.request(APP + "/requests/manage/")
    check("employee permissions unchanged (HR ticket management: 403)", status == 403)


def hr_enrolment(admin):
    print("\n[HR: first sign-in forces enrolment]")
    browser, (status, url, html) = password_step(HR, PASSWORDS[HR])
    check("after the password, Keycloak shows the authenticator setup with a QR code",
          kind(browser, html) == "configure-totp" and 'id="kc-totp-secret' in html, url)
    check("not signed in to BluePortal before enrolment is finished", not signed_in_portal(browser))
    status, url, html = browser.request(start_url("portal"))
    login = mfa.form(browser, html, "kc-form-login")
    if login is not None:
        status, url, html = browser.request(login["action"], dict(login["inputs"], username=HR, password=PASSWORDS[HR]),
                                            referer=url)
    check("starting the sign-in again leads back to the setup (cannot be skipped)",
          kind(browser, html) == "configure-totp" and not signed_in_portal(browser))
    status, url, html = browser.request(start_url("portal"))
    login = mfa.form(browser, html, "kc-form-login")
    if login is not None:
        status, url, html = browser.request(login["action"], dict(login["inputs"], username=HR, password=PASSWORDS[HR]),
                                            referer=url)
    status, url, html = mfa.submit(browser, url, html, "kc-totp-settings-form", totp="000000", userLabel="check")
    check("a wrong code is refused during setup", kind(browser, html) == "configure-totp" and "nvalid" in html)
    secret = mfa.form(browser, html, "kc-totp-settings-form")["inputs"]["totpSecret"].encode()
    solver.secrets[HR] = secret
    status, url, html = mfa.submit(browser, url, html, "kc-totp-settings-form",
                                   totp=solver.code_for(HR), userLabel="BluePortal check")
    codes = mfa.recovery_codes_on_page(html)
    check("after a valid code: recovery codes are shown once and must be confirmed",
          kind(browser, html) == "recovery-setup" and len(codes) == 12, len(codes))
    solver.recovery[HR] = codes
    status, url, html = mfa.submit(browser, url, html, "kc-recovery-codes-settings-form",
                                   kcRecoveryCodesConfirmationCheck="on")
    check("enrolment complete: signed in to BluePortal", signed_in_portal(browser), url)
    check("Keycloak now stores an authenticator and recovery codes for the user",
          admin.credential_types(HR) == ["otp", "password", "recovery-authn-codes"], admin.credential_types(HR))
    check("HR permissions unchanged (ticket management 200, salary visible, administration 403)",
          browser.request(APP + "/requests/manage/")[0] == 200
          and sso.has_salary(browser.request(APP + "/employees/10001/")[2])
          and browser.request(APP + "/administration/")[0] == 403)


def hr_sign_in():
    print("\n[HR: fresh sign-in]")
    browser, (status, url, html) = password_step(HR, PASSWORDS[HR])
    check("after the password, the authenticator code is required (no new setup)", kind(browser, html) == "otp", url)
    status, url, html = mfa.submit(browser, url, html, "kc-otp-login-form", otp="000000")
    check("a wrong code is refused", kind(browser, html) == "otp" and not signed_in_portal(browser))
    status, url, html = otp_login(browser, url, html, HR)
    check("a valid code signs the user in", signed_in_portal(browser), url)
    status, url, html = browser.request(start_url("jenkins"))
    who = jenkins_who(browser)
    check("same Keycloak session: Jenkins sign-in without password or code again",
          mfa.form(browser, html, "kc-form-login") is None and kind(browser, html) is None
          and who.get("name") == HR and "jenkins-developer" in who.get("authorities", []), who.get("name"))


def hr_recovery_codes():
    print("\n[HR: recovery codes]")
    first, second = solver.recovery[HR][0], solver.recovery[HR][1]
    browser, (status, url, html) = password_step(HR, PASSWORDS[HR])
    status, url, html, shown = recovery_login(browser, url, html, first)
    check("'Try another way' offers a recovery code, and a recovery code signs in",
          shown and signed_in_portal(browser), url)
    browser, (status, url, html) = password_step(HR, PASSWORDS[HR])
    status, url, html, shown = recovery_login(browser, url, html, first)
    check("a used recovery code is refused (single use)", shown and not signed_in_portal(browser))
    f = mfa.form(browser, html, "kc-recovery-code-login-form")
    field = next((n for n in f["inputs"] if "recovery" in n.lower()), "recoveryCodeInput")
    status, url, html = mfa.submit(browser, url, html, "kc-recovery-code-login-form", **{field: second})
    check("the next unused recovery code works", signed_in_portal(browser), url)


def recovery_regeneration(admin):
    print("\n[HR: new recovery codes (documented procedure)]")
    old_unused = solver.recovery[HR][2]
    user_id = admin.user_id(HR)
    admin.call("PUT", f"/users/{user_id}", {"requiredActions": ["CONFIGURE_RECOVERY_AUTHN_CODES"]})
    browser, (status, url, html) = password_step(HR, PASSWORDS[HR])
    status, url, html = otp_login(browser, url, html, HR)
    new_codes = mfa.recovery_codes_on_page(html)
    check("after the authenticator code, a new set of 12 recovery codes is shown",
          kind(browser, html) == "recovery-setup" and len(new_codes) == 12 and not set(new_codes) & set(solver.recovery[HR]))
    status, url, html = mfa.submit(browser, url, html, "kc-recovery-codes-settings-form",
                                   kcRecoveryCodesConfirmationCheck="on")
    solver.recovery[HR] = new_codes
    browser, (status, url, html) = password_step(HR, PASSWORDS[HR])
    status, url, html, shown = recovery_login(browser, url, html, old_unused)
    check("an unused code of the OLD set no longer works", shown and not signed_in_portal(browser))
    f = mfa.form(browser, html, "kc-recovery-code-login-form")
    field = next((n for n in f["inputs"] if "recovery" in n.lower()), "recoveryCodeInput")
    status, url, html = mfa.submit(browser, url, html, "kc-recovery-code-login-form", **{field: new_codes[0]})
    check("the first NEW code works", signed_in_portal(browser), url)


def admin_checks(admin):
    print("\n[administrator]")
    browser, (status, url, html) = password_step(ADMIN, PASSWORDS[ADMIN], app="jenkins")
    check("first sign-in through Jenkins also forces enrolment", kind(browser, html) == "configure-totp", url)
    status, url, html = solver.complete(browser, ADMIN, status, url, html)
    who = jenkins_who(browser)
    check("after enrolment: Jenkins administrator (jenkins-admin, /manage 200)",
          who.get("name") == ADMIN and "jenkins-admin" in who.get("authorities", [])
          and browser.request(JENKINS + "/manage/")[0] == 200, who.get("authorities"))
    status, url, html = browser.request(APP + "/oidc/authenticate/?next=/administration/")
    check("same session: BluePortal administration without another prompt",
          kind(browser, html) is None and browser.request(APP + "/administration/")[0] == 200, url)
    check("administrator still sees no salaries", not sso.has_salary(browser.request(APP + "/employees/10001/")[2]))
    browser, (status, url, html) = password_step(ADMIN, PASSWORDS[ADMIN])
    check("fresh sign-in: administrator must enter the authenticator code", kind(browser, html) == "otp", url)
    status, url, html = otp_login(browser, url, html, ADMIN)
    check("administrator signed in after the code", browser.request(APP + "/administration/")[0] == 200)


def role_changes(admin):
    print("\n[role changes]")
    admin.add_realm_role(EMPLOYEE, "hr")
    browser, (status, url, html) = password_step(EMPLOYEE, PASSWORDS[EMPLOYEE])
    check("employee who receives HR must set up MFA at the next sign-in", kind(browser, html) == "configure-totp", url)
    status, url, html = solver.complete(browser, EMPLOYEE, status, url, html)
    check("... and then has HR access", browser.request(APP + "/requests/manage/")[0] == 200)
    admin.remove_realm_role(EMPLOYEE, "hr")
    browser, (status, url, html) = password_step(EMPLOYEE, PASSWORDS[EMPLOYEE])
    check("after HR is removed, the user's own authenticator is still asked for (it stays configured)",
          kind(browser, html) == "otp", url)
    status, url, html = otp_login(browser, url, html, EMPLOYEE)
    check("... and HR access is gone (403)", browser.request(APP + "/requests/manage/")[0] == 403)
    admin.add_realm_role(ADMIN, "hr")
    browser, (status, url, html) = password_step(ADMIN, PASSWORDS[ADMIN])
    check("administrator who also receives HR stays subject to MFA", kind(browser, html) == "otp", url)
    status, url, html = otp_login(browser, url, html, ADMIN)
    check("... and gains HR access (salary visible) with administration kept",
          sso.has_salary(browser.request(APP + "/employees/10001/")[2]) and browser.request(APP + "/administration/")[0] == 200)
    admin.remove_realm_role(ADMIN, "hr")


def password_grants():
    print("\n[password grant (admin-cli) cannot bypass MFA]")
    status, error = password_grant(HR, PASSWORDS[HR])
    check("HR user without a code: refused", status in (400, 401), (status, error))
    status, error = password_grant(HR, PASSWORDS[HR], solver.code_for(HR))
    check("HR user with a valid code: accepted", status == 200, (status, error))
    status, error = password_grant(EMPLOYEE, PASSWORDS[EMPLOYEE])
    check("employee: password only, as before", status == 200, (status, error))


def demo_accounts():
    print("\n[demo accounts: expected behaviour (never enrolled by this script)]")
    browser, (status, url, html) = password_step("employee.demo", ENV["BLUEPORTAL_DEMO_EMPLOYEE_PASSWORD"])
    check("employee.demo: signs in with password only", kind(browser, html) is None and signed_in_portal(browser), url)
    for name, key in (("hr.demo", "HR"), ("admin.demo", "ADMIN")):
        browser, (status, url, html) = password_step(name, ENV[f"BLUEPORTAL_DEMO_{key}_PASSWORD"])
        step = kind(browser, html)
        check(f"{name}: a second factor is required after the password ({step})",
              step in ("configure-totp", "otp") and not signed_in_portal(browser), url)


def break_glass():
    print("\n[Jenkins break-glass administrator (no Keycloak, no MFA)]")
    browser = sso.Browser()
    status, url, html = browser.request(JENKINS + "/login?from=%2F")
    f = next((f for f in browser.forms(html) if "j_username" in f["inputs"]), None)
    if f:
        browser.request(urllib.parse.urljoin(url, f["action"]),
                        dict(f["inputs"], j_username=ENV.get("JENKINS_RECOVERY_USER", "jenkins-recovery"),
                             j_password=ENV["JENKINS_RECOVERY_PASSWORD"]), referer=url)
    check("break-glass account still signs in and administers Jenkins",
          jenkins_who(browser).get("name") == ENV.get("JENKINS_RECOVERY_USER", "jenkins-recovery")
          and browser.request(JENKINS + "/manage/")[0] == 200)


def main():
    admin = mfa.KeycloakAdmin(sso)
    try:
        admin.create_user(EMPLOYEE, PASSWORDS[EMPLOYEE], ["employee"], employee_number=10020, first="Mfa", last="Employee")
        admin.create_user(HR, PASSWORDS[HR], ["employee", "hr"], employee_number=10021, first="Mfa", last="Hr")
        admin.create_user(ADMIN, PASSWORDS[ADMIN], ["admin"], first="Mfa", last="Admin")
        admin.add_client_role(HR, "jenkins", "jenkins-developer")
        admin.add_client_role(ADMIN, "jenkins", "jenkins-admin")
        configuration(admin)
        employee_checks()
        hr_enrolment(admin)
        hr_sign_in()
        hr_recovery_codes()
        recovery_regeneration(admin)
        admin_checks(admin)
        password_grants()
        role_changes(admin)
        demo_accounts()
        break_glass()
    finally:
        for name in (EMPLOYEE, HR, ADMIN):
            admin.delete_user(name)
        solver.forget()
        cleaned = remove_blueportal_accounts()
        print(f"\nTemporary users deleted (Keycloak{' and BluePortal' if cleaned else '; BluePortal clean-up FAILED'}).")
    passed = sum(sso.results)
    print(f"RESULT: {passed}/{len(sso.results)} checks passed")
    sys.exit(0 if passed == len(sso.results) else 1)


if __name__ == "__main__":
    main()
