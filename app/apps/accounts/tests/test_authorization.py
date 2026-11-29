"""
Backend-enforced role-based access control (the Phase 3 permission matrix).

Fixture people: 10001 Georgi (salaries 60,117 / 88,958, born 1953, male),
10002 Bezalel (salary 72,527), 10005 Kyoichi (salary 91,234).
"""

from unittest import mock

from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError
from django.test import RequestFactory

from apps.core.testing import SecureClient

from apps.accounts import authorization
from apps.accounts.roles import GROUP_NAMES, ROLE_PERMISSIONS, Role
from apps.accounts.services import apply_roles, create_portal_user, sync_role_groups
from apps.audit.models import AuditEvent
from apps.hr.tests.base import HRTestCase, QueryCounter, sign_in

GEORGI_SALARY = "88,958"
BEZALEL_SALARY = "72,527"
KYOICHI_SALARY = "91,234"


class RoleUsersMixin:
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.employee = create_portal_user("emp.georgi", [Role.EMPLOYEE], emp_no=10001)
        cls.hr = create_portal_user("hr.bezalel", [Role.EMPLOYEE, Role.HR], emp_no=10002)
        cls.admin = create_portal_user("admin.parto", [Role.ADMIN], emp_no=10003)
        cls.admin_hr = create_portal_user("adminhr.chirstian", [Role.ADMIN, Role.HR], emp_no=10004)

    def client_for(self, user):
        client = SecureClient()
        sign_in(client, user)
        return client


class SalaryAccessTests(RoleUsersMixin, HRTestCase):
    def test_employee_sees_own_salary_and_personal_details(self):
        response = self.client_for(self.employee).get("/employees/10001/")
        self.assertContains(response, 'data-sensitive="salary-history"')
        self.assertContains(response, GEORGI_SALARY)
        self.assertContains(response, "shown because this is your own record")
        self.assertContains(response, "02 September 1953")
        self.assertContains(response, "Male")

    def test_employee_cannot_see_another_employees_salary(self):
        client = self.client_for(self.employee)
        for emp_no, amount in ((10002, BEZALEL_SALARY), (10005, KYOICHI_SALARY)):
            response = client.get(f"/employees/{emp_no}/")
            self.assertEqual(response.status_code, 200)  # the profile itself is allowed
            self.assertNotContains(response, amount)
            self.assertNotContains(response, 'data-sensitive="salary-history"')
            self.assertContains(response, 'data-restricted="sensitive-data"')

    def test_employee_cannot_see_another_employees_personal_details(self):
        response = self.client_for(self.employee).get("/employees/10002/")
        self.assertNotContains(response, "1964")  # Bezalel's year of birth
        self.assertNotContains(response, "Female")

    def test_hr_can_view_all_salaries(self):
        client = self.client_for(self.hr)
        for emp_no, amount in ((10001, GEORGI_SALARY), (10002, BEZALEL_SALARY), (10005, KYOICHI_SALARY)):
            response = client.get(f"/employees/{emp_no}/")
            self.assertContains(response, amount)
        response = client.get("/employees/10001/")
        self.assertContains(response, "shown because you have the HR role")
        self.assertContains(response, "Male")

    def test_admin_cannot_view_salaries_without_hr_role(self):
        client = self.client_for(self.admin)
        for emp_no, amount in ((10001, GEORGI_SALARY), (10002, BEZALEL_SALARY), (10003, None)):
            response = client.get(f"/employees/{emp_no}/")
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, 'data-sensitive="salary-history"')
            if amount:
                self.assertNotContains(response, amount)
        # Not even their own record: the admin account has no employee role.
        self.assertNotContains(client.get("/employees/10003/"), "Personal details")

    def test_admin_with_hr_role_can_view_salaries(self):
        response = self.client_for(self.admin_hr).get("/employees/10002/")
        self.assertContains(response, BEZALEL_SALARY)

    def test_salary_function_refuses_and_audits_direct_object_access(self):
        request = RequestFactory().get("/employees/10002/")
        request.user = self.employee
        with self.assertRaises(PermissionDenied):
            authorization.salary_history_for(request, 10002)
        event = AuditEvent.objects.filter(action="salary_history.view", outcome="denied").latest("id")
        self.assertEqual(event.target_emp_no, 10002)
        self.assertEqual(event.actor_username, "emp.georgi")
        # Allowed for the employee's own record.
        self.assertEqual([s.salary for s in authorization.salary_history_for(request, 10001)], [60117, 88958])

    def test_rules_function_matrix(self):
        cases = [
            (self.employee, 10001, True), (self.employee, 10002, False),
            (self.hr, 10001, True), (self.hr, 10005, True),
            (self.admin, 10001, False), (self.admin, 10003, False),
            (self.admin_hr, 10001, True),
        ]
        for user, emp_no, expected in cases:
            self.assertEqual(authorization.can_view_salary(user, emp_no), expected, (user.username, emp_no))
            self.assertEqual(authorization.can_view_sensitive_details(user, emp_no), expected, (user.username, emp_no))

    def test_sensitive_access_is_recorded(self):
        self.client_for(self.hr).get("/employees/10005/")
        event = AuditEvent.objects.filter(action="employee_sensitive.view").latest("id")
        self.assertEqual(event.actor_username, "hr.bezalel")
        self.assertEqual(event.target_emp_no, 10005)
        self.assertEqual(event.detail["basis"], "hr_role")
        self.assertEqual(event.detail["fields"], ["birth_date", "gender", "salary_history"])
        self.client_for(self.employee).get("/employees/10001/")
        own = AuditEvent.objects.filter(action="employee_sensitive.view").latest("id")
        self.assertEqual(own.detail["basis"], "own_record")

    def test_no_sensitive_event_when_nothing_sensitive_is_shown(self):
        before = AuditEvent.objects.filter(category="sensitive").count()
        self.client_for(self.admin).get("/employees/10001/")
        self.client_for(self.employee).get("/employees/10002/")
        self.assertEqual(AuditEvent.objects.filter(category="sensitive").count(), before)

    def test_salary_is_not_shown_if_the_access_cannot_be_audited(self):
        client = self.client_for(self.hr)
        with mock.patch("apps.audit.models.AuditEvent.save", side_effect=DatabaseError("audit store down")):
            with self.assertRaises(DatabaseError):
                client.get("/employees/10001/")


class AreaAccessTests(RoleUsersMixin, HRTestCase):
    ADMIN_URLS = ["/administration/", "/administration/users/", "/administration/audit/"]

    def test_employees_cannot_access_administration(self):
        client = self.client_for(self.employee)
        for url in self.ADMIN_URLS:
            self.assertEqual(client.get(url).status_code, 403, url)
        target = self.hr.pk
        self.assertEqual(client.post(f"/administration/users/{target}/access/", {"action": "disable"}).status_code, 403)
        self.hr.refresh_from_db()
        self.assertTrue(self.hr.is_active)

    def test_hr_and_admin_permissions_are_independent(self):
        hr, admin, both = self.client_for(self.hr), self.client_for(self.admin), self.client_for(self.admin_hr)
        for url in self.ADMIN_URLS:
            self.assertEqual(hr.get(url).status_code, 403, url)      # HR is not an administrator
            self.assertEqual(admin.get(url).status_code, 200, url)   # admin is
            self.assertEqual(both.get(url).status_code, 200, url)
        self.assertNotContains(admin.get("/employees/10002/"), BEZALEL_SALARY)  # admin is not HR
        self.assertContains(hr.get("/employees/10002/"), BEZALEL_SALARY)       # HR is
        self.assertContains(both.get("/employees/10002/"), BEZALEL_SALARY)

    def test_dashboard_is_for_hr_and_administrators(self):
        self.assertContains(self.client_for(self.hr).get("/"), "Current workforce")
        self.assertContains(self.client_for(self.admin).get("/"), "Current workforce")
        response = self.client_for(self.employee).get("/")
        self.assertRedirects(response, "/accounts/me/", fetch_redirect_response=False)

    def test_all_roles_can_use_directory_and_departments(self):
        for user in (self.employee, self.hr, self.admin):
            client = self.client_for(user)
            for url in ("/employees/", "/employees/10005/", "/departments/", "/departments/d005/"):
                self.assertEqual(client.get(url).status_code, 200, (user.username, url))

    def test_user_without_role_is_denied_everywhere(self):
        nobody = create_portal_user("no.role", [], emp_no=None)
        client = self.client_for(nobody)
        for url in ("/", "/employees/", "/departments/", "/administration/"):
            self.assertEqual(client.get(url).status_code, 403, url)

    def test_navigation_shows_only_permitted_areas(self):
        employee_page = self.client_for(self.employee).get("/employees/")
        self.assertNotContains(employee_page, "/administration/")
        self.assertNotContains(employee_page, ">Dashboard<")
        self.assertContains(employee_page, "My profile")
        admin_page = self.client_for(self.admin).get("/employees/")
        self.assertContains(admin_page, 'href="/administration/"')

    def test_authenticated_request_overhead_is_bounded(self):
        client = self.client_for(self.employee)
        client.get("/employees/")  # warm
        with QueryCounter(aliases=("default",)) as counter:
            client.get("/employees/")
        # session load + save, user, profile, permissions (user + groups)
        self.assertLessEqual(counter.count, 8, counter.queries)


class RoleConfigurationTests(HRTestCase):
    def permissions_of(self, role):
        group = Group.objects.get(name=GROUP_NAMES[role])
        return {f"{p.content_type.app_label}.{p.codename}" for p in group.permissions.all()}

    def test_groups_have_exactly_the_documented_permissions(self):
        for role in Role.ALL:
            self.assertEqual(self.permissions_of(role), set(ROLE_PERMISSIONS[role]), role)

    def test_administrator_role_has_no_salary_or_personal_data_permission(self):
        admin = self.permissions_of(Role.ADMIN)
        for code in ("hr.view_salary_history", "hr.view_sensitive_employee_data",
                     "accounts.view_own_salary", "accounts.view_own_sensitive_data"):
            self.assertNotIn(code, admin)

    def test_manual_permission_changes_are_reverted(self):
        group = Group.objects.get(name=GROUP_NAMES[Role.ADMIN])
        group.permissions.add(Permission.objects.get(codename="view_salary_history"))
        sync_role_groups(using="default")
        self.assertNotIn("hr.view_salary_history", self.permissions_of(Role.ADMIN))

    def test_role_sync_removes_privileged_flags_and_direct_permissions(self):
        user = create_portal_user("escalate.me", [Role.EMPLOYEE], emp_no=10009)
        user.is_superuser = user.is_staff = True
        user.save()
        user.user_permissions.add(Permission.objects.get(codename="view_salary_history"))
        apply_roles(user, [Role.EMPLOYEE])
        user.refresh_from_db()
        self.assertFalse(user.is_superuser or user.is_staff)
        self.assertFalse(user.has_perm("hr.view_salary_history"))
