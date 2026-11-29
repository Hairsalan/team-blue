"""Test runner that only ever creates isolated test databases."""

import os

from django.apps import apps
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test.runner import DiscoverRunner

from .junit import JUnitTextTestResult, write_junit_xml
from .test_safety import check_test_databases


class BluePortalTestRunner(DiscoverRunner):
    """Isolated test databases only; optional JUnit XML report for Jenkins.

    BLUEPORTAL_JUNIT_XML=/path/report.xml additionally writes the results as
    JUnit XML (used by the Jenkins pipeline). Console output is unchanged.
    """

    junit_path = os.environ.get("BLUEPORTAL_JUNIT_XML")

    def get_resultclass(self):
        resultclass = super().get_resultclass()
        if self.junit_path and resultclass is None and self.parallel <= 1:
            return JUnitTextTestResult
        return resultclass

    def run_suite(self, suite, **kwargs):
        result = super().run_suite(suite, **kwargs)
        if self.junit_path and isinstance(result, JUnitTextTestResult):
            write_junit_xml(result.records, self.junit_path)
        return result

    def setup_databases(self, **kwargs):
        if not getattr(settings, "BLUEPORTAL_TEST_SETTINGS", False):
            raise ImproperlyConfigured(
                "Refusing to run tests with the runtime settings. "
                "Use: docker compose run --rm tests  (blueportal.settings_test)"
            )
        check_test_databases(
            settings.DATABASES,
            protected_names=settings.PROTECTED_DATABASE_NAMES,
            forbidden_users=settings.FORBIDDEN_TEST_DB_USERS,
        )
        # The HR models are unmanaged (managed=False) in the application. In the
        # isolated test database only, let Django create their tables so small
        # fixtures can be loaded. The real employees schema is never touched.
        for model in apps.get_app_config("hr").get_models():
            model._meta.managed = True
        return super().setup_databases(**kwargs)
