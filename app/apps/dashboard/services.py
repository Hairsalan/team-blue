"""Assembles the dashboard's statistics from the HR selectors."""

from apps.hr import selectors


def get_dashboard_stats() -> dict:
    """All dashboard figures. Each underlying selector is cached independently."""
    totals = selectors.workforce_totals()
    departments = selectors.department_overview()
    largest = max(departments, key=lambda d: d["headcount"], default=None)
    return {
        **totals,
        "snapshot": selectors.snapshot_date(),
        "avg_tenure_years": selectors.average_tenure_years(),
        "departments": sorted(departments, key=lambda d: d["headcount"], reverse=True),
        "largest_department": largest,
        "titles": selectors.title_headcounts(),
        "hires_by_year": selectors.hires_by_year(),
        "gender": selectors.gender_split(),
        "recent_hires": selectors.recent_hires(),
    }
