from urllib.parse import urlencode

from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET

from apps.accounts.authorization import employee_number
from apps.core import charts

from .services import get_dashboard_stats


@require_GET
def index(request):
    """Home page. HR and administrators see the HR dashboard; employees are sent
    to their own profile (the dashboard's workforce statistics are HR information)."""
    if not request.user.has_perm("accounts.view_hr_dashboard"):
        if employee_number(request.user) is not None:
            return redirect("accounts:me")
        if request.user.has_perm("hr.view_employee"):
            return redirect("directory:list")
        raise PermissionDenied
    stats = get_dashboard_stats()
    current = stats["current_employees"]
    hires = [(str(row["year"]), row["hires"]) for row in stats["hires_by_year"]]
    peak = max(stats["hires_by_year"], key=lambda r: r["hires"], default=None)
    context = {
        "stats": stats,
        "department_bars": charts.bar_rows(
            stats["departments"],
            label="name",
            value="headcount",
            total=current,
            url=lambda d: reverse("departments:detail", args=[d["dept_no"]]),
        ),
        "title_bars": charts.bar_rows(
            stats["titles"],
            label="title",
            value="headcount",
            total=current,
            url=lambda t: f"{reverse('directory:list')}?{urlencode({'title': t['title']})}",
        ),
        "hires_chart": charts.column_chart(hires, unit="hires"),
        "hires_peak": peak,
        "gender_segments": charts.segments(stats["gender"]),
    }
    return render(request, "dashboard/index.html", context)
