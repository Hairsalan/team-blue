"""
Administrator area.

What an administrator can do here:
- see every BluePortal account, its Keycloak roles and employee mapping;
- disable or re-enable an account's access to BluePortal (takes effect on the
  user's very next request);
- read the audit log.

What an administrator deliberately CANNOT do here: grant roles. Roles are
assigned in Keycloak by the identity administrator, so a BluePortal admin
cannot give themselves the HR role (separation of duties).
"""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import permission_required
from django.contrib.auth.models import Group
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.roles import GROUP_NAMES, ROLE_PERMISSIONS, Role
from apps.audit.models import AuditEvent
from django.core.paginator import Paginator

from apps.audit.services import Category, Outcome, record

PERMISSION_LABELS = {
    "hr.view_employee": "Employee directory and profiles",
    "hr.view_department": "Departments",
    "accounts.view_own_salary": "Own salary history",
    "accounts.view_own_sensitive_data": "Own date of birth and gender",
    "hr.view_salary_history": "Salary history of all employees",
    "hr.view_sensitive_employee_data": "Date of birth and gender of all employees",
    "accounts.view_hr_dashboard": "HR dashboard (aggregate statistics)",
    "accounts.manage_user_access": "Administration: user access",
    "audit.view_auditevent": "Audit log",
    "tickets.submit_ticket": "Submit and follow own HR requests",
    "tickets.manage_tickets": "Manage all HR requests (assign, status, internal notes)",
    "documents.view_general_documents": "Documents shared with all employees",
    "documents.manage_documents": "Manage HR documents, including HR-only",
}


def permission_matrix():
    """Rows of (capability, {role: bool}) built from the live group permissions."""
    granted = {}
    for role in Role.ALL:
        group = Group.objects.filter(name=GROUP_NAMES[role]).prefetch_related("permissions__content_type").first()
        codes = set()
        if group is not None:
            codes = {f"{p.content_type.app_label}.{p.codename}" for p in group.permissions.all()}
        granted[role] = codes
    ordered = list(dict.fromkeys(code for codes in ROLE_PERMISSIONS.values() for code in codes))
    return [
        {"code": code, "label": PERMISSION_LABELS.get(code, code),
         "roles": [{"role": role, "granted": code in granted[role]} for role in Role.ALL]}
        for code in ordered
    ]


def _users():
    User = get_user_model()
    return User.objects.select_related("bp_profile").order_by("username")


@require_GET
@permission_required("accounts.manage_user_access", raise_exception=True)
def overview(request):
    users = list(_users())
    role_counts = {role: 0 for role in Role.ALL}
    for user in users:
        profile = getattr(user, "bp_profile", None)
        for role in (profile.roles if profile else []):
            if role in role_counts:
                role_counts[role] += 1
    context = {
        "user_count": len(users),
        "active_count": sum(1 for u in users if u.is_active),
        "role_counts": [{"label": Role.LABELS[r], "count": role_counts[r]} for r in Role.ALL],
        "matrix": permission_matrix(),
        "role_labels": [Role.LABELS[r] for r in Role.ALL],
        "recent_events": AuditEvent.objects.select_related("actor")[:8]
        if request.user.has_perm("audit.view_auditevent") else [],
        "keycloak_admin_url": settings.KEYCLOAK_ADMIN_CONSOLE_URL,
    }
    return render(request, "administration/overview.html", context)


@require_GET
@permission_required("accounts.manage_user_access", raise_exception=True)
def users(request):
    rows = []
    for user in _users():
        profile = getattr(user, "bp_profile", None)
        rows.append({
            "user": user,
            "emp_no": profile.emp_no if profile else None,
            "roles": [Role.LABELS[r] for r in Role.ALL if profile and r in (profile.roles or [])],
            "synced": profile.last_synced_at if profile else None,
            "is_self": user.pk == request.user.pk,
        })
    return render(request, "administration/users.html", {
        "rows": rows, "keycloak_admin_url": settings.KEYCLOAK_ADMIN_CONSOLE_URL,
    })


@require_POST
@permission_required("accounts.manage_user_access", raise_exception=True)
def set_user_access(request, user_id):
    """Enable or disable a user's BluePortal access (POST + CSRF only)."""
    target = get_object_or_404(get_user_model(), pk=user_id)
    action = request.POST.get("action")
    if action not in ("enable", "disable"):
        messages.error(request, "Unknown action.")
        return redirect("administration:users")
    if target.pk == request.user.pk:
        record(category=Category.ADMINISTRATION, action="user_access.change", outcome=Outcome.DENIED, request=request,
               target=target.get_username(), detail={"requested": action, "reason": "own account"})
        messages.error(request, "You cannot change your own access.")
        return redirect("administration:users")
    target.is_active = action == "enable"
    target.save(update_fields=["is_active"])
    record(category=Category.ADMINISTRATION, action=f"user_access.{action}", request=request,
           target=target.get_username(), target_emp_no=getattr(getattr(target, "bp_profile", None), "emp_no", None))
    messages.success(request, f"Access for {target.get_username()} {'enabled' if target.is_active else 'disabled'}.")
    return redirect("administration:users")


@require_GET
@permission_required("audit.view_auditevent", raise_exception=True)
def audit_log(request):
    category = request.GET.get("category", "")
    events = AuditEvent.objects.select_related("actor")
    if category in AuditEvent.Category.values:
        events = events.filter(category=category)
    else:
        category = ""
    paginator = Paginator(events, 50)  # live table: plain (uncached) counts
    page = paginator.get_page(request.GET.get("page"))
    return render(request, "administration/audit_log.html", {
        "page_obj": page,
        "page_range": paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1),
        "events": page.object_list,
        "categories": AuditEvent.Category.choices,
        "category": category,
    })
