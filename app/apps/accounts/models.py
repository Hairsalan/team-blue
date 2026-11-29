from django.conf import settings
from django.db import models


class UserProfile(models.Model):
    """Links a Django user to their Keycloak identity and employee record.

    Every field is written only by the sign-in process from the Keycloak token.
    Nothing in BluePortal lets a user edit it, and Keycloak only lets
    administrators change the employee_number attribute.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="bp_profile")
    keycloak_sub = models.CharField("Keycloak subject (sub)", max_length=255, unique=True)
    # employees.employees.emp_no (different database: plain integer, verified at sign-in).
    emp_no = models.IntegerField("Employee number", null=True, blank=True, unique=True)
    roles = models.JSONField("Roles at last sign-in", default=list, blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "BluePortal user profile"
        default_permissions = ()
        # Portal capabilities granted to roles in apps/accounts/roles.py.
        permissions = [
            ("view_own_salary", "Can view own salary history"),
            ("view_own_sensitive_data", "Can view own date of birth and gender"),
            ("view_hr_dashboard", "Can view the HR dashboard"),
            ("manage_user_access", "Can manage BluePortal user access"),
        ]

    def __str__(self):
        return f"{self.user.username} (emp {self.emp_no or '-'})"
