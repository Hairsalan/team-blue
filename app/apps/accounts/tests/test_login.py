"""Sign-in, sign-out and session behaviour (Keycloak OpenID Connect)."""

import time
from urllib.parse import parse_qs, urlparse

from django.conf import settings
from django.contrib.auth import get_user_model
from apps.core.testing import SecureClient
from django.urls import reverse

from apps.accounts.models import UserProfile
from apps.accounts.roles import GROUP_NAMES
from apps.audit.models import AuditEvent
from apps.hr.tests.base import HRTestCase

from .oidc import OIDCFlow, claims_for

User = get_user_model()
LOGIN_FAILED = settings.LOGIN_REDIRECT_URL_FAILURE

PROTECTED_URLS = [
    "/", "/employees/", "/employees/10001/", "/departments/", "/departments/d005/",
    "/administration/", "/administration/users/", "/administration/audit/", "/accounts/me/",
]


def group_names(user):
    return set(user.groups.values_list("name", flat=True))


class AnonymousAccessTests(HRTestCase):
    def setUp(self):
        super().setUp()
        self.client = SecureClient()  # not signed in

    def test_unauthenticated_visitors_are_redirected_to_login(self):
        for url in PROTECTED_URLS:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302, url)
            self.assertTrue(response["Location"].startswith("/accounts/login/?next="), (url, response["Location"]))

    def test_no_employee_data_reaches_anonymous_visitors(self):
        response = self.client.get("/employees/10001/", follow=True)
        self.assertNotContains(response, "Georgi")
        self.assertTemplateUsed(response, "accounts/login.html")

    def test_login_page_and_public_endpoints(self):
        response = self.client.get(reverse("accounts:login"), {"next": "/employees/"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Sign in with BluePortal SSO")
        self.assertContains(response, "/oidc/authenticate/?next=%2Femployees%2F")
        self.assertEqual(self.client.get("/healthz/").status_code, 200)
        self.assertEqual(self.client.get(reverse("accounts:logged_out")).status_code, 200)

    def test_login_page_rejects_external_next_url(self):
        response = self.client.get(reverse("accounts:login"), {"next": "https://evil.example/steal"})
        self.assertNotContains(response, "evil.example")

    def test_expired_session_message(self):
        # Browser had a session (marker cookie) whose server-side session is gone.
        self.client.cookies["bp_auth_hint"] = "1"
        self.client.cookies[settings.SESSION_COOKIE_NAME] = "stale-session-key"
        response = self.client.get("/employees/", follow=True)
        self.assertContains(response, "Your session has ended")
        # Shown once, and never for a first visit.
        fresh = SecureClient().get("/employees/", follow=True)
        self.assertNotContains(fresh, "Your session has ended")


class SignInTests(HRTestCase):
    def setUp(self):
        super().setUp()
        self.client = SecureClient()
        self.flow = OIDCFlow(self.client)

    def test_authorization_request_uses_pkce_state_and_nonce(self):
        params = self.flow.start()
        self.assertEqual(params["client_id"], settings.OIDC_RP_CLIENT_ID)
        self.assertEqual(params["response_type"], "code")
        self.assertEqual(params["code_challenge_method"], "S256")
        self.assertGreaterEqual(len(params["code_challenge"]), 43)
        self.assertGreaterEqual(len(params["state"]), 32)
        self.assertGreaterEqual(len(params["nonce"]), 32)
        self.assertTrue(params["redirect_uri"].endswith("/oidc/callback/"))

    def test_employee_login(self):
        response = self.flow.sign_in(claims_for("employee.demo", ["employee"], 10001), next_url="/employees/")
        self.assertRedirects(response, "/employees/", fetch_redirect_response=False)
        user = User.objects.get(username="employee.demo")
        self.assertEqual(group_names(user), {GROUP_NAMES["employee"]})
        self.assertEqual(user.bp_profile.emp_no, 10001)
        self.assertEqual(user.bp_profile.keycloak_sub, "kc-sub-employee.demo")
        self.assertFalse(user.has_usable_password())  # no password login in BluePortal
        # The token request carried the PKCE verifier and our exact redirect URI.
        token_request = self.flow.token_requests[0]
        self.assertIn("code_verifier", token_request)
        self.assertTrue(token_request["redirect_uri"].endswith("/oidc/callback/"))
        # Home page for an employee is their own profile.
        self.assertRedirects(self.client.get("/"), "/accounts/me/", fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/accounts/me/"), "/employees/10001/", fetch_redirect_response=False)
        self.assertTrue(AuditEvent.objects.filter(category="auth", action="login", outcome="success",
                                                  actor_username="employee.demo").exists())

    def test_hr_login(self):
        self.flow.sign_in(claims_for("hr.demo", ["employee", "hr"], 10002))
        user = User.objects.get(username="hr.demo")
        self.assertEqual(group_names(user), {GROUP_NAMES["employee"], GROUP_NAMES["hr"]})
        self.assertTrue(user.has_perm("hr.view_salary_history"))
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Current workforce")

    def test_admin_login(self):
        self.flow.sign_in(claims_for("admin.demo", ["admin"], 10003))
        user = User.objects.get(username="admin.demo")
        self.assertEqual(group_names(user), {GROUP_NAMES["admin"]})
        self.assertEqual(self.client.get("/administration/").status_code, 200)
        self.assertFalse(user.has_perm("hr.view_salary_history"))

    def test_session_key_is_rotated_at_login(self):
        self.flow.start()
        before = self.client.session.session_key
        self.flow.finish(claims_for("employee.demo", ["employee"], 10001))
        self.assertNotEqual(self.client.session.session_key, before)

    def test_external_next_url_is_ignored(self):
        response = self.flow.sign_in(claims_for("employee.demo", ["employee"], 10001),
                                     next_url="https://evil.example/")
        self.assertNotIn("evil.example", response["Location"])

    def test_unknown_keycloak_roles_are_ignored_and_privileged_flags_never_set(self):
        self.flow.sign_in(claims_for("employee.demo", ["employee", "offline_access", "superuser"], 10001))
        user = User.objects.get(username="employee.demo")
        self.assertEqual(group_names(user), {GROUP_NAMES["employee"]})
        self.assertFalse(user.is_staff or user.is_superuser)

    def test_mfa_required_role_in_the_claim_changes_no_permission(self):
        # Phase 9: Keycloak expands the composite roles, so HR and admin tokens
        # also carry "mfa-required". BluePortal ignores it: same groups, same access.
        self.flow.sign_in(claims_for("hr.demo", ["employee", "hr", "mfa-required"], 10002))
        user = User.objects.get(username="hr.demo")
        self.assertEqual(group_names(user), {GROUP_NAMES["employee"], GROUP_NAMES["hr"]})
        self.assertTrue(user.has_perm("hr.view_salary_history"))
        self.assertEqual(self.client.get("/administration/").status_code, 403)
        self.client.post(reverse("accounts:logout"))
        OIDCFlow(self.client).sign_in(claims_for("admin.demo", ["admin", "mfa-required"], 10003))
        admin = User.objects.get(username="admin.demo")
        self.assertEqual(group_names(admin), {GROUP_NAMES["admin"]})
        self.assertFalse(admin.has_perm("hr.view_salary_history"))
        self.assertFalse(admin.is_staff or admin.is_superuser)

    def test_mfa_required_alone_grants_no_access(self):
        self.flow.sign_in(claims_for("someone", ["mfa-required"], None))
        self.assertFalse(User.objects.filter(username="someone", groups__isnull=False).exists())
        self.assertNotEqual(self.client.get("/employees/").status_code, 200)

    def test_roles_are_resynchronised_at_every_sign_in(self):
        self.flow.sign_in(claims_for("hr.demo", ["employee", "hr"], 10002))
        self.client.post(reverse("accounts:logout"))
        OIDCFlow(self.client).sign_in(claims_for("hr.demo", ["employee"], 10002))  # HR role removed in Keycloak
        user = User.objects.get(username="hr.demo")
        self.assertEqual(group_names(user), {GROUP_NAMES["employee"]})
        self.assertFalse(user.has_perm("hr.view_salary_history"))
        self.assertTrue(AuditEvent.objects.filter(action="roles_changed", actor_username="hr.demo").exists())

    def test_account_recreated_in_keycloak_is_relinked_and_audited(self):
        # e.g. after a Keycloak reset: same username and employee number, new subject id.
        self.flow.sign_in(claims_for("employee.demo", ["employee"], 10001, sub="old-subject"))
        self.client.post(reverse("accounts:logout"))
        response = OIDCFlow(self.client).sign_in(claims_for("employee.demo", ["employee"], 10001, sub="new-subject"))
        self.assertRedirects(response, "/employees/", fetch_redirect_response=False)
        self.assertEqual(User.objects.filter(username="employee.demo").count(), 1)
        self.assertEqual(UserProfile.objects.get(user__username="employee.demo").keycloak_sub, "new-subject")
        self.assertTrue(AuditEvent.objects.filter(action="identity_relinked", actor_username="employee.demo").exists())

    def test_returning_user_is_matched_by_keycloak_subject(self):
        self.flow.sign_in(claims_for("employee.demo", ["employee"], 10001))
        self.client.post(reverse("accounts:logout"))
        OIDCFlow(self.client).sign_in(claims_for("employee.demo", ["employee"], 10001))
        self.assertEqual(User.objects.filter(username="employee.demo").count(), 1)


class RejectedSignInTests(HRTestCase):
    """Invalid identities are refused, explained to the user, and audited."""

    def setUp(self):
        super().setUp()
        self.client = SecureClient()
        self.flow = OIDCFlow(self.client)

    def assertRejected(self, response, reason, username=None):
        self.assertRedirects(response, LOGIN_FAILED, fetch_redirect_response=False)
        self.assertFalse(self.client.session.get("_auth_user_id"))
        event = AuditEvent.objects.filter(category="auth", action="login", outcome="denied").latest("id")
        self.assertEqual(event.detail["reason"], reason)
        if username:
            self.assertFalse(User.objects.filter(username=username).exists())
        return event

    def test_unknown_employee_number_is_rejected(self):
        response = self.flow.sign_in(claims_for("ghost.user", ["employee"], 99999))
        self.assertRejected(response, "unknown_employee", "ghost.user")
        page = self.client.get(LOGIN_FAILED)
        self.assertContains(page, "employee number that does not exist")

    def test_non_numeric_employee_number_is_rejected(self):
        response = self.flow.sign_in(claims_for("bad.mapping", ["employee"], "10001; DROP TABLE"))
        self.assertRejected(response, "invalid_mapping", "bad.mapping")

    def test_employee_role_requires_a_mapping(self):
        response = self.flow.sign_in(claims_for("unmapped", ["employee"]))
        self.assertRejected(response, "missing_mapping", "unmapped")

    def test_employee_number_cannot_be_claimed_by_a_second_account(self):
        self.flow.sign_in(claims_for("employee.demo", ["employee"], 10001))
        self.client.post(reverse("accounts:logout"))
        response = OIDCFlow(self.client).sign_in(claims_for("impostor", ["employee"], 10001))
        self.assertRejected(response, "duplicate_mapping", "impostor")

    def test_account_without_bluePortal_role_is_rejected(self):
        response = self.flow.sign_in(claims_for("no.role", ["offline_access"], 10001))
        self.assertRejected(response, "no_role", "no.role")

    def test_token_from_wrong_issuer_is_rejected(self):
        response = self.flow.sign_in(claims_for("employee.demo", ["employee"], 10001),
                                     id_token_claims={"iss": "http://attacker.example/realms/blueportal"})
        self.assertRejected(response, "token_invalid", "employee.demo")

    def test_token_for_another_client_is_rejected(self):
        response = self.flow.sign_in(claims_for("employee.demo", ["employee"], 10001),
                                     id_token_claims={"aud": "some-other-client", "azp": "some-other-client"})
        self.assertRejected(response, "token_invalid", "employee.demo")

    def test_userinfo_for_a_different_subject_is_rejected(self):
        claims = claims_for("employee.demo", ["employee"], 10001)
        response = self.flow.sign_in(claims, userinfo=dict(claims, sub="someone-else"))
        self.assertRejected(response, "token_invalid", "employee.demo")

    def test_disabled_user_cannot_sign_in(self):
        self.flow.sign_in(claims_for("employee.demo", ["employee"], 10001))
        self.client.post(reverse("accounts:logout"))
        User.objects.filter(username="employee.demo").update(is_active=False)
        response = OIDCFlow(self.client).sign_in(claims_for("employee.demo", ["employee"], 10001))
        self.assertRejected(response, "access_disabled")

    def test_callback_with_unknown_state_is_refused(self):
        self.flow.start()
        response = self.client.get(reverse("oidc_authentication_callback"), {"code": "x", "state": "forged-state"})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.client.session.get("_auth_user_id"))


class SessionTests(HRTestCase):
    def setUp(self):
        super().setUp()
        self.client = SecureClient()
        self.flow = OIDCFlow(self.client)
        self.flow.sign_in(claims_for("hr.demo", ["employee", "hr"], 10002))
        self.client.session.save()

    def test_logout_ends_django_and_keycloak_sessions(self):
        session = self.client.session
        session["oidc_id_token"] = "the-id-token"
        session.save()
        response = self.client.post(reverse("accounts:logout"))
        self.assertEqual(response.status_code, 302)
        location = urlparse(response["Location"])
        self.assertEqual(f"{location.scheme}://{location.netloc}{location.path}", settings.OIDC_OP_LOGOUT_ENDPOINT)
        query = {k: v[0] for k, v in parse_qs(location.query).items()}
        self.assertEqual(query["id_token_hint"], "the-id-token")
        self.assertEqual(query["client_id"], settings.OIDC_RP_CLIENT_ID)
        self.assertTrue(query["post_logout_redirect_uri"].endswith("/accounts/logged-out/"))
        self.assertFalse(self.client.session.get("_auth_user_id"))
        self.assertEqual(self.client.get("/employees/").status_code, 302)  # signed out
        self.assertTrue(AuditEvent.objects.filter(action="logout", actor_username="hr.demo").exists())

    def test_logout_requires_post(self):
        self.assertEqual(self.client.get(reverse("accounts:logout")).status_code, 405)
        self.assertEqual(self.client.get("/employees/").status_code, 200)  # still signed in

    def test_logout_is_csrf_protected(self):
        csrf_client = SecureClient(enforce_csrf_checks=True)
        csrf_client.cookies = self.client.cookies
        self.assertEqual(csrf_client.post(reverse("accounts:logout")).status_code, 403)
        self.assertEqual(self.client.get("/employees/").status_code, 200)

    def test_session_cookie_settings(self):
        response = self.client.get("/employees/")
        cookie = response.cookies[settings.SESSION_COOKIE_NAME]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertEqual(settings.SESSION_COOKIE_AGE, 3600)
        self.assertTrue(settings.SESSION_EXPIRE_AT_BROWSER_CLOSE)
        # Phase 4: HTTPS-only cookie with the __Host- prefix.
        self.assertTrue(cookie["secure"])
        self.assertTrue(settings.SESSION_COOKIE_NAME.startswith("__Host-"))

    def test_expired_sso_check_redirects_to_keycloak_silently(self):
        session = self.client.session
        session["oidc_id_token_expiration"] = time.time() - 1
        session.save()
        response = self.client.get("/employees/")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith(settings.OIDC_OP_AUTHORIZATION_ENDPOINT))
        self.assertIn("prompt=none", response["Location"])

    def test_keycloak_session_ended_signs_user_out(self):
        # Silent refresh comes back with "login_required" (Keycloak session expired).
        flow = OIDCFlow(self.client)
        flow.start()
        response = self.client.get(reverse("oidc_authentication_callback"),
                                   {"error": "login_required", "state": flow.auth_params["state"]}, follow=True)
        self.assertFalse(self.client.session.get("_auth_user_id"))
        self.assertContains(response, "single sign-on session has ended")

    def test_refresh_with_revoked_roles_signs_user_out(self):
        response = OIDCFlow(self.client).sign_in(claims_for("hr.demo", [], 10002))
        self.assertRedirects(response, LOGIN_FAILED, fetch_redirect_response=False)
        self.assertFalse(self.client.session.get("_auth_user_id"))
        self.assertTrue(AuditEvent.objects.filter(action="session_ended", actor_username="hr.demo").exists())

    def test_disabling_access_ends_existing_session_immediately(self):
        User.objects.filter(username="hr.demo").update(is_active=False)
        response = self.client.get("/employees/")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/accounts/login/"))

    def test_profile_mapping_is_not_editable_through_the_application(self):
        # No URL accepts an employee-number change; the only writer is the sign-in sync.
        for url in ("/accounts/me/", "/accounts/login/"):
            response = self.client.post(url, {"emp_no": 10001, "employee_number": 10001})
            self.assertIn(response.status_code, (403, 405), url)
        self.assertEqual(UserProfile.objects.get(user__username="hr.demo").emp_no, 10002)
