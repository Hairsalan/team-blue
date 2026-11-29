from io import StringIO

from django.test import override_settings
from django.urls import reverse

from apps.hr.tests.base import HRTestCase, QueryCounter

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "dashboard-tests"},
          "fallback": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}


class DashboardViewTests(HRTestCase):
    def test_renders_with_statistics(self):
        response = self.client.get(reverse("dashboard:index"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "dashboard/index.html")
        stats = response.context["stats"]
        self.assertEqual(stats["total_employees"], 10)
        self.assertEqual(stats["current_employees"], 8)
        self.assertEqual(stats["former_employees"], 2)
        self.assertEqual(stats["department_count"], 3)
        self.assertEqual(stats["largest_department"]["name"], "Development")
        self.assertEqual([d["dept_no"] for d in stats["departments"]][0], "d005")  # sorted by headcount

    def test_shows_department_distribution_and_charts(self):
        response = self.client.get(reverse("dashboard:index"))
        for text in ("Current workforce", "Headcount by department", "Workforce by job title", "Hires per year",
                     "Gender distribution", "Latest hires", "Departments at a glance", "Development", "Marketing"):
            self.assertContains(response, text)
        self.assertContains(response, 'class="chart__svg"')
        self.assertContains(response, "View as table")
        self.assertContains(response, reverse("departments:detail", args=["d005"]))
        self.assertContains(response, "/employees/?title=Senior+Engineer")

    def test_chart_has_one_column_per_hire_year(self):
        chart = self.client.get(reverse("dashboard:index")).context["hires_chart"]
        self.assertEqual([c["label"] for c in chart["columns"]], ["1985", "1986", "1989", "1994"])

    def test_never_shows_salary_data(self):
        self.assertNoSalaryData(self.client.get(reverse("dashboard:index")))

    def test_query_count_is_bounded(self):
        with QueryCounter() as counter:
            self.client.get(reverse("dashboard:index"))
        self.assertLessEqual(counter.count, 16)

    @override_settings(CACHES=LOCMEM)
    def test_warm_cache_command_makes_first_visit_query_free(self):
        from django.core.cache import cache
        from django.core.management import call_command

        cache.clear()
        call_command("warm_hr_cache", stdout=StringIO())
        with QueryCounter() as counter:
            self.client.get(reverse("dashboard:index"))
        self.assertEqual(counter.count, 0, counter.queries)
        cache.clear()

    @override_settings(CACHES=LOCMEM)
    def test_statistics_are_cached(self):
        from django.core.cache import cache

        cache.clear()
        self.client.get(reverse("dashboard:index"))
        with QueryCounter() as counter:
            response = self.client.get(reverse("dashboard:index"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(counter.count, 0, counter.queries)
        cache.clear()
