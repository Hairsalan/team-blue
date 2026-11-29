"""Role/group synchronisation used by sign-in, migrations and tests."""

from django.apps import apps as global_apps
from django.contrib.auth.models import Group, Permission
from django.db import router
from django.utils import timezone

from .roles import GROUP_NAMES, ROLE_PERMISSIONS, Role


def sync_role_groups(using="default", verbosity=0, **kwargs):
    """Create the three role groups and set their permissions to EXACTLY ROLE_PERMISSIONS.

    Runs after every "migrate" (post_migrate). Any permission added to a role
    group by hand is removed again, so the code is the single source of truth.
    """
    if not router.allow_migrate_model(using, Group):
        return
    from django.contrib.auth.management import create_permissions

    # Make sure the permissions exist (they are normally created right after migrate).
    for label in ("hr", "accounts", "audit", "tickets", "documents"):
        create_permissions(global_apps.get_app_config(label), verbosity=0, using=using)

    for role, codes in ROLE_PERMISSIONS.items():
        group, _ = Group.objects.using(using).get_or_create(name=GROUP_NAMES[role])
        permissions = []
        for code in codes:
            app_label, codename = code.split(".", 1)
            permissions.append(
                Permission.objects.using(using).get(content_type__app_label=app_label, codename=codename)
            )
        group.permissions.set(permissions)


def apply_roles(user, roles):
    """Make the user's BluePortal groups exactly match `roles`. Returns True if changed.

    Also strips any staff/superuser flag: BluePortal grants nothing outside the
    three roles, and has no Django admin site.
    """
    wanted = {GROUP_NAMES[r] for r in roles if r in Role.ALL}
    current = set(user.groups.values_list("name", flat=True))
    changed = wanted != current
    if changed:
        user.groups.set(Group.objects.filter(name__in=wanted))
    if user.is_staff or user.is_superuser:
        user.is_staff = user.is_superuser = False
        user.save(update_fields=["is_staff", "is_superuser"])
        changed = True
    user.user_permissions.clear()
    # Drop Django's per-request permission caches.
    for attr in ("_perm_cache", "_user_perm_cache", "_group_perm_cache"):
        if hasattr(user, attr):
            delattr(user, attr)
    return changed


def create_portal_user(username, roles, emp_no=None, *, first_name="", last_name="", sub=None, is_active=True):
    """Create a fully configured BluePortal user (used by tests and fixtures)."""
    from django.contrib.auth import get_user_model

    from .models import UserProfile

    user = get_user_model().objects.create_user(
        username=username, first_name=first_name, last_name=last_name, email=f"{username}@blueportal.test",
        is_active=is_active,
    )
    user.set_unusable_password()
    user.save()
    UserProfile.objects.create(
        user=user, keycloak_sub=sub or f"test-sub-{username}", emp_no=emp_no, roles=list(roles),
        last_synced_at=timezone.now(),
    )
    apply_roles(user, roles)
    return user
