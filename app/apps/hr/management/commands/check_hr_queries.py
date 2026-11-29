"""
Time the main HR queries against the configured employees database.

Read-only: it only runs SELECT statements, through the same read-only
connection the web application uses. Run it against the real data with:

    docker compose exec app python manage.py check_hr_queries
"""

import time

from django.core.management.base import BaseCommand, CommandError
from django.db import connections
from django.test.utils import override_settings

from apps.core.pagination import CachedCountPaginator
from apps.hr import selectors

NO_CACHE = {"default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}


def _directory_page(per_page=25, page_number=1, **filters):
    """Simulate one directory page: COUNT, page rows, and the assignment batch."""
    paginator = CachedCountPaginator(selectors.search_employees(**filters), per_page)
    page = paginator.get_page(paginator.num_pages if page_number == "last" else page_number)
    rows = selectors.with_latest_assignments(page.object_list)
    return f"{paginator.count:,} matches, {len(rows)} rows on page {page.number:,}"


def _profile(emp_no):
    profile = selectors.get_employee_profile(emp_no)
    if profile is None:
        return "not found"
    return f"{len(profile.title_history)} titles, {len(profile.department_history)} departments"


CHECKS = [
    ("Dashboard: workforce totals", lambda: str(selectors.workforce_totals()["current_employees"]) + " current"),
    ("Dashboard: department overview", lambda: f"{len(selectors.department_overview())} departments"),
    ("Dashboard: headcount by title", lambda: f"{len(selectors.title_headcounts())} titles"),
    ("Dashboard: hires by year", lambda: f"{len(selectors.hires_by_year())} years"),
    ("Dashboard: gender split", lambda: f"{len(selectors.gender_split())} groups"),
    ("Dashboard: average tenure", lambda: f"{selectors.average_tenure_years()} years"),
    ("Dashboard: latest hires", lambda: f"{len(selectors.recent_hires())} rows"),
    ("Directory: default page (current)", lambda: _directory_page()),
    ("Directory: search 'georgi'", lambda: _directory_page(q="georgi")),
    ("Directory: search 'geo fac'", lambda: _directory_page(q="geo fac")),
    ("Directory: employee number 10001", lambda: _directory_page(q="10001")),
    ("Directory: department d005", lambda: _directory_page(department="d005")),
    ("Directory: title 'Senior Engineer'", lambda: _directory_page(title="Senior Engineer")),
    ("Directory: d005 + Engineer, all staff", lambda: _directory_page(department="d005", title="Engineer", status="all")),
    ("Directory: former employees", lambda: _directory_page(status="former")),
    ("Directory: sort by last name", lambda: _directory_page(sort="name")),
    ("Directory: last page (all, 100/page)", lambda: _directory_page(per_page=100, page_number="last", status="all")),
    ("Profile: employee 10001", lambda: _profile(10001)),
    ("Department: d005 titles", lambda: f"{len(selectors.title_headcounts(department='d005'))} titles"),
    ("Department: d005 staff page", lambda: _directory_page(department="d005", sort="name")),
]


class Command(BaseCommand):
    help = "Time BluePortal's HR queries against the configured (read-only) employees database."

    def add_arguments(self, parser):
        parser.add_argument("--max-seconds", type=float, default=2.0, help="Fail if any query exceeds this.")
        parser.add_argument(
            "--allow-writable",
            action="store_true",
            help="Do not fail when the employees connection is writable (only for the isolated test database).",
        )

    def handle(self, *args, max_seconds, allow_writable, **options):
        connection = connections["employees"]
        with connection.cursor() as cursor:
            cursor.execute("SELECT DATABASE(), CURRENT_USER(), @@session.transaction_read_only, VERSION()")
            database, user, read_only, version = cursor.fetchone()
        self.stdout.write(f"Database: {database}   user: {user}   MySQL {version}")
        self.stdout.write(f"Read-only session: {'yes' if read_only else 'NO'}")
        if not read_only and not allow_writable:
            raise CommandError("The employees connection is not read-only. Check the database settings.")

        self.stdout.write(f"\n{'Query':<42} {'Time':>9}   Result")
        self.stdout.write("-" * 90)
        slow = []
        # Measure real database time: bypass the cache without clearing the
        # shared cache that the running application uses.
        with override_settings(CACHES=NO_CACHE):
            for label, check in CHECKS:
                started = time.perf_counter()
                result = check()
                elapsed = time.perf_counter() - started
                flag = "" if elapsed <= max_seconds else "  << SLOW"
                if flag:
                    slow.append(label)
                self.stdout.write(f"{label:<42} {elapsed * 1000:>7.0f}ms   {result}{flag}")

        if slow:
            raise CommandError(f"{len(slow)} queries exceeded {max_seconds}s: {', '.join(slow)}")
        self.stdout.write(self.style.SUCCESS(f"\nAll {len(CHECKS)} queries completed within {max_seconds}s."))
