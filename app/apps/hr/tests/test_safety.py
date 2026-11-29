"""The test suite and the application can never modify the original employees data."""

from datetime import date

import blueportal.settings as runtime_settings
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import DatabaseError, connections, router, transaction
from django.test import SimpleTestCase, TestCase, override_settings

from apps.hr.models import Department, Employee, Salary, Title
from apps.hr.readonly import ReadOnlyModelError
from blueportal.test_safety import check_test_databases

from .base import HRTestCase


class TestDatabaseIsolationTests(TestCase):
    databases = {"default", "employees"}

    def test_both_aliases_point_at_throwaway_test_databases(self):
        self.assertEqual(connections["default"].settings_dict["NAME"], "test_blueportal")
        self.assertEqual(connections["employees"].settings_dict["NAME"], "test_blueportal_employees")

    def test_server_confirms_database_and_isolated_test_user(self):
        for alias, expected_db in (("default", "test_blueportal"), ("employees", "test_blueportal_employees")):
            with connections[alias].cursor() as cursor:
                cursor.execute("SELECT DATABASE(), CURRENT_USER()")
                database, user = cursor.fetchone()
            self.assertEqual(database, expected_db)
            self.assertTrue(user.startswith(f"{settings.TEST_DB_USER}@"), user)
            self.assertNotEqual(user.split("@")[0], runtime_settings.APP_DB_USER)

    def test_test_user_cannot_read_the_real_employees_database(self):
        with self.assertRaises(DatabaseError) as raised:
            with transaction.atomic(using="employees"):
                with connections["employees"].cursor() as cursor:
                    cursor.execute("SELECT COUNT(*) FROM employees.departments")
        self.assertIn("denied", str(raised.exception).lower())

    def test_test_user_cannot_read_the_real_application_database(self):
        with self.assertRaises(DatabaseError):
            with transaction.atomic(using="default"):
                with connections["default"].cursor() as cursor:
                    cursor.execute("SHOW TABLES FROM blueportal")


class SafetyCheckTests(SimpleTestCase):
    def _db(self, name, test_name=None, user="blueportal_test"):
        return {"NAME": name, "USER": user, "TEST": {"NAME": test_name or name}}

    def test_accepts_isolated_configuration(self):
        check_test_databases({"default": self._db("test_blueportal")}, forbidden_users={"blueportal_app"})

    def test_rejects_real_employees_database(self):
        with self.assertRaises(ImproperlyConfigured):
            check_test_databases({"employees": self._db("employees", "test_employees")})

    def test_rejects_test_name_pointing_at_real_database(self):
        with self.assertRaises(ImproperlyConfigured):
            check_test_databases({"default": self._db("test_blueportal", "blueportal")})

    def test_rejects_names_without_test_prefix(self):
        with self.assertRaises(ImproperlyConfigured):
            check_test_databases({"default": self._db("scratch")})

    def test_rejects_application_user(self):
        with self.assertRaises(ImproperlyConfigured):
            check_test_databases(
                {"default": self._db("test_blueportal", user="blueportal_app")}, forbidden_users={"blueportal_app"}
            )

    def test_rejects_missing_test_name(self):
        with self.assertRaises(ImproperlyConfigured):
            check_test_databases({"default": {"NAME": "test_x", "USER": "u", "TEST": {}}})


class RuntimeSettingsTests(SimpleTestCase):
    """The settings used by the running application (not by the tests)."""

    def test_employees_alias_uses_real_database_read_only(self):
        employees = runtime_settings.DATABASES["employees"]
        self.assertEqual(employees["NAME"], "employees")
        self.assertIn("transaction_read_only = ON", employees["OPTIONS"]["init_command"])
        self.assertEqual(employees["USER"], runtime_settings.APP_DB_USER)

    def test_django_tables_go_to_blueportal_not_employees(self):
        self.assertEqual(runtime_settings.DATABASES["default"]["NAME"], "blueportal")
        self.assertNotEqual(runtime_settings.DATABASES["default"]["NAME"], runtime_settings.DATABASES["employees"]["NAME"])

    def test_runtime_settings_disable_hr_writes(self):
        self.assertFalse(runtime_settings.HR_DATA_WRITABLE)
        self.assertFalse(runtime_settings.BLUEPORTAL_TEST_SETTINGS)

    def test_hr_models_are_unmanaged_and_have_no_migrations(self):
        self.assertEqual(settings.MIGRATION_MODULES.get("hr"), None)
        self.assertIn("hr", settings.MIGRATION_MODULES)
        for model in (Department, Employee, Title, Salary):
            self.assertIn(model._meta.db_table, {"departments", "employees", "titles", "salaries"})


class RouterTests(SimpleTestCase):
    def test_hr_models_read_and_write_via_employees_alias(self):
        self.assertEqual(router.db_for_read(Employee), "employees")
        self.assertEqual(router.db_for_write(Employee), "employees")

    @override_settings(BLUEPORTAL_TEST_SETTINGS=False)
    def test_no_migrations_ever_run_on_real_employees_database(self):
        self.assertFalse(router.allow_migrate("employees", "hr", model_name="employee"))
        self.assertFalse(router.allow_migrate("default", "hr", model_name="employee"))
        self.assertFalse(router.allow_migrate("employees", "auth", model_name="user"))
        self.assertFalse(router.allow_migrate("employees", "sessions", model_name="session"))

    def test_application_tables_are_migrated_on_default(self):
        self.assertTrue(router.allow_migrate("default", "auth", model_name="user"))


class ReadOnlyGuardTests(HRTestCase):
    """With the runtime setting, every ORM write path is refused before any SQL is sent."""

    def setUp(self):
        super().setUp()
        # Per test (not per class), so the shared fixture can still be loaded.
        runtime_mode = override_settings(HR_DATA_WRITABLE=False)
        runtime_mode.enable()
        self.addCleanup(runtime_mode.disable)

    def test_save_is_refused(self):
        department = Department.objects.get(pk="d001")
        department.dept_name = "Changed"
        with self.assertRaises(ReadOnlyModelError):
            department.save()

    def test_create_is_refused(self):
        with self.assertRaises(ReadOnlyModelError):
            Department.objects.create(dept_no="d999", dept_name="Nope")

    def test_delete_is_refused(self):
        with self.assertRaises(ReadOnlyModelError):
            Department.objects.get(pk="d001").delete()

    def test_queryset_update_and_delete_are_refused(self):
        with self.assertRaises(ReadOnlyModelError):
            Employee.objects.filter(pk=10001).update(first_name="X")
        with self.assertRaises(ReadOnlyModelError):
            Employee.objects.filter(pk=10001).delete()

    def test_bulk_operations_are_refused(self):
        with self.assertRaises(ReadOnlyModelError):
            Title.objects.bulk_create([Title(employee_id=10001, title="X", from_date=date(2000, 1, 1))])

    def test_data_is_unchanged_after_refused_writes(self):
        for attempt in (
            lambda: Employee.objects.filter(pk=10001).update(first_name="X"),
            lambda: Employee.objects.filter(pk=10001).delete(),
        ):
            with self.assertRaises(ReadOnlyModelError):
                attempt()
        self.assertEqual(Employee.objects.get(pk=10001).first_name, "Georgi")
        self.assertEqual(Employee.objects.count(), 10)
