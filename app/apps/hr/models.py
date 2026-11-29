"""
Unmanaged models mapping the ORIGINAL datacharmer/test_db "employees" schema.

- managed = False: Django never creates, alters or drops these tables.
- MIGRATION_MODULES = {"hr": None}: these models never get migrations.
- The router sends every query to the "employees" database alias.
- ReadOnlyModel refuses save/update/delete (see readonly.py).

Composite primary keys use Django 5.2's CompositePrimaryKey, matching the
original table definitions exactly. Current records have to_date 9999-01-01.
"""

from datetime import date

from django.db import models

from .readonly import ReadOnlyModel

#: test_db marks "still valid" rows with this end date.
CURRENT_TO_DATE = date(9999, 1, 1)


class Department(ReadOnlyModel):
    dept_no = models.CharField(primary_key=True, max_length=4)
    dept_name = models.CharField(max_length=40, unique=True)

    class Meta:
        managed = False
        db_table = "departments"
        ordering = ["dept_no"]
        default_permissions = ("view",)

    def __str__(self):
        return self.dept_name


class Employee(ReadOnlyModel):
    class Gender(models.TextChoices):
        MALE = "M", "Male"
        FEMALE = "F", "Female"

    emp_no = models.IntegerField(primary_key=True)
    birth_date = models.DateField()  # sensitive: restricted to HR (Phase 3)
    first_name = models.CharField(max_length=14)
    last_name = models.CharField(max_length=16)
    gender = models.CharField(max_length=1, choices=Gender.choices)  # sensitive (Phase 3)
    hire_date = models.DateField()

    class Meta:
        managed = False
        db_table = "employees"
        default_permissions = ("view",)
        permissions = [
            ("view_sensitive_employee_data", "Can view sensitive employee data (date of birth, gender)"),
        ]

    def __str__(self):
        return f"{self.full_name} (#{self.emp_no})"

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    @property
    def initials(self):
        return f"{self.first_name[:1]}{self.last_name[:1]}".upper()


class DepartmentAssignment(ReadOnlyModel):
    """Table dept_emp: which department an employee belonged to, and when."""

    pk = models.CompositePrimaryKey("employee_id", "department_id")
    employee = models.ForeignKey(
        Employee, on_delete=models.DO_NOTHING, db_column="emp_no", related_name="department_assignments"
    )
    department = models.ForeignKey(
        Department, on_delete=models.DO_NOTHING, db_column="dept_no", related_name="assignments"
    )
    from_date = models.DateField()
    to_date = models.DateField()

    class Meta:
        managed = False
        db_table = "dept_emp"
        default_permissions = ("view",)

    @property
    def is_current(self):
        return self.to_date == CURRENT_TO_DATE


class DepartmentManager(ReadOnlyModel):
    """Table dept_manager: department managers over time."""

    pk = models.CompositePrimaryKey("employee_id", "department_id")
    employee = models.ForeignKey(
        Employee, on_delete=models.DO_NOTHING, db_column="emp_no", related_name="management_terms"
    )
    department = models.ForeignKey(
        Department, on_delete=models.DO_NOTHING, db_column="dept_no", related_name="manager_terms"
    )
    from_date = models.DateField()
    to_date = models.DateField()

    class Meta:
        managed = False
        db_table = "dept_manager"
        default_permissions = ("view",)

    @property
    def is_current(self):
        return self.to_date == CURRENT_TO_DATE


class Title(ReadOnlyModel):
    """Table titles: job titles over time."""

    pk = models.CompositePrimaryKey("employee_id", "title", "from_date")
    employee = models.ForeignKey(Employee, on_delete=models.DO_NOTHING, db_column="emp_no", related_name="titles")
    title = models.CharField(max_length=50)
    from_date = models.DateField()
    to_date = models.DateField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = "titles"
        default_permissions = ("view",)

    @property
    def is_current(self):
        return self.to_date == CURRENT_TO_DATE


class Salary(ReadOnlyModel):
    """Table salaries. RESTRICTED: never rendered until RBAC exists (Phase 3)."""

    pk = models.CompositePrimaryKey("employee_id", "from_date")
    employee = models.ForeignKey(
        Employee, on_delete=models.DO_NOTHING, db_column="emp_no", related_name="salaries"
    )
    salary = models.IntegerField()
    from_date = models.DateField()
    to_date = models.DateField()

    class Meta:
        managed = False
        db_table = "salaries"
        default_permissions = ()
        permissions = [("view_salary_history", "Can view salary history")]

    @property
    def is_current(self):
        return self.to_date == CURRENT_TO_DATE
