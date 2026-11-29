"""
Object-level authorization rules for sensitive employee data.

Views must use these functions, never ad-hoc checks, so the rules live in
one place and are covered by the permission-matrix tests:

    salary history      HR (any employee)  |  Employee role (own record only)
    date of birth/gender HR (any employee) |  Employee role (own record only)
    Administrator       nothing sensitive unless the user ALSO has the HR role
"""

from django.core.exceptions import PermissionDenied

from apps.audit.services import Category, Outcome, record
from apps.hr import selectors

from .models import UserProfile


def employee_number(user):
    """The employee number linked to this user's Keycloak account, or None."""
    if not user.is_authenticated:
        return None
    try:
        return user.bp_profile.emp_no
    except UserProfile.DoesNotExist:
        return None


def is_own_record(user, emp_no):
    own = employee_number(user)
    return own is not None and emp_no is not None and int(own) == int(emp_no)


def can_view_salary(user, emp_no):
    if user.has_perm("hr.view_salary_history"):
        return True
    return user.has_perm("accounts.view_own_salary") and is_own_record(user, emp_no)


def can_view_sensitive_details(user, emp_no):
    if user.has_perm("hr.view_sensitive_employee_data"):
        return True
    return user.has_perm("accounts.view_own_sensitive_data") and is_own_record(user, emp_no)


def access_basis(user, emp_no):
    """Why access is allowed (stored in the audit log)."""
    if user.has_perm("hr.view_salary_history") or user.has_perm("hr.view_sensitive_employee_data"):
        return "hr_role"
    return "own_record" if is_own_record(user, emp_no) else "none"


def salary_history_for(request, emp_no):
    """The ONLY way views obtain salary data. Denials are audited and raise 403."""
    if not can_view_salary(request.user, emp_no):
        record(category=Category.SENSITIVE_DATA, action="salary_history.view", outcome=Outcome.DENIED,
               request=request, target_emp_no=emp_no)
        raise PermissionDenied("You are not allowed to view this salary history.")
    return selectors.salary_history(emp_no)


def record_sensitive_view(request, emp_no, fields):
    """Audit a granted view of sensitive data. Fails closed: if the event cannot be
    stored, the exception propagates and the page is not rendered."""
    record(category=Category.SENSITIVE_DATA, action="employee_sensitive.view", outcome=Outcome.SUCCESS,
           request=request, target_emp_no=emp_no,
           detail={"fields": sorted(fields), "basis": access_basis(request.user, emp_no)}, required=True)
