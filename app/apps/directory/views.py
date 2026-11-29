from django.http import Http404
from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.core.pagination import CachedCountPaginator
from apps.hr import selectors

from .forms import DirectoryFilterForm


def paginate(queryset, request, per_page):
    """Return (page, elided page range); bad or out-of-range page numbers are clamped."""
    paginator = CachedCountPaginator(queryset, per_page)
    page = paginator.get_page(request.GET.get("page"))
    page_range = paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1)
    return page, page_range


@require_GET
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


@require_GET
def employee_detail(request, emp_no):
    profile = selectors.get_employee_profile(emp_no)
    if profile is None:
        raise Http404("Employee not found")
    return render(request, "directory/employee_detail.html", {"profile": profile, "employee": profile.employee})
