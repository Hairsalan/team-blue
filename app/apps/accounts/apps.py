from django.apps import AppConfig
from django.db.models.signals import post_migrate


class AccountsConfig(AppConfig):
    """Keycloak sign-in, role synchronisation and authorization rules."""

    name = "apps.accounts"
    label = "accounts"
    verbose_name = "Accounts and access"

    def ready(self):
        from django.contrib.auth.signals import user_logged_in

        from . import signals
        from .services import sync_role_groups

        post_migrate.connect(sync_role_groups, sender=self, dispatch_uid="bp_sync_role_groups")
        user_logged_in.connect(signals.on_login, dispatch_uid="bp_audit_login")
