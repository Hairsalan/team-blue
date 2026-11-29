from django.apps import AppConfig


class AdministrationConfig(AppConfig):
    """Administrator area: user access, role overview, audit log."""

    name = "apps.administration"
    label = "administration"
    verbose_name = "Administration"
