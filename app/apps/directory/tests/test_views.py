from django.test import override_settings
from django.urls import NoReverseMatch, reverse

from apps.hr.tests.base import HRTestCase, QueryCounter

LIST_URL = reverse("directory:list")


def listed(response):
    return sorted(e.emp_no for e in response.context["employees"])


class DirectoryListTests(HRTestCase):
    def test_default_lists_current_employees(self):
        response = self.client.get(LIST_URL)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "directory/employee_list.html")
        self.assertEqual(listed(response), [10001, 10002, 10003, 10004, 10005, 10007, 10009, 10010])
        self.assertContains(response, "Georgi Facello")
        self.assertNotContains(response, "Anneke Preusig")

    def test_table_shows_number_title_department_and_hire_date(self):
        response = self.client.get(LIST_URL, {"q": "10005"})
        for text in ("Kyoichi Maliniak", "#10005", "Senior Staff", "Development", "12 Sep 1989", "Current"):
            self.assertContains(response, text)

    def test_search_by_name_and_number(self):
        self.assertEqual(listed(self.client.get(LIST_URL, {"q": "geo"})), [10001])
        self.assertEqual(listed(self.client.get(LIST_URL, {"q": "geo fac"})), [10001])
        self.assertEqual(listed(self.client.get(LIST_URL, {"q": "10003"})), [10003])

    def test_filter_by_department_and_title(self):
        self.assertEqual(listed(self.client.get(LIST_URL, {"department": "d004"})), [10003, 10004])
        self.assertEqual(listed(self.client.get(LIST_URL, {"title": "Senior Engineer"})), [10001, 10003, 10004])
        self.assertEqual(listed(self.client.get(LIST_URL, {"department": "d005", "title": "Manager"})), [10007])

    def test_status_filter(self):
        self.assertEqual(listed(self.client.get(LIST_URL, {"status": "former"})), [10006, 10008])
        self.assertEqual(len(listed(self.client.get(LIST_URL, {"status": "all"}))), 10)
        response = self.client.get(LIST_URL, {"status": "former"})
        self.assertContains(response, "Former")

    def test_active_filter_chips_and_reset(self):
        response = self.client.get(LIST_URL, {"department": "d005", "q": "geo"})
        self.assertContains(response, "Search: geo")
        self.assertContains(response, 'aria-label="Remove filter: Development"')
        self.assertContains(response, ">Reset<")

    def test_invalid_parameters_fall_back_to_defaults(self):
        response = self.client.get(LIST_URL, {"department": "d999", "status": "bogus", "sort": "x", "per_page": "7"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(listed(response), [10001, 10002, 10003, 10004, 10005, 10007, 10009, 10010])
        self.assertEqual(response.context["filters"].per_page, 25)

    def test_search_input_is_escaped(self):
        response = self.client.get(LIST_URL, {"q": "<script>alert(1)</script>"})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "<script>alert(1)</script>")
        self.assertContains(response, "&lt;script&gt;")

    def test_overlong_search_is_ignored(self):
        response = self.client.get(LIST_URL, {"q": "x" * 200})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["filters"].q, "")

    def test_empty_result(self):
        response = self.client.get(LIST_URL, {"q": "zzzz"})
        self.assertContains(response, "No employees match these filters")

    def test_never_shows_salary_data(self):
        self.assertNoSalaryData(self.client.get(LIST_URL, {"status": "all"}))


@override_settings(DIRECTORY_PAGE_SIZES=(3, 6))
class DirectoryPaginationTests(HRTestCase):
    def test_pages_preserve_filters(self):
        response = self.client.get(LIST_URL, {"sort": "name"})
        page = response.context["page_obj"]
        self.assertEqual(page.paginator.count, 8)
        self.assertEqual(page.paginator.num_pages, 3)
        self.assertEqual(len(response.context["employees"]), 3)
        self.assertContains(response, "?sort=name&amp;page=2")
        self.assertContains(response, "Showing <strong>1–3</strong> of <strong>8</strong>")

    def test_last_page_and_out_of_range_pages(self):
        self.assertEqual(len(self.client.get(LIST_URL, {"page": 3}).context["employees"]), 2)
        self.assertEqual(self.client.get(LIST_URL, {"page": 999}).context["page_obj"].number, 3)
        self.assertEqual(self.client.get(LIST_URL, {"page": "abc"}).context["page_obj"].number, 1)

    @override_settings(
        CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "pg-tests"},
                "fallback": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}}
    )
    def test_cached_count_is_shared_by_all_sort_orders(self):
        from django.core.cache import cache

        cache.clear()
        self.client.get(LIST_URL, {"sort": "name"})
        with QueryCounter() as counter:
            response = self.client.get(LIST_URL, {"sort": "-hire_date"})
        self.assertEqual(response.context["page_obj"].paginator.count, 8)
        self.assertFalse(any("COUNT(" in sql.upper() for sql in counter.queries), counter.queries)
        cache.clear()

    def test_query_count_does_not_grow_with_page_size(self):
        with QueryCounter() as small:
            self.client.get(LIST_URL, {"per_page": 3})
        with QueryCounter() as large:
            self.client.get(LIST_URL, {"per_page": 6})
        self.assertEqual(small.count, large.count)
        self.assertLessEqual(large.count, 6)


class EmployeeProfileTests(HRTestCase):
    def url(self, emp_no):
        return reverse("directory:detail", args=[emp_no])

    def test_profile_shows_employment_details_and_history(self):
        response = self.client.get(self.url(10005))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "directory/employee_detail.html")
        for text in ("Kyoichi Maliniak", "Senior Staff", "Job title history", "Department history",
                     "Employment timeline", "Moved to Development", "Current employee", "Tzvetan Zielinski"):
            self.assertContains(response, text)
        self.assertContains(response, reverse("departments:detail", args=["d001"]))  # history
        self.assertContains(response, reverse("directory:detail", args=[10007]))  # department manager

    def test_former_employee_profile(self):
        response = self.client.get(self.url(10006))
        self.assertContains(response, "Former employee")
        self.assertContains(response, "Left the company")
        self.assertContains(response, "Last department")

    def test_manager_profile(self):
        response = self.client.get(self.url(10007))
        self.assertContains(response, "Department manager")
        self.assertContains(response, "Management roles")

    def test_unknown_employee_returns_404(self):
        self.assertEqual(self.client.get(self.url(99999)).status_code, 404)

    def test_salary_and_sensitive_fields_are_not_exposed(self):
        response = self.client.get(self.url(10001))
        self.assertNoSalaryData(response)
        content = response.content.decode()
        self.assertNotIn("1953", content)  # Georgi's year of birth
        self.assertNotIn("Male", content)  # gender value
        self.assertContains(response, "Restricted information")
        self.assertContains(response, 'data-restricted="sensitive-data"')

    def test_salary_history_has_no_route_yet(self):
        with self.assertRaises(NoReverseMatch):
            reverse("directory:salary_history", args=[10001])
        self.assertEqual(self.client.get("/employees/10001/salaries/").status_code, 404)
        self.assertEqual(self.client.get("/employees/10001/salary/").status_code, 404)

    def test_profile_query_count_is_bounded(self):
        with QueryCounter() as counter:
            self.client.get(self.url(10005))
        self.assertLessEqual(counter.count, 6)
