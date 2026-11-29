from django.contrib.auth.decorators import permission_required
from django.http import Http404
from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.core import charts
from apps.directory.views import paginate
from apps.hr import selectors

STATUS_TABS = [
    (selectors.Status.CURRENT, "Current staff"),
    (selectors.Status.FORMER, "Former staff"),
    (selectors.Status.ALL, "Everyone"),
]


@require_GET
@permission_required("hr.view_department", raise_exception=True)
def department_list(request):
    departments = selectors.department_overview()
    totals = selectors.workforce_totals()
    return render(
        request,
        "departments/department_list.html",
        {"departments": departments, "totals": totals},
    )


@require_GET
@permission_required("hr.view_department", raise_exception=True)
def department_detail(request, dept_no):
    department = selectors.get_department(dept_no)
    if department is None:
        raise Http404("Department not found")

    overview = next((row for row in selectors.department_overview() if row["dept_no"] == dept_no), None)
    titles = selectors.title_headcounts(department=dept_no)

    status = request.GET.get("status", selectors.Status.CURRENT)
    if status not in dict(STATUS_TABS):
        status = selectors.Status.CURRENT
    q = request.GET.get("q", "").strip()[:60]
    sort = request.GET.get("sort", selectors.DEFAULT_SORT)
    if sort not in selectors.SORT_OPTIONS:
        sort = selectors.DEFAULT_SORT
    staff = selectors.search_employees(q=q, department=dept_no, status=status, sort=sort)
    page, page_range = paginate(staff, request, 25)

    return render(
        request,
        "departments/department_detail.html",
        {
            "department": department,
            "overview": overview,
            "title_bars": charts.bar_rows(titles, label="title", value="headcount", total=overview["headcount"] if overview else None),
            "managers": selectors.department_manager_history(dept_no),
            "status": status,
            "status_tabs": STATUS_TABS,
            "q": q,
            "sort": sort,
            "sort_options": [(key, label) for key, (label, _) in selectors.SORT_OPTIONS.items()],
            "page_obj": page,
            "page_range": page_range,
            "employees": selectors.with_latest_assignments(page.object_list),
        },
    )
