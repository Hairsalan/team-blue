"""
Shared test fixture: a small, representative copy of the employees schema.

It lives only in the isolated test database (test_blueportal_employees) and
covers every case the UI handles: promotions, department moves, current and
former employees, current and former managers, and a department with no manager.

    Department     Current staff                          Former staff
    d001 Marketing   10002 Bezalel, 10009 Sumant (mgr)      10008 Saniya (moved from d004)
    d004 Production  10003 Parto, 10004 Chirstian           -
    d005 Development 10001 Georgi, 10005 Kyoichi (from d001),
                     10007 Tzvetan (mgr), 10010 Duangkaew   10006 Anneke
"""

import time
from datetime import date

from django.db import connections
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.core.testing import SecureClient
from apps.hr.models import CURRENT_TO_DATE as NOW
from apps.hr.models import Department, DepartmentAssignment, DepartmentManager, Employee, Salary, Title

D = date

#: Salary amounts that must NEVER appear in any rendered page during Phase 2.
SECRET_SALARIES = (60117, 88958, 72527, 91234)


def build_hr_fixture():
    marketing = Department.objects.create(dept_no="d001", dept_name="Marketing")
    production = Department.objects.create(dept_no="d004", dept_name="Production")
    development = Department.objects.create(dept_no="d005", dept_name="Development")

    def employee(emp_no, first, last, gender, birth, hired):
        return Employee.objects.create(
            emp_no=emp_no, first_name=first, last_name=last, gender=gender, birth_date=birth, hire_date=hired
        )

    def assign(emp, dept, start, end=NOW):
        DepartmentAssignment.objects.create(employee=emp, department=dept, from_date=start, to_date=end)

    def title(emp, name, start, end=NOW):
        Title.objects.create(employee=emp, title=name, from_date=start, to_date=end)

    def manage(emp, dept, start, end=NOW):
        DepartmentManager.objects.create(employee=emp, department=dept, from_date=start, to_date=end)

    def salary(emp, amount, start, end=NOW):
        Salary.objects.create(employee=emp, salary=amount, from_date=start, to_date=end)

    georgi = employee(10001, "Georgi", "Facello", "M", D(1953, 9, 2), D(1986, 6, 26))
    assign(georgi, development, D(1986, 6, 26))
    title(georgi, "Senior Engineer", D(1986, 6, 26))
    salary(georgi, 60117, D(1986, 6, 26), D(1987, 6, 26))
    salary(georgi, 88958, D(1987, 6, 26))

    bezalel = employee(10002, "Bezalel", "Simmel", "F", D(1964, 6, 2), D(1985, 11, 21))
    assign(bezalel, marketing, D(1996, 8, 3))
    title(bezalel, "Staff", D(1996, 8, 3))
    salary(bezalel, 72527, D(1996, 8, 3))

    parto = employee(10003, "Parto", "Bamford", "M", D(1959, 12, 3), D(1986, 8, 28))
    assign(parto, production, D(1995, 12, 3))
    title(parto, "Senior Engineer", D(1995, 12, 3))

    chirstian = employee(10004, "Chirstian", "Koblick", "M", D(1954, 5, 1), D(1986, 12, 1))
    assign(chirstian, production, D(1986, 12, 1))
    title(chirstian, "Engineer", D(1986, 12, 1), D(1995, 12, 1))
    title(chirstian, "Senior Engineer", D(1995, 12, 1))

    kyoichi = employee(10005, "Kyoichi", "Maliniak", "M", D(1955, 1, 21), D(1989, 9, 12))
    assign(kyoichi, marketing, D(1989, 9, 12), D(1996, 1, 1))
    assign(kyoichi, development, D(1996, 1, 1))
    title(kyoichi, "Staff", D(1989, 9, 12), D(1996, 9, 12))
    title(kyoichi, "Senior Staff", D(1996, 9, 12))
    salary(kyoichi, 91234, D(1996, 9, 12))

    anneke = employee(10006, "Anneke", "Preusig", "F", D(1953, 4, 20), D(1989, 6, 2))
    assign(anneke, development, D(1990, 8, 5), D(2000, 1, 1))
    title(anneke, "Engineer", D(1990, 8, 5), D(2000, 1, 1))

    tzvetan = employee(10007, "Tzvetan", "Zielinski", "F", D(1957, 5, 23), D(1989, 2, 10))
    assign(tzvetan, development, D(1989, 2, 10))
    title(tzvetan, "Senior Engineer", D(1989, 2, 10), D(1991, 10, 1))
    title(tzvetan, "Manager", D(1991, 10, 1))
    manage(tzvetan, development, D(1991, 10, 1))

    saniya = employee(10008, "Saniya", "Kalloufi", "M", D(1958, 2, 19), D(1994, 9, 15))
    assign(saniya, production, D(1994, 9, 15), D(1996, 1, 1))
    assign(saniya, marketing, D(1996, 1, 1), D(1998, 3, 11))
    title(saniya, "Assistant Engineer", D(1994, 9, 15), D(1998, 3, 11))

    sumant = employee(10009, "Sumant", "Peac", "F", D(1952, 4, 19), D(1985, 2, 18))
    assign(sumant, marketing, D(1985, 2, 18))
    title(sumant, "Staff", D(1985, 2, 18), D(1990, 2, 18))
    title(sumant, "Manager", D(1990, 2, 18))
    manage(sumant, marketing, D(1990, 2, 18))

    duangkaew = employee(10010, "Duangkaew", "Piveteau", "F", D(1963, 6, 1), D(1989, 8, 24))
    assign(duangkaew, development, D(1989, 8, 24))
    title(duangkaew, "Technique Leader", D(1989, 8, 24))
    manage(duangkaew, development, D(1989, 8, 24), D(1991, 10, 1))


def sign_in(client, user):
    """Log a test client in as `user`, as if Keycloak had just authenticated them.

    The session also gets a fresh ID-token expiry, exactly as the real OIDC
    callback sets it, so the SessionRefresh middleware does not redirect.
    """
    client.force_login(user)
    session = client.session
    session["oidc_id_token_expiration"] = time.time() + 3600
    session.save()


class HRTestCase(TestCase):
    """TestCase with both databases enabled and the HR fixture loaded once.

    Since Phase 3 every page requires sign-in. The default test client is
    signed in as an ADMINISTRATOR: allowed to see the dashboard, directory,
    profiles and departments, but no salary or personal data - exactly what
    the Phase 2 tests expect a viewer to see.
    """

    databases = {"default", "employees"}
    client_class = SecureClient  # requests arrive over HTTPS via Caddy, as in production

    @classmethod
    def setUpTestData(cls):
        from apps.accounts.services import create_portal_user

        build_hr_fixture()
        cls.viewer = create_portal_user("viewer.admin", ["admin"], first_name="Ada", last_name="Viewer")

    def setUp(self):
        super().setUp()
        sign_in(self.client, self.viewer)

    def assertNoSalaryData(self, response):
        content = response.content.decode()
        for amount in SECRET_SALARIES:
            self.assertNotIn(str(amount), content)
            self.assertNotIn(f"{amount:,}", content)


class QueryCounter:
    """Count queries sent to the HR (employees) database.

    These counts guard against "one query per row" problems in HR data access.
    Since Phase 3 every request also makes a fixed number of session and
    permission queries on the application database; pass
    aliases=("default", "employees") to count those too
    (see apps.accounts.tests.test_authorization for that bound).
    """

    def __init__(self, aliases=("employees",)):
        self.aliases = aliases

    def __enter__(self):
        self._contexts = [CaptureQueriesContext(connections[alias]) for alias in self.aliases]
        for context in self._contexts:
            context.__enter__()
        return self

    def __exit__(self, *exc):
        for context in self._contexts:
            context.__exit__(*exc)
        self.queries = [q["sql"] for c in self._contexts for q in c.captured_queries]
        self.count = len(self.queries)
        return False
