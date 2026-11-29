from django.conf import settings
from django.db import models


class AppendOnlyError(RuntimeError):
    """Raised when code tries to change or delete an audit record."""


class AuditEvent(models.Model):
    """One security-relevant event. Rows are only ever inserted.

    Phase 3 records sign-in/sign-out, rejected sign-ins, sensitive-data access
    (salary history, date of birth, gender) and administrative access changes.
    Later phases add ticket and document events to the same table.
    """

    class Category(models.TextChoices):
        AUTHENTICATION = "auth", "Authentication"
        SENSITIVE_DATA = "sensitive", "Sensitive data"
        ADMINISTRATION = "admin", "Administration"
        TICKETS = "ticket", "HR requests"
        DOCUMENTS = "document", "Documents"

    class Outcome(models.TextChoices):
        SUCCESS = "success", "Success"
        DENIED = "denied", "Denied"
        FAILURE = "failure", "Failure"

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    category = models.CharField(max_length=16, choices=Category.choices, db_index=True)
    action = models.CharField(max_length=64)
    outcome = models.CharField(max_length=16, choices=Outcome.choices)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="+")
    # Kept even if the user row is later removed.
    actor_username = models.CharField(max_length=150, blank=True)
    target_emp_no = models.IntegerField(null=True, blank=True, db_index=True)
    target = models.CharField(max_length=150, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    detail = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        default_permissions = ("view",)

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M:%S} {self.category}.{self.action} {self.outcome} {self.actor_username}"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise AppendOnlyError("Audit events cannot be modified.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Audit events cannot be deleted.")
