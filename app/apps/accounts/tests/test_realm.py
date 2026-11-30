"""The version-controlled Keycloak realm and the identity-mapping check."""

import json
import re
from io import StringIO

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase

from apps.accounts.management.commands.verify_identity_mappings import check_realm_users
from apps.accounts.services import create_portal_user
from apps.hr.tests.base import HRTestCase

PLACEHOLDER = re.compile(r"^\$\{[A-Z0-9_]+\}$")


def load_realm():
    with open(settings.KEYCLOAK_REALM_FILE, encoding="utf-8") as fh:
        return json.load(fh)


class RealmFileTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.realm = load_realm()
        cls.client_cfg = next(c for c in cls.realm["clients"] if c["clientId"] == settings.OIDC_RP_CLIENT_ID)

    def test_no_secret_is_stored_in_the_realm_file(self):
        self.assertRegex(self.client_cfg["secret"], PLACEHOLDER)
        for user in self.realm["users"]:
            for credential in user.get("credentials", []):
                self.assertRegex(credential["value"], PLACEHOLDER, user["username"])

    def test_client_is_confidential_code_flow_with_pkce(self):
        c = self.client_cfg
        self.assertFalse(c["publicClient"])
        self.assertTrue(c["standardFlowEnabled"])
        self.assertFalse(c["implicitFlowEnabled"])
        self.assertFalse(c["directAccessGrantsEnabled"])  # no password grant
        self.assertFalse(c["serviceAccountsEnabled"])
        self.assertEqual(c["attributes"]["pkce.code.challenge.method"], "S256")

    def test_redirect_uris_are_exact(self):
        for uri in self.client_cfg["redirectUris"]:
            self.assertNotIn("*", uri)
            self.assertTrue(uri.endswith("/oidc/callback/"), uri)
        for uri in self.client_cfg["attributes"]["post.logout.redirect.uris"].split("##"):
            self.assertTrue(uri.endswith("/accounts/logged-out/"), uri)

    def test_client_urls_are_https_only(self):
        # Every browser-facing URL is the public HTTPS address (filled in from
        # BLUEPORTAL_PUBLIC_URL, which compose sets to https://...); no http:// at all.
        c = self.client_cfg
        urls = c["redirectUris"] + c["webOrigins"] + [c["rootUrl"], c["attributes"]["post.logout.redirect.uris"]]
        for url in urls:
            self.assertTrue(url.startswith("${BLUEPORTAL_PUBLIC_URL}"), url)
        self.assertNotIn("http://", json.dumps(c))

    def test_roles_and_claims(self):
        self.assertEqual({r["name"] for r in self.realm["roles"]["realm"]}, {"employee", "hr", "admin", "mfa-required"})
        claims = {m["config"]["claim.name"]: m["config"] for m in self.client_cfg["protocolMappers"]}
        for claim in ("bp_roles", "employee_number"):
            self.assertEqual(claims[claim]["userinfo.token.claim"], "true")
            self.assertEqual(claims[claim]["id.token.claim"], "true")

    def test_realm_security_settings(self):
        r = self.realm
        self.assertFalse(r["registrationAllowed"])
        self.assertTrue(r["bruteForceProtected"])
        self.assertIn("length(12)", r["passwordPolicy"])
        self.assertEqual(r["sslRequired"], "all")  # Phase 4: HTTPS for every request

    def test_users_cannot_edit_their_employee_number(self):
        component = r = self.realm["components"]["org.keycloak.userprofile.UserProfileProvider"][0]
        profile = json.loads(component["config"]["kc.user.profile.config"][0])
        attribute = next(a for a in profile["attributes"] if a["name"] == "employee_number")
        self.assertEqual(attribute["permissions"]["edit"], ["admin"])
        self.assertIn("pattern", attribute["validations"])
        self.assertNotIn("unmanagedAttributePolicy", profile)  # no free-form self-service attributes

    def test_three_demo_accounts_with_expected_roles(self):
        users = {u["username"]: u for u in self.realm["users"]}
        self.assertEqual(set(users), {"employee.demo", "hr.demo", "admin.demo"})
        self.assertEqual(users["employee.demo"]["realmRoles"], ["employee"])
        self.assertEqual(sorted(users["hr.demo"]["realmRoles"]), ["employee", "hr"])
        self.assertEqual(users["admin.demo"]["realmRoles"], ["admin"])  # no HR: no salary access
        for user in users.values():
            self.assertRegex(user["attributes"]["employee_number"][0], r"^\d{5,6}$")


class MfaRoleTests(SimpleTestCase):
    """Phase 9: role-based MFA. The flows are built by scripts/keycloak/setup-mfa.sh;
    the realm file carries the role so fresh installations have it too."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.roles = {r["name"]: r for r in load_realm()["roles"]["realm"]}

    def test_hr_and_admin_include_mfa_required_but_employee_never(self):
        self.assertEqual(self.roles["hr"]["composites"], {"realm": ["mfa-required"]})
        self.assertEqual(self.roles["admin"]["composites"], {"realm": ["mfa-required"]})
        self.assertFalse(self.roles["employee"].get("composite"))
        self.assertNotIn("composites", self.roles["employee"])
        self.assertNotIn("composites", self.roles["mfa-required"])      # grants nothing by itself

    def test_no_user_gets_mfa_required_directly(self):
        # Always inherited from hr/admin, so removing HR also removes the requirement.
        for user in load_realm()["users"]:
            self.assertNotIn("mfa-required", user["realmRoles"], user["username"])


class JenkinsClientTests(SimpleTestCase):
    """Phase 6: the Keycloak client used by Jenkins, kept apart from BluePortal."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.realm = load_realm()
        cls.client_cfg = next(c for c in cls.realm["clients"] if c["clientId"] == "jenkins")

    def test_confidential_code_flow_with_pkce_and_no_secret_in_file(self):
        c = self.client_cfg
        self.assertRegex(c["secret"], PLACEHOLDER)
        self.assertFalse(c["publicClient"])
        self.assertTrue(c["standardFlowEnabled"])
        self.assertFalse(c["implicitFlowEnabled"])
        self.assertFalse(c["directAccessGrantsEnabled"])
        self.assertFalse(c["serviceAccountsEnabled"])
        self.assertEqual(c["attributes"]["pkce.code.challenge.method"], "S256")

    def test_exact_https_redirect_and_logout_urls(self):
        c = self.client_cfg
        self.assertEqual(c["redirectUris"], ["${JENKINS_PUBLIC_URL}/securityRealm/finishLogin"])
        self.assertEqual(c["attributes"]["post.logout.redirect.uris"], "${JENKINS_PUBLIC_URL}/OicLogout")
        self.assertNotIn("http://", json.dumps(c))
        self.assertNotIn("*", json.dumps(c["redirectUris"] + c["webOrigins"]))

    def test_tokens_carry_only_jenkins_roles(self):
        # No full scope: Jenkins tokens never contain BluePortal's realm roles,
        # and BluePortal's bp_roles claim never contains Jenkins roles.
        self.assertFalse(self.client_cfg["fullScopeAllowed"])
        (mapper,) = self.client_cfg["protocolMappers"]
        self.assertEqual(mapper["protocolMapper"], "oidc-usermodel-client-role-mapper")
        self.assertEqual(mapper["config"]["usermodel.clientRoleMapping.clientId"], "jenkins")
        self.assertEqual(mapper["config"]["claim.name"], "jenkins_roles")
        portal = next(c for c in self.realm["clients"] if c["clientId"] == settings.OIDC_RP_CLIENT_ID)
        roles_mapper = next(m for m in portal["protocolMappers"] if m["config"]["claim.name"] == "bp_roles")
        self.assertEqual(roles_mapper["protocolMapper"], "oidc-usermodel-realm-role-mapper")

    def test_demo_accounts_jenkins_roles(self):
        self.assertEqual({r["name"] for r in self.realm["roles"]["client"]["jenkins"]},
                         {"jenkins-admin", "jenkins-developer"})
        users = {u["username"]: u for u in self.realm["users"]}
        self.assertEqual(users["admin.demo"]["clientRoles"], {"jenkins": ["jenkins-admin"]})
        self.assertEqual(users["hr.demo"]["clientRoles"], {"jenkins": ["jenkins-developer"]})
        self.assertNotIn("clientRoles", users["employee.demo"])  # no Jenkins access


class IdentityMappingCheckTests(HRTestCase):
    def realm(self, *users):
        return {"realm": "blueportal", "users": [
            {"username": name, "realmRoles": roles, "attributes": {"employee_number": [emp]} if emp else {}}
            for name, roles, emp in users
        ]}

    def test_valid_mappings_pass(self):
        rows, problems = check_realm_users(self.realm(("a", ["employee"], "10001"), ("b", ["admin"], None)))
        self.assertEqual(problems, [])
        self.assertEqual(rows[0]["employee"], "Georgi Facello (current)")

    def test_invalid_mappings_are_reported(self):
        _, problems = check_realm_users(self.realm(
            ("missing", ["employee"], "99999"),
            ("text", ["employee"], "abc"),
            ("unmapped", ["employee"], None),
            ("dup1", ["employee"], "10002"), ("dup2", ["hr"], "10002"),
            ("norole", [], "10003"),
        ))
        reasons = {p["username"]: p["status"] for p in problems}
        self.assertEqual(reasons["missing"], "employee_number does not exist")
        self.assertEqual(reasons["text"], "employee_number is not numeric")
        self.assertEqual(reasons["unmapped"], "employee role without employee_number")
        self.assertIn("also used by dup1", reasons["dup2"])
        self.assertEqual(reasons["norole"], "no BluePortal role")

    def test_mapping_already_linked_to_another_account(self):
        create_portal_user("existing", ["employee"], emp_no=10005)
        _, problems = check_realm_users(self.realm(("newcomer", ["employee"], "10005")))
        self.assertIn("already linked", problems[0]["status"])

    def test_command_fails_on_invalid_realm(self):
        path = self._write(self.realm(("missing", ["employee"], "99999")))
        with self.assertRaises(CommandError):
            call_command("verify_identity_mappings", path, stdout=StringIO())
        ok = self._write(self.realm(("fine", ["employee"], "10001")))
        out = StringIO()
        call_command("verify_identity_mappings", ok, stdout=out)
        self.assertIn("All 1 account mappings are valid", out.getvalue())

    def _write(self, data):
        import tempfile

        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(data, handle)
        handle.close()
        self.addCleanup(lambda: __import__("os").unlink(handle.name))
        return handle.name
