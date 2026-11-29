from urllib.parse import urlencode

from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET

from apps.core import charts

from .services import get_dashboard_stats


@require_GET
def index(request):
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
