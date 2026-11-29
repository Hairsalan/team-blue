"""
Read-only queries ("selectors") over the original employees database.

All feature modules (dashboard, directory, departments) read HR data only
through these functions, so query logic and performance tuning live in one place.

Performance notes (300,024 employees, 2.8M salaries; indexes cannot be added
because the original schema must stay unchanged):
- Filters use EXISTS sub-queries that follow existing primary keys
  (emp_no, ...) and the dept_no index, so they never multiply rows.
- A result page loads departments and titles for its employees in two batch
  queries (no per-row queries).
- Aggregate statistics and reference data are cached (Redis, then the MySQL
  cache table; see apps.core.caching); the data never changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from django.conf import settings
from django.db.models import Avg, Count, DateField, Exists, F, Func, IntegerField, Max, OuterRef, Q, Subquery, Value
from django.db.models.functions import ExtractYear

from apps.core import caching

from .models import CURRENT_TO_DATE, Department, DepartmentAssignment, DepartmentManager, Employee, Salary, Title

CACHE_PREFIX = "bp:hr:v1:"


class Status:
    CURRENT = "current"
    FORMER = "former"
    ALL = "all"
    CHOICES = [
        (CURRENT, "Current employees"),
        (FORMER, "Former employees"),
        (ALL, "All employees"),
    ]


#: sort key -> (label, ORDER BY fields). Every ordering ends with a unique key
#: so pagination is stable.
SORT_OPTIONS = {
    "emp_no": ("Employee number", ("emp_no",)),
    "name": ("Last name (A-Z)", ("last_name", "first_name", "emp_no")),
    "-hire_date": ("Most recently hired", ("-hire_date", "-emp_no")),
    "hire_date": ("Longest serving", ("hire_date", "emp_no")),
}
DEFAULT_SORT = "emp_no"

MAX_SEARCH_TERMS = 4


def _cached(key, compute, timeout=None):
    """Return the cached value for key, computing and storing it when missing.

    Redis first, then the MySQL cache table, then the database (apps.core.caching).
    Only aggregate statistics and reference data use this: the same for every
    user and never salaries or personal data.
    """
    return caching.get_or_compute(CACHE_PREFIX + key, compute,
                                  settings.HR_STATS_CACHE_SECONDS if timeout is None else timeout)


# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------
def snapshot_date() -> date | None:
    """The most recent date recorded in the data set (test_db ends in 2002).

    Used as "today" for tenure calculations, so figures are meaningful for a
    historical data set.
    """

    def compute():
        result = DepartmentAssignment.objects.aggregate(
            latest_start=Max("from_date"),
            latest_end=Max("to_date", filter=Q(to_date__lt=CURRENT_TO_DATE)),
        )
        candidates = [d for d in (result["latest_start"], result["latest_end"]) if d]
        return max(candidates) if candidates else None

    return _cached("snapshot", compute, timeout=86400)


def list_departments() -> list[Department]:
    return _cached("departments", lambda: list(Department.objects.order_by("dept_no")))


def job_titles() -> list[str]:
    return _cached(
        "titles",
        lambda: list(Title.objects.order_by("title").values_list("title", flat=True).distinct()),
        timeout=86400,
    )


# ---------------------------------------------------------------------------
# Directory search
# ---------------------------------------------------------------------------
def _current_row_exists(model, **conditions):
    """EXISTS: the employee has a current (to_date 9999-01-01) row matching conditions."""
    return Exists(model.objects.filter(employee=OuterRef("pk"), to_date=CURRENT_TO_DATE, **conditions))


def _latest_row_exists(model, **conditions):
    """EXISTS: the employee's most recent row (current or last before leaving) matches."""
    latest_end = (
        model.objects.filter(employee=OuterRef("employee"))
        .order_by()
        .values("employee")
        .annotate(latest=Max("to_date"))
        .values("latest")
    )
    return Exists(model.objects.filter(employee=OuterRef("pk"), to_date=Subquery(latest_end), **conditions))


def search_employees(*, q="", department="", title="", status=Status.CURRENT, sort=DEFAULT_SORT):
    """Return a lazy, ordered queryset of employees matching the filters.

    - q: an employee number, or up to four name terms; each term must match the
      start of the first or last name ("geo fac" finds Georgi Facello).
    - department / title: match the employee's current assignment (for current
      employees) or most recent one (for former employees).
    - status: current, former or all.
    """
    queryset = Employee.objects.all()

    q = (q or "").strip()
    if q:
        if q.isdigit():
            queryset = queryset.filter(emp_no=int(q))
        else:
            for term in q.split()[:MAX_SEARCH_TERMS]:
                queryset = queryset.filter(Q(first_name__istartswith=term) | Q(last_name__istartswith=term))

    # A current row in the chosen department already proves the employee is
    # current, so the separate "is current" check is skipped in that case.
    if status == Status.CURRENT and not department:
        queryset = queryset.filter(_current_row_exists(DepartmentAssignment))
    elif status == Status.FORMER:
        queryset = queryset.filter(~_current_row_exists(DepartmentAssignment))

    # For current employees, "latest" is simply the current row, which is much cheaper.
    row_filter = _current_row_exists if status == Status.CURRENT else _latest_row_exists
    if department:
        queryset = queryset.filter(row_filter(DepartmentAssignment, department_id=department))
    if title:
        queryset = queryset.filter(row_filter(Title, title=title))

    ordering = SORT_OPTIONS.get(sort, SORT_OPTIONS[DEFAULT_SORT])[1]
    return queryset.order_by(*ordering)


def with_latest_assignments(employees):
    """Attach latest_assignment, latest_title and is_current to each employee.

    Uses exactly two queries for the whole page, whatever its size.
    """
    employees = list(employees)
    ids = [employee.emp_no for employee in employees]
    latest_assignment, latest_title = {}, {}
    if ids:
        assignments = (
            DepartmentAssignment.objects.filter(employee_id__in=ids)
            .select_related("department")
            .order_by("employee_id", "to_date", "from_date")
        )
        for assignment in assignments:
            latest_assignment[assignment.employee_id] = assignment  # last row wins = latest
        titles = Title.objects.filter(employee_id__in=ids).order_by("employee_id", "to_date", "from_date")
        for title in titles:
            latest_title[title.employee_id] = title
    for employee in employees:
        assignment = latest_assignment.get(employee.emp_no)
        employee.latest_assignment = assignment
        employee.latest_title = latest_title.get(employee.emp_no)
        employee.is_current = bool(assignment and assignment.is_current)
    return employees


# ---------------------------------------------------------------------------
# Employee profile
# ---------------------------------------------------------------------------
@dataclass
class TimelineEvent:
    date: date
    kind: str  # joined | title | department | manager | manager_end | left
    label: str


@dataclass
class EmployeeProfile:
    employee: Employee
    department_history: list
    title_history: list
    management_history: list
    latest_assignment: DepartmentAssignment | None
    latest_title: Title | None
    department_manager: Employee | None
    is_current: bool
    end_date: date | None
    tenure_years: float | None
    as_of: date | None
    timeline: list = field(default_factory=list)

    @property
    def is_manager(self):
        return any(term.is_current for term in self.management_history)


def _years_between(start, end):
    if not start or not end:
        return None
    return round((end - start).days / 365.25, 1)


def get_employee_profile(emp_no) -> EmployeeProfile | None:
    """Everything shown on a profile page, or None if the employee does not exist.

    Salary data is deliberately NOT included (restricted until Phase 3).
    """
    employee = Employee.objects.filter(pk=emp_no).first()
    if employee is None:
        return None

    department_history = list(
        DepartmentAssignment.objects.filter(employee=employee).select_related("department").order_by("from_date", "to_date")
    )
    title_history = list(Title.objects.filter(employee=employee).order_by("from_date", "to_date"))
    management_history = list(
        DepartmentManager.objects.filter(employee=employee).select_related("department").order_by("from_date")
    )

    latest_assignment = max(department_history, key=lambda a: (a.to_date, a.from_date), default=None)
    latest_title = max(title_history, key=lambda t: (t.to_date or CURRENT_TO_DATE, t.from_date), default=None)
    is_current = bool(latest_assignment and latest_assignment.is_current)
    end_date = None if is_current or latest_assignment is None else latest_assignment.to_date

    department_manager = None
    if is_current:
        term = (
            DepartmentManager.objects.filter(department_id=latest_assignment.department_id, to_date=CURRENT_TO_DATE)
            .select_related("employee")
            .order_by("-from_date")
            .first()
        )
        if term and term.employee_id != employee.emp_no:
            department_manager = term.employee

    as_of = snapshot_date() if is_current else end_date
    profile = EmployeeProfile(
        employee=employee,
        department_history=department_history,
        title_history=title_history,
        management_history=management_history,
        latest_assignment=latest_assignment,
        latest_title=latest_title,
        department_manager=department_manager,
        is_current=is_current,
        end_date=end_date,
        tenure_years=_years_between(employee.hire_date, as_of),
        as_of=as_of,
    )
    profile.timeline = _build_timeline(profile)
    return profile


def _build_timeline(profile):
    events = [TimelineEvent(profile.employee.hire_date, "joined", "Joined the company")]
    for index, assignment in enumerate(profile.department_history):
        verb = "Assigned to" if index == 0 else "Moved to"
        events.append(TimelineEvent(assignment.from_date, "department", f"{verb} {assignment.department.dept_name}"))
    for index, title in enumerate(profile.title_history):
        verb = "Started as" if index == 0 else "Became"
        events.append(TimelineEvent(title.from_date, "title", f"{verb} {title.title}"))
    for term in profile.management_history:
        events.append(TimelineEvent(term.from_date, "manager", f"Appointed manager of {term.department.dept_name}"))
        if not term.is_current:
            events.append(
                TimelineEvent(term.to_date, "manager_end", f"Manager term ended ({term.department.dept_name})")
            )
    if profile.end_date:
        events.append(TimelineEvent(profile.end_date, "left", "Left the company"))
    order = {"joined": 0, "department": 1, "title": 2, "manager": 3, "manager_end": 4, "left": 5}
    return sorted(events, key=lambda e: (e.date, order[e.kind]))


# ---------------------------------------------------------------------------
# Restricted: salary history (prepared for Phase 3, not exposed by any view)
# ---------------------------------------------------------------------------
def salary_history(emp_no) -> list[Salary]:
    """RESTRICTED - HR only.

    No view calls this in Phase 2. In Phase 3 it may only be called after the
    caller has passed the "hr.view_salary_history" permission check, and each
    access will be written to the audit log.
    """
    return list(Salary.objects.filter(employee_id=emp_no).order_by("from_date"))


# ---------------------------------------------------------------------------
# Statistics (cached)
# ---------------------------------------------------------------------------
def workforce_totals() -> dict:
    def compute():
        total = Employee.objects.count()
        current = (
            DepartmentAssignment.objects.filter(to_date=CURRENT_TO_DATE)
            .aggregate(n=Count("employee", distinct=True))["n"]
        )
        return {
            "total_employees": total,
            "current_employees": current,
            "former_employees": total - current,
            "former_pct": (total - current) / total * 100 if total else 0.0,
            "department_count": Department.objects.count(),
        }

    return _cached("totals", compute)


def average_tenure_years() -> float | None:
    """Average tenure of current employees, measured up to the snapshot date."""

    def compute():
        as_of = snapshot_date()
        if as_of is None:
            return None
        days = Func(
            Value(as_of, output_field=DateField()), F("hire_date"), function="DATEDIFF", output_field=IntegerField()
        )
        average = (
            Employee.objects.filter(_current_row_exists(DepartmentAssignment)).aggregate(avg=Avg(days))["avg"]
        )
        return round(float(average) / 365.25, 1) if average is not None else None

    return _cached("avg-tenure", compute)


def department_overview() -> list[dict]:
    """One row per department: headcount, share, all-time staff, current manager."""

    def compute():
        current_counts = dict(
            DepartmentAssignment.objects.filter(to_date=CURRENT_TO_DATE)
            .values_list("department_id")
            .annotate(n=Count("employee", distinct=True))
            .order_by()
        )
        all_time_counts = dict(
            DepartmentAssignment.objects.values_list("department_id")
            .annotate(n=Count("employee", distinct=True))
            .order_by()
        )
        managers = {
            term.department_id: term
            for term in DepartmentManager.objects.filter(to_date=CURRENT_TO_DATE).select_related("employee")
        }
        total_current = sum(current_counts.values())
        rows = []
        for department in Department.objects.order_by("dept_no"):
            headcount = current_counts.get(department.dept_no, 0)
            manager = managers.get(department.dept_no)
            share = headcount / total_current * 100 if total_current else 0.0
            rows.append(
                {
                    "dept_no": department.dept_no,
                    "name": department.dept_name,
                    "headcount": headcount,
                    "share": share,
                    "fraction": f"{share / 100:.4f}",  # 0..1, pre-formatted for CSS
                    "all_time": all_time_counts.get(department.dept_no, 0),
                    "manager_emp_no": manager.employee_id if manager else None,
                    "manager_name": manager.employee.full_name if manager else None,
                    "manager_since": manager.from_date if manager else None,
                }
            )
        return rows

    return _cached("dept-overview", compute)


def title_headcounts(department: str = "") -> list[dict]:
    """Current employees per job title, optionally within one department."""

    def compute():
        queryset = Title.objects.filter(to_date=CURRENT_TO_DATE)
        if department:
            queryset = queryset.filter(
                Exists(
                    DepartmentAssignment.objects.filter(
                        employee=OuterRef("employee"), department_id=department, to_date=CURRENT_TO_DATE
                    )
                )
            )
        return list(
            queryset.values("title").annotate(headcount=Count("employee", distinct=True)).order_by("-headcount", "title")
        )

    return _cached(f"titles-headcount:{department or 'all'}", compute)


def hires_by_year() -> list[dict]:
    return _cached(
        "hires-by-year",
        lambda: list(
            Employee.objects.annotate(year=ExtractYear("hire_date"))
            .values("year")
            .annotate(hires=Count("*"))
            .order_by("year")
        ),
    )


def gender_split() -> list[dict]:
    """Aggregate gender distribution of the current workforce (no individual data)."""

    def compute():
        counts = dict(
            Employee.objects.filter(_current_row_exists(DepartmentAssignment))
            .values_list("gender")
            .annotate(n=Count("*"))
            .order_by()
        )
        total = sum(counts.values())
        return [
            {
                "code": code,
                "label": label,
                "count": counts.get(code, 0),
                "share": counts.get(code, 0) / total * 100 if total else 0.0,
            }
            for code, label in Employee.Gender.choices
        ]

    return _cached("gender-split", compute)


def recent_hires(limit=6) -> list[dict]:
    def compute():
        employees = with_latest_assignments(Employee.objects.order_by("-hire_date", "-emp_no")[:limit])
        return [
            {
                "emp_no": e.emp_no,
                "name": e.full_name,
                "initials": e.initials,
                "hire_date": e.hire_date,
                "title": e.latest_title.title if e.latest_title else None,
                "department": e.latest_assignment.department.dept_name if e.latest_assignment else None,
            }
            for e in employees
        ]

    return _cached(f"recent-hires:{limit}", compute)


# ---------------------------------------------------------------------------
# Department detail
# ---------------------------------------------------------------------------
def get_department(dept_no) -> Department | None:
    return Department.objects.filter(pk=dept_no).first()


def department_manager_history(dept_no) -> list[DepartmentManager]:
    return list(
        DepartmentManager.objects.filter(department_id=dept_no).select_related("employee").order_by("-from_date")
    )
