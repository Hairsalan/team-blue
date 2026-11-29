"""
BluePortal roles and the single source of truth for what each role may do.

Keycloak realm roles (employee, hr, admin) are mapped 1:1 to Django groups.
At every sign-in the user's groups are reset to exactly the roles in their
Keycloak token, and each group's permissions are reset to exactly the list
below whenever migrations run. Nothing granted by hand in the database
survives either step, which prevents privilege drift and escalation.
"""


class Role:
    EMPLOYEE = "employee"
    HR = "hr"
    ADMIN = "admin"
    ALL = (EMPLOYEE, HR, ADMIN)
    LABELS = {EMPLOYEE: "Employee", HR: "HR", ADMIN: "Administrator"}


GROUP_NAMES = {
    Role.EMPLOYEE: "BluePortal Employee",
    Role.HR: "BluePortal HR",
    Role.ADMIN: "BluePortal Administrator",
}

# Browse the directory, employee profiles (non-sensitive fields) and departments.
_DIRECTORY = ["hr.view_employee", "hr.view_department"]

ROLE_PERMISSIONS = {
    Role.EMPLOYEE: _DIRECTORY + [
        "accounts.view_own_salary",           # own salary history only
        "accounts.view_own_sensitive_data",   # own date of birth and gender only
        "tickets.submit_ticket",              # submit and follow OWN HR requests
        "documents.view_general_documents",   # documents shared with all employees
    ],
    Role.HR: _DIRECTORY + [
        "hr.view_salary_history",             # every employee's salary history
        "hr.view_sensitive_employee_data",    # every employee's date of birth and gender
        "accounts.view_hr_dashboard",
        "tickets.manage_tickets",             # every HR request: assign, status, respond, internal notes
        "documents.manage_documents",         # upload/edit/remove; includes HR-only documents
    ],
    Role.ADMIN: _DIRECTORY + [
        "accounts.view_hr_dashboard",         # aggregate statistics only
        "accounts.manage_user_access",        # administration area
        "audit.view_auditevent",              # audit log
        # Deliberately NO salary, sensitive-data, ticket or document permission.
        # An administrator gets them only if Keycloak also assigns the "hr" role.
    ],
}


def portal_roles(claim_value):
    """Return the BluePortal roles found in a token's roles claim (others ignored)."""
    if not isinstance(claim_value, (list, tuple)):
        return []
    return [role for role in Role.ALL if role in claim_value]
