"""Phase 4: HTTPS behind the Caddy reverse proxy."""

from urllib.parse import parse_qs, urlparse

import blueportal.settings as runtime
from django.conf import settings
from django.test import Client, RequestFactory, SimpleTestCase, override_settings
from django.urls import reverse

from apps.accounts.tests.oidc import OIDCFlow, claims_for
from apps.audit.services import _client_ip
from apps.core.testing import SecureClient
from apps.hr.tests.base import HRTestCase


def plain_http_client():
    """A request that did NOT come through Caddy's HTTPS listener."""
    return Client()


class HttpsRedirectTests(HRTestCase):
    def test_plain_http_is_redirected_to_https(self):
        response = plain_http_client().get("/employees/?q=geo")
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response["Location"], "https://testserver/employees/?q=geo")

    def test_forwarded_http_is_redirected(self):
        response = Client(HTTP_X_FORWARDED_PROTO="http").get("/accounts/login/")
        self.assertEqual(response.status_code, 301)
        self.assertTrue(response["Location"].startswith("https://"))

    def test_https_requests_are_served_without_redirect_loop(self):
        response = self.client.get("/employees/")  # signed-in SecureClient
        self.assertEqual(response.status_code, 200)
        self.assertEqual(SecureClient().get("/accounts/login/").status_code, 200)

    def test_internal_healthcheck_is_exempt_from_the_redirect(self):
        response = plain_http_client().get("/healthz/")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Strict-Transport-Security", response)

    def test_hsts_on_https_responses(self):
        response = self.client.get("/employees/")
        self.assertEqual(response["Strict-Transport-Security"], "max-age=31536000")


class SecureCookieTests(HRTestCase):
    def test_session_and_hint_cookies_after_sign_in(self):
        client = SecureClient()
        flow = OIDCFlow(client)
        flow.start()
        response = flow.finish(claims_for("employee.demo", ["employee"], 10001))
        session_cookie = response.cookies[settings.SESSION_COOKIE_NAME]
        self.assertTrue(settings.SESSION_COOKIE_NAME.startswith("__Host-"))
        self.assertTrue(session_cookie["secure"])
        self.assertTrue(session_cookie["httponly"])
        self.assertEqual(session_cookie["samesite"], "Lax")
        self.assertEqual(session_cookie["path"], "/")
        self.assertEqual(session_cookie["domain"], "")  # host-only, as __Host- requires
        # The session-hint marker is set once, on the first signed-in response.
        hint = response.cookies.get("bp_auth_hint") or client.cookies["bp_auth_hint"]
        self.assertTrue(hint["secure"])

    def test_csrf_cookie_is_secure_host_cookie(self):
        response = self.client.get("/employees/")  # page with the sign-out form
        cookie = response.cookies[settings.CSRF_COOKIE_NAME]
        self.assertTrue(settings.CSRF_COOKIE_NAME.startswith("__Host-"))
        self.assertTrue(cookie["secure"])
        self.assertTrue(cookie["httponly"])

    def test_https_post_requires_same_origin_referer(self):
        # Django's HTTPS CSRF check: a valid token from another origin is refused.
        client = SecureClient(enforce_csrf_checks=True)
        from apps.hr.tests.base import sign_in

        sign_in(client, self.viewer)
        page = client.get("/employees/")
        token = page.context["csrf_token"]
        evil = client.post("/accounts/logout/", {"csrfmiddlewaretoken": token},
                           HTTP_REFERER="https://evil.example/", HTTP_ORIGIN="https://evil.example")
        self.assertEqual(evil.status_code, 403)
        ok = client.post("/accounts/logout/", {"csrfmiddlewaretoken": token},
                         HTTP_REFERER="https://testserver/employees/", HTTP_ORIGIN="https://testserver")
        self.assertEqual(ok.status_code, 302)


class OIDCOverHttpsTests(HRTestCase):
    def test_callback_and_logout_urls_are_https(self):
        client = SecureClient()
        params = OIDCFlow(client).start()
        self.assertTrue(params["redirect_uri"].startswith("https://testserver/oidc/callback/"))
        OIDCFlow(client).sign_in(claims_for("hr.demo", ["employee", "hr"], 10002))
        response = client.post(reverse("accounts:logout"))
        query = parse_qs(urlparse(response["Location"]).query)
        self.assertTrue(query["post_logout_redirect_uri"][0].startswith("https://testserver/"))
        self.assertTrue(response["Location"].startswith("https://"))

    def test_plain_http_next_url_is_not_followed_after_sign_in(self):
        response = OIDCFlow(SecureClient()).sign_in(claims_for("employee.demo", ["employee"], 10001),
                                                    next_url="http://testserver/employees/")
        self.assertNotEqual(response["Location"], "http://testserver/employees/")


class RuntimeHttpsSettingsTests(SimpleTestCase):
    """The settings the running application uses (not the test overrides)."""

    def test_https_hardening_is_on(self):
        self.assertEqual(runtime.SECURE_PROXY_SSL_HEADER, ("HTTP_X_FORWARDED_PROTO", "https"))
        self.assertTrue(runtime.SECURE_SSL_REDIRECT)
        self.assertTrue(runtime.SESSION_COOKIE_SECURE)
        self.assertTrue(runtime.CSRF_COOKIE_SECURE)
        self.assertGreaterEqual(runtime.SECURE_HSTS_SECONDS, 31536000)
        self.assertFalse(runtime.USE_X_FORWARDED_HOST)
        self.assertNotIn("*", runtime.ALLOWED_HOSTS)
        for origin in runtime.CSRF_TRUSTED_ORIGINS:
            self.assertTrue(origin.startswith("https://"), origin)

    def test_every_oidc_endpoint_is_https_with_verification(self):
        for name in ("OIDC_OP_ISSUER", "OIDC_OP_AUTHORIZATION_ENDPOINT", "OIDC_OP_LOGOUT_ENDPOINT",
                     "OIDC_OP_TOKEN_ENDPOINT", "OIDC_OP_USER_ENDPOINT", "OIDC_OP_JWKS_ENDPOINT"):
            self.assertTrue(getattr(runtime, name).startswith("https://"), name)
        self.assertIsNot(runtime.OIDC_VERIFY_SSL, False)  # True or a CA bundle path, never off
        self.assertTrue(runtime.OIDC_REDIRECT_REQUIRE_HTTPS)
        # Browser and back channel share one issuer.
        self.assertTrue(runtime.OIDC_OP_TOKEN_ENDPOINT.startswith(runtime.OIDC_OP_ISSUER))


class AuditClientIpTests(SimpleTestCase):
    def request(self, remote, forwarded=None):
        extra = {"REMOTE_ADDR": remote}
        if forwarded is not None:
            extra["HTTP_X_FORWARDED_FOR"] = forwarded
        return RequestFactory().get("/", **extra)

    def test_client_ip_comes_from_caddy(self):
        self.assertEqual(_client_ip(self.request("172.18.0.9", "203.0.113.7")), "203.0.113.7")

    def test_right_most_forwarded_address_is_used(self):
        # Anything a client prepends is ignored; the proxy's own entry is last.
        self.assertEqual(_client_ip(self.request("172.18.0.9", "10.0.0.1, 198.51.100.2")), "198.51.100.2")

    def test_malformed_forwarded_value_falls_back(self):
        self.assertEqual(_client_ip(self.request("172.18.0.9", "not-an-ip")), "172.18.0.9")

    @override_settings(BLUEPORTAL_TRUST_PROXY_CLIENT_IP=False)
    def test_forwarded_header_ignored_when_not_behind_proxy(self):
        self.assertEqual(_client_ip(self.request("172.18.0.9", "203.0.113.7")), "172.18.0.9")
