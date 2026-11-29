from django.apps import AppConfig


class HRConfig(AppConfig):
    """Read-only data-access layer for the original employees database."""

    name = "apps.hr"
    label = "hr"
    verbose_name = "HR data (read-only)"
