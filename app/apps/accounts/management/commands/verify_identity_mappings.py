"""
Verify that every account in the Keycloak realm file maps to a real employee.

Read-only: checks the realm definition against employees.employees and the
accounts already known to BluePortal. Run it after editing the realm file:

    docker compose exec app python manage.py verify_identity_mappings
"""

import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import UserProfile
from apps.accounts.roles import Role, portal_roles
from apps.hr.models import CURRENT_TO_DATE, DepartmentAssignment, Employee


def check_realm_users(realm):
    """Return (rows, problems) for the users defined in a realm export."""
    rows, problems, seen = [], [], {}
    for user in realm.get("users", []):
        username = user.get("username", "?")
        roles = portal_roles(user.get("realmRoles", []))
        values = (user.get("attributes") or {}).get("employee_number") or []
        raw = values[0] if len(values) == 1 else None
        row = {"username": username, "roles": roles, "emp_no": raw, "employee": "", "status": "OK"}
        if not roles:
            row["status"] = "no BluePortal role"
        elif len(values) > 1:
            row["status"] = "more than one employee_number"
        elif raw is None:
            if Role.EMPLOYEE in roles:
                row["status"] = "employee role without employee_number"
        elif not str(raw).isdigit():
            row["status"] = "employee_number is not numeric"
        else:
            emp_no = int(raw)
            employee = Employee.objects.filter(pk=emp_no).first()
            if employee is None:
                row["status"] = "employee_number does not exist"
            else:
                current = DepartmentAssignment.objects.filter(employee_id=emp_no, to_date=CURRENT_TO_DATE).exists()
                row["employee"] = f"{employee.full_name} ({'current' if current else 'former'})"
                if emp_no in seen:
                    row["status"] = f"employee_number also used by {seen[emp_no]}"
                seen[emp_no] = username
                other = UserProfile.objects.filter(emp_no=emp_no).exclude(user__username=username).first()
                if other is not None:
                    row["status"] = f"employee_number already linked to BluePortal user {other.user.username}"
        if row["status"] != "OK":
            problems.append(row)
        rows.append(row)
    return rows, problems


class Command(BaseCommand):
    help = "Check that Keycloak realm accounts map to existing employee records."

    def add_arguments(self, parser):
        parser.add_argument("realm_file", nargs="?", default=None, help="Path to the realm JSON file.")

    def handle(self, *args, realm_file=None, **options):
        path = realm_file or settings.KEYCLOAK_REALM_FILE
        try:
            with open(path, encoding="utf-8") as fh:
                realm = json.load(fh)
        except (OSError, ValueError) as exc:
            raise CommandError(f"Cannot read realm file {path}: {exc}")

        rows, problems = check_realm_users(realm)
        self.stdout.write(f"Realm '{realm.get('realm')}' from {path}\n")
        self.stdout.write(f"{'Username':<16} {'Roles':<16} {'Employee no.':<13} {'Employee record':<34} Status")
        self.stdout.write("-" * 100)
        for row in rows:
            self.stdout.write(
                f"{row['username']:<16} {','.join(row['roles']) or '-':<16} {row['emp_no'] or '-':<13} "
                f"{row['employee'] or '-':<34} {row['status']}"
            )
        if problems:
            raise CommandError(f"{len(problems)} account(s) have an invalid employee mapping.")
        self.stdout.write(self.style.SUCCESS(f"\nAll {len(rows)} account mappings are valid."))
