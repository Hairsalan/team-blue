from django.urls import reverse

from apps.hr.tests.base import HRTestCase, QueryCounter


def listed(response):
    return sorted(e.emp_no for e in response.context["employees"])


class DepartmentListTests(HRTestCase):
    def test_lists_all_departments_with_headcount_and_manager(self):
        response = self.client.get(reverse("departments:list"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "departments/department_list.html")
        rows = {row["dept_no"]: row for row in response.context["departments"]}
        self.assertEqual(set(rows), {"d001", "d004", "d005"})
        self.assertEqual(rows["d005"]["headcount"], 4)
        for text in ("Marketing", "Production", "Development", "Tzvetan Zielinski", "Sumant Peac", "Vacant"):
            self.assertContains(response, text)
        self.assertContains(response, reverse("departments:detail", args=["d004"]))


class DepartmentDetailTests(HRTestCase):
    url = reverse("departments:detail", args=["d005"])

    def test_shows_details_and_current_employees(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "departments/department_detail.html")
        self.assertEqual(listed(response), [10001, 10005, 10007, 10010])
        self.assertEqual(response.context["overview"]["headcount"], 4)
        for text in ("Development", "Current headcount", "Job titles in this department", "Manager history",
                     "Duangkaew Piveteau", "Tzvetan Zielinski", "Senior Staff"):
            self.assertContains(response, text)

    def test_status_tabs_and_search(self):
        self.assertEqual(listed(self.client.get(self.url, {"status": "former"})), [10006])
        self.assertEqual(listed(self.client.get(self.url, {"status": "all"})), [10001, 10005, 10006, 10007, 10010])
        self.assertEqual(listed(self.client.get(self.url, {"q": "kyo"})), [10005])
        self.assertEqual(listed(self.client.get(self.url, {"status": "nonsense"})), [10001, 10005, 10007, 10010])

    def test_manager_history_order(self):
        managers = self.client.get(self.url).context["managers"]
        self.assertEqual([m.employee_id for m in managers], [10007, 10010])  # newest first

    def test_department_without_manager(self):
        response = self.client.get(reverse("departments:detail", args=["d004"]))
        self.assertContains(response, "Vacant")
        self.assertContains(response, "No managers recorded.")

    def test_unknown_or_malformed_department_returns_404(self):
        self.assertEqual(self.client.get(reverse("departments:detail", args=["d999"])).status_code, 404)
        self.assertEqual(self.client.get("/departments/xyz/").status_code, 404)
        self.assertEqual(self.client.get("/departments/d0051/").status_code, 404)

    def test_never_shows_salary_data(self):
        self.assertNoSalaryData(self.client.get(self.url, {"status": "all"}))

    def test_query_count_is_bounded(self):
        with QueryCounter() as counter:
            self.client.get(self.url)
        self.assertLessEqual(counter.count, 12)
