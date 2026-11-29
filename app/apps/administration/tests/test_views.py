from apps.core.testing import SecureClient

from apps.accounts.roles import Role
from apps.accounts.services import create_portal_user
from apps.audit.models import AppendOnlyError, AuditEvent
from apps.audit.services import record
from apps.hr.tests.base import HRTestCase, sign_in


class AdministrationTests(HRTestCase):
    """The default client is signed in as an administrator (viewer.admin)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.employee = create_portal_user("emp.georgi", [Role.EMPLOYEE], emp_no=10001,
                                          first_name="Georgi", last_name="Facello")

    def test_overview_shows_live_permission_matrix(self):
        response = self.client.get("/administration/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Role permissions")
        matrix = {row["code"]: {c["role"]: c["granted"] for c in row["roles"]} for row in response.context["matrix"]}
        self.assertEqual(matrix["hr.view_salary_history"], {"employee": False, "hr": True, "admin": False})
        self.assertEqual(matrix["accounts.manage_user_access"], {"employee": False, "hr": False, "admin": True})
        self.assertContains(response, "Open the Keycloak admin console")

    def test_users_page_lists_accounts_roles_and_mapping(self):
        response = self.client.get("/administration/users/")
        self.assertContains(response, "emp.georgi")
        self.assertContains(response, "/employees/10001/")
        self.assertContains(response, "Disable access")

    def test_disable_and_enable_access(self):
        response = self.client.post(f"/administration/users/{self.employee.pk}/access/", {"action": "disable"})
        self.assertRedirects(response, "/administration/users/", fetch_redirect_response=False)
        self.employee.refresh_from_db()
        self.assertFalse(self.employee.is_active)
        self.assertTrue(AuditEvent.objects.filter(action="user_access.disable", target="emp.georgi",
                                                  actor_username="viewer.admin").exists())
        # The disabled user's existing session stops working immediately.
        victim = SecureClient()
        sign_in(victim, self.employee)
        self.assertEqual(victim.get("/employees/").status_code, 302)
        self.client.post(f"/administration/users/{self.employee.pk}/access/", {"action": "enable"})
        self.employee.refresh_from_db()
        self.assertTrue(self.employee.is_active)

    def test_admin_cannot_change_own_access(self):
        response = self.client.post(f"/administration/users/{self.viewer.pk}/access/", {"action": "disable"},
                                    follow=True)
        self.assertContains(response, "You cannot change your own access.")
        self.viewer.refresh_from_db()
        self.assertTrue(self.viewer.is_active)
        self.assertTrue(AuditEvent.objects.filter(action="user_access.change", outcome="denied").exists())

    def test_access_change_requires_post_and_csrf(self):
        url = f"/administration/users/{self.employee.pk}/access/"
        self.assertEqual(self.client.get(url).status_code, 405)
        csrf_client = SecureClient(enforce_csrf_checks=True)
        sign_in(csrf_client, self.viewer)
        self.assertEqual(csrf_client.post(url, {"action": "disable"}).status_code, 403)
        self.employee.refresh_from_db()
        self.assertTrue(self.employee.is_active)

    def test_unknown_action_and_unknown_user(self):
        self.client.post(f"/administration/users/{self.employee.pk}/access/", {"action": "promote"})
        self.employee.refresh_from_db()
        self.assertTrue(self.employee.is_active)
        self.assertEqual(self.client.post("/administration/users/999999/access/", {"action": "disable"}).status_code,
                         404)

    def test_audit_log_page_and_filter(self):
        record(category="sensitive", action="employee_sensitive.view", actor=self.employee, target_emp_no=10001)
        record(category="admin", action="user_access.disable", actor=self.viewer, target="someone")
        response = self.client.get("/administration/audit/", {"category": "sensitive"})
        self.assertEqual(response.status_code, 200)
        actions = {e.action for e in response.context["events"]}
        self.assertEqual(actions, {"employee_sensitive.view"})
        self.assertEqual(self.client.get("/administration/audit/", {"category": "bogus"}).status_code, 200)


class AuditLogTests(HRTestCase):
    def test_events_are_append_only(self):
        event = record(category="auth", action="login", actor=self.viewer)
        event.action = "something_else"
        with self.assertRaises(AppendOnlyError):
            event.save()
        with self.assertRaises(AppendOnlyError):
            event.delete()
        self.assertEqual(AuditEvent.objects.get(pk=event.pk).action, "login")

    def test_event_keeps_username_and_request_details(self):
        from django.test import RequestFactory

        request = RequestFactory().get("/x", HTTP_USER_AGENT="TestAgent/1.0", REMOTE_ADDR="10.1.2.3")
        request.user = self.viewer
        event = record(category="auth", action="login", request=request)
        self.assertEqual(event.actor_username, "viewer.admin")
        self.assertEqual(event.ip_address, "10.1.2.3")
        self.assertEqual(event.user_agent, "TestAgent/1.0")
