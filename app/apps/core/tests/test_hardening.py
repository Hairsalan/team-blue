"""Phase 7: Content-Security-Policy, Permissions-Policy and CSP-compatible templates."""

import re

from django.conf import settings
from django.test import TestCase

from apps.core.testing import SecureClient
from apps.hr.tests.base import HRTestCase

INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>", re.I)
INLINE_STYLE_ATTR = re.compile(r"\sstyle\s*=", re.I)
INLINE_STYLE_BLOCK = re.compile(r"<style[\s>]", re.I)
EVENT_HANDLER = re.compile(r"\son[a-z]+\s*=", re.I)
JS_URL = re.compile(r"""(href|src|action)\s*=\s*["']\s*javascript:""", re.I)


class PolicyTests(HRTestCase):
    def test_strict_policy_without_unsafe_inline(self):
        policy = settings.CONTENT_SECURITY_POLICY
        directives = dict(d.strip().split(" ", 1) for d in policy.split(";"))
        self.assertEqual(directives["default-src"], "'self'")
        self.assertEqual(directives["script-src"], "'self'")
        self.assertEqual(directives["style-src"], "'self'")
        self.assertEqual(directives["object-src"], "'none'")
        self.assertEqual(directives["frame-ancestors"], "'none'")
        self.assertEqual(directives["base-uri"], "'self'")
        self.assertRegex(directives["form-action"], r"^'self' https://")  # + Keycloak (sign-in/out redirects)
        self.assertNotIn("unsafe-inline", policy)
        self.assertNotIn("unsafe-eval", policy)

    def test_headers_on_pages_redirects_and_the_sign_in_page(self):
        signed_in = self.client.get("/")
        anonymous = SecureClient().get("/employees/")           # redirect to sign-in
        sign_in_page = SecureClient().get("/accounts/login/")
        for response in (signed_in, anonymous, sign_in_page):
            self.assertEqual(response["Content-Security-Policy"], settings.CONTENT_SECURITY_POLICY)
            self.assertIn("camera=()", response["Permissions-Policy"])
            self.assertEqual(response["X-Frame-Options"], "DENY")
        self.assertEqual(anonymous.status_code, 302)


class TemplatesAreCspCompatibleTests(HRTestCase):
    """No inline script, inline style or event handler on any main page, so the
    strict policy never blocks anything (keeps future templates honest too)."""

    def assertCspClean(self, path, client=None):
        response = (client or self.client).get(path)
        self.assertEqual(response.status_code, 200, path)
        html = response.content.decode()
        for name, pattern in (("inline <script>", INLINE_SCRIPT), ("style= attribute", INLINE_STYLE_ATTR),
                              ("<style> block", INLINE_STYLE_BLOCK), ("on*= handler", EVENT_HANDLER),
                              ("javascript: URL", JS_URL)):
            self.assertIsNone(pattern.search(html), f"{name} on {path}")
        return html

    def test_admin_pages(self):
        for path in ("/", "/employees/", "/employees/10001/", "/departments/", "/departments/d005/",
                     "/administration/", "/administration/audit/"):
            self.assertCspClean(path)

    def test_charts_carry_sizes_as_data_attributes(self):
        html = self.assertCspClean("/departments/")
        self.assertIn("data-fraction=", html)

    def test_sign_in_page(self):
        self.assertCspClean("/accounts/login/", client=SecureClient())


class EmployeeAndHrPagesCspTests(TestCase):
    databases = {"default", "employees"}

    def test_ticket_and_document_pages(self):
        from apps.accounts.services import create_portal_user
        from apps.hr.tests.base import build_hr_fixture, sign_in

        build_hr_fixture()
        hr = create_portal_user("hr.csp", ["employee", "hr"], emp_no=10002)
        client = SecureClient()
        sign_in(client, hr)
        for path in ("/requests/", "/requests/new/", "/requests/manage/", "/documents/",
                     "/documents/manage/", "/documents/manage/upload/", "/employees/10002/"):
            response = client.get(path)
            self.assertEqual(response.status_code, 200, path)
            html = response.content.decode()
            for pattern in (INLINE_SCRIPT, INLINE_STYLE_ATTR, INLINE_STYLE_BLOCK, EVENT_HANDLER, JS_URL):
                self.assertIsNone(pattern.search(html), f"{pattern.pattern} on {path}")
