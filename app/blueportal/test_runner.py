"""Test runner that only ever creates isolated test databases."""

from django.apps import apps
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test.runner import DiscoverRunner

from .test_safety import check_test_databases


class BluePortalTestRunner(DiscoverRunner):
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
