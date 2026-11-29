from django.apps import AppConfig


class AuditConfig(AppConfig):
    """Append-only audit log (foundation: sign-in events and sensitive-data access)."""

    name = "apps.audit"
    label = "audit"
    verbose_name = "Audit log"
