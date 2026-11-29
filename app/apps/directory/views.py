from django.contrib.auth.decorators import permission_required
from django.http import Http404
from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.accounts import authorization
from apps.core.pagination import CachedCountPaginator
from apps.hr import selectors
from apps.hr.models import CURRENT_TO_DATE

from .forms import DirectoryFilterForm


def paginate(queryset, request, per_page):
    """Return (page, elided page range); bad or out-of-range page numbers are clamped."""
    paginator = CachedCountPaginator(queryset, per_page)
    page = paginator.get_page(request.GET.get("page"))
    page_range = paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1)
    return page, page_range


@require_GET
@permission_required("hr.view_employee", raise_exception=True)
def employee_list(request):
    departments = selectors.list_departments()
    form = DirectoryFilterForm(request.GET or None, departments=departments, titles=selectors.job_titles())
    filters = form.filters()

    queryset = selectors.search_employees(
        q=filters.q,
        department=filters.department,
        title=filters.title,
        status=filters.status,
        sort=filters.sort,
    )
    page, page_range = paginate(queryset, request, filters.per_page)
    employees = selectors.with_latest_assignments(page.object_list)

    active_filters = []
    if filters.q:
        active_filters.append(("q", f"Search: {filters.q}"))
    if filters.department:
        active_filters.append(("department", form.department_names.get(filters.department, filters.department)))
    if filters.title:
        active_filters.append(("title", filters.title))
    if filters.status != selectors.Status.CURRENT:
        active_filters.append(("status", dict(selectors.Status.CHOICES)[filters.status]))

    return render(
        request,
        "directory/employee_list.html",
        {
            "form": form,
            "filters": filters,
            "page_obj": page,
            "page_range": page_range,
            "employees": employees,
            "active_filters": active_filters,
        },
    )


def summarize_salaries(history):
    """Headline figures for a salary history (oldest first)."""
    if not history:
        return None
    first, last = history[0], history[-1]
    rows = []
    previous = None
    for row in history:
        change = None
        if previous:
            change = (row.salary - previous.salary) / previous.salary * 100
        rows.append({"salary": row.salary, "from_date": row.from_date, "to_date": row.to_date,
                     "is_current": row.to_date == CURRENT_TO_DATE, "change": change})
        previous = row
    growth = (last.salary - first.salary) / first.salary * 100 if first.salary else None
    return {
        "latest": last.salary,
        "latest_is_current": last.to_date == CURRENT_TO_DATE,
        "first": first.salary,
        "growth": growth,
        "changes": len(history) - 1,
        "rows": list(reversed(rows)),  # newest first for display
    }


@require_GET
@permission_required("hr.view_employee", raise_exception=True)
def employee_detail(request, emp_no):
    profile = selectors.get_employee_profile(emp_no)
    if profile is None:
        raise Http404("Employee not found")

    user = request.user
    show_salary = authorization.can_view_salary(user, emp_no)
    show_personal = authorization.can_view_sensitive_details(user, emp_no)
    salary = None
    if show_salary:
        salary = summarize_salaries(authorization.salary_history_for(request, emp_no))
    if show_salary or show_personal:
        fields = (["salary_history"] if show_salary else []) + (["birth_date", "gender"] if show_personal else [])
        authorization.record_sensitive_view(request, emp_no, fields)

    return render(request, "directory/employee_detail.html", {
        "profile": profile,
        "employee": profile.employee,
        "show_salary": show_salary,
        "show_personal": show_personal,
        "salary": salary,
        "is_own_record": authorization.is_own_record(user, emp_no),
        "access_basis": authorization.access_basis(user, emp_no),
    })
