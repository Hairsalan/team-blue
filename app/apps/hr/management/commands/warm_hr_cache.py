"""
Pre-compute the cached HR statistics so the first visitor gets a fast page.

Runs automatically when the app container starts. Read-only: it only runs
SELECT statements against the employees database.

    docker compose exec app python manage.py warm_hr_cache --refresh
"""

import time

from django.core.management.base import BaseCommand

from apps.core import caching
from apps.core.pagination import CachedCountPaginator
from apps.hr import selectors


class Command(BaseCommand):
    help = "Pre-compute cached HR statistics (dashboard, departments, directory filters)."

    def add_arguments(self, parser):
        parser.add_argument("--refresh", action="store_true", help="Discard cached values and recompute them.")

    def handle(self, *args, refresh, **options):
        started = time.perf_counter()
        if refresh:
            caching.clear_all()  # BluePortal keys only (Redis + MySQL cache table)
        departments = selectors.list_departments()
        tasks = [
            ("snapshot date", selectors.snapshot_date),
            ("departments", selectors.list_departments),
            ("job titles", selectors.job_titles),
            ("workforce totals", selectors.workforce_totals),
            ("average tenure", selectors.average_tenure_years),
            ("department overview", selectors.department_overview),
            ("headcount by title", selectors.title_headcounts),
            ("hires by year", selectors.hires_by_year),
            ("gender split", selectors.gender_split),
            ("latest hires", selectors.recent_hires),
            ("directory default count", lambda: CachedCountPaginator(selectors.search_employees(), 25).count),
        ]
        for department in departments:
            tasks.append(
                (f"{department.dept_no} titles", lambda d=department.dept_no: selectors.title_headcounts(department=d))
            )
            tasks.append(
                (
                    f"{department.dept_no} staff count",
                    lambda d=department.dept_no: CachedCountPaginator(selectors.search_employees(department=d), 25).count,
                )
            )
        for _label, task in tasks:
            task()
        elapsed = time.perf_counter() - started
        self.stdout.write(self.style.SUCCESS(f"HR statistics cached ({len(tasks)} items) in {elapsed:.1f}s."))
