"""Database router: HR data lives in the original employees database."""

from django.conf import settings

HR_APP_LABEL = "hr"
HR_DB_ALIAS = "employees"


class HRDataRouter:
    """Send apps.hr models to the "employees" alias, everything else to "default".

    allow_migrate never permits schema changes on the real employees database.
    The only exception is the isolated test database, where the test runner
    creates small copies of the HR tables to hold fixtures.
    """

    def _is_hr(self, model):
        return model._meta.app_label == HR_APP_LABEL

    def db_for_read(self, model, **hints):
        return HR_DB_ALIAS if self._is_hr(model) else None

    def db_for_write(self, model, **hints):
        # Writes are still blocked by the read-only model guard and by MySQL.
        return HR_DB_ALIAS if self._is_hr(model) else None

    def allow_relation(self, obj1, obj2, **hints):
        hr1, hr2 = self._is_hr(obj1), self._is_hr(obj2)
        if hr1 and hr2:
            return True
        if hr1 or hr2:
            return False  # no foreign keys between the two databases
        return None

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        if app_label == HR_APP_LABEL:
            return db == HR_DB_ALIAS and getattr(settings, "BLUEPORTAL_TEST_SETTINGS", False)
        if db == HR_DB_ALIAS:
            return False
        return None
