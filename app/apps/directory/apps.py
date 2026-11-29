from django.apps import AppConfig


class DirectoryConfig(AppConfig):
    """Employee directory (search, filters, pagination) and employee profiles."""

    name = "apps.directory"
    label = "directory"
    verbose_name = "Employee directory"
