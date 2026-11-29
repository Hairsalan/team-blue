from django.apps import AppConfig


class CoreConfig(AppConfig):
    """Shared layout, UI helpers, health check."""

    name = "apps.core"
    label = "core"
    verbose_name = "Core"
