from datetime import date
from io import StringIO

from django.core.management import call_command

from apps.hr import selectors
from apps.hr.selectors import Status

from .base import HRTestCase, QueryCounter


def emp_nos(queryset):
    return sorted(e.emp_no for e in queryset)


class SearchEmployeesTests(HRTestCase):
    def test_default_returns_current_employees_only(self):
        self.assertEqual(emp_nos(selectors.search_employees()), [10001, 10002, 10003, 10004, 10005, 10007, 10009, 10010])

    def test_status_former_and_all(self):
        self.assertEqual(emp_nos(selectors.search_employees(status=Status.FORMER)), [10006, 10008])
        self.assertEqual(len(selectors.search_employees(status=Status.ALL)), 10)

    def test_search_by_name_prefix_is_case_insensitive(self):
        self.assertEqual(emp_nos(selectors.search_employees(q="geo")), [10001])
        self.assertEqual(emp_nos(selectors.search_employees(q="FACELLO")), [10001])

    def test_search_matches_first_or_last_name(self):
        # "k" starts Kyoichi (first name) and Koblick (last name); Kalloufi is former.
        self.assertEqual(emp_nos(selectors.search_employees(q="k")), [10004, 10005])
        self.assertEqual(emp_nos(selectors.search_employees(q="k", status=Status.ALL)), [10004, 10005, 10008])

    def test_multi_term_search_requires_every_term(self):
        self.assertEqual(emp_nos(selectors.search_employees(q="geo fac")), [10001])
        self.assertEqual(emp_nos(selectors.search_employees(q="geo koblick")), [])

    def test_search_by_employee_number(self):
        self.assertEqual(emp_nos(selectors.search_employees(q="10003")), [10003])
        self.assertEqual(emp_nos(selectors.search_employees(q="10006")), [])  # former, default status
        self.assertEqual(emp_nos(selectors.search_employees(q="10006", status=Status.ALL)), [10006])

    def test_department_filter_uses_current_assignment(self):
        self.assertEqual(emp_nos(selectors.search_employees(department="d001")), [10002, 10009])
        self.assertEqual(emp_nos(selectors.search_employees(department="d005")), [10001, 10005, 10007, 10010])

    def test_department_filter_for_all_staff_uses_latest_assignment(self):
        # Kyoichi moved d001 -> d005, so he counts only for d005.
        # Saniya (former) last worked in d001.
        self.assertEqual(
            emp_nos(selectors.search_employees(department="d001", status=Status.ALL)), [10002, 10008, 10009]
        )
        self.assertEqual(
            emp_nos(selectors.search_employees(department="d005", status=Status.ALL)),
            [10001, 10005, 10006, 10007, 10010],
        )

    def test_title_filter_uses_current_or_latest_title(self):
        self.assertEqual(emp_nos(selectors.search_employees(title="Senior Engineer")), [10001, 10003, 10004])
        # Chirstian was an Engineer before promotion: not a match. Anneke left as an Engineer.
        self.assertEqual(emp_nos(selectors.search_employees(title="Engineer")), [])
        self.assertEqual(emp_nos(selectors.search_employees(title="Engineer", status=Status.ALL)), [10006])

    def test_combined_filters(self):
        result = selectors.search_employees(q="t", department="d005", title="Manager")
        self.assertEqual(emp_nos(result), [10007])

    def test_results_have_no_duplicates(self):
        # Employees with several department/title rows must appear once.
        result = list(selectors.search_employees(status=Status.ALL, sort="name"))
        self.assertEqual(len(result), len({e.emp_no for e in result}))

    def test_sorting(self):
        names = [e.last_name for e in selectors.search_employees(sort="name")]
        self.assertEqual(names, sorted(names))
        hires = [e.hire_date for e in selectors.search_employees(sort="-hire_date")]
        self.assertEqual(hires, sorted(hires, reverse=True))
        self.assertEqual(emp_nos(selectors.search_employees(sort="not-a-sort")), emp_nos(selectors.search_employees()))

    def test_with_latest_assignments_uses_two_queries_for_any_page_size(self):
        employees = list(selectors.search_employees(status=Status.ALL))
        with QueryCounter() as counter:
            selectors.with_latest_assignments(employees)
        self.assertEqual(counter.count, 2)
        by_no = {e.emp_no: e for e in employees}
        self.assertEqual(by_no[10005].latest_assignment.department.dept_name, "Development")
        self.assertEqual(by_no[10005].latest_title.title, "Senior Staff")
        self.assertTrue(by_no[10005].is_current)
        self.assertFalse(by_no[10008].is_current)
        self.assertEqual(by_no[10008].latest_assignment.department_id, "d001")


class ProfileTests(HRTestCase):
    def test_unknown_employee(self):
        self.assertIsNone(selectors.get_employee_profile(99999))

    def test_history_and_current_details(self):
        profile = selectors.get_employee_profile(10005)
        self.assertTrue(profile.is_current)
        self.assertEqual([a.department_id for a in profile.department_history], ["d001", "d005"])
        self.assertEqual([t.title for t in profile.title_history], ["Staff", "Senior Staff"])
        self.assertEqual(profile.latest_assignment.department_id, "d005")
        self.assertEqual(profile.latest_title.title, "Senior Staff")
        self.assertEqual(profile.department_manager.emp_no, 10007)
        self.assertIsNone(profile.end_date)

    def test_tenure_measured_to_snapshot_date(self):
        profile = selectors.get_employee_profile(10005)
        self.assertEqual(profile.as_of, date(2000, 1, 1))
        self.assertEqual(profile.tenure_years, round((date(2000, 1, 1) - date(1989, 9, 12)).days / 365.25, 1))

    def test_former_employee(self):
        profile = selectors.get_employee_profile(10006)
        self.assertFalse(profile.is_current)
        self.assertEqual(profile.end_date, date(2000, 1, 1))
        self.assertIsNone(profile.department_manager)
        self.assertEqual(profile.timeline[-1].kind, "left")

    def test_manager_profile(self):
        profile = selectors.get_employee_profile(10007)
        self.assertTrue(profile.is_manager)
        self.assertIsNone(profile.department_manager)  # does not report to themself
        former = selectors.get_employee_profile(10010)
        self.assertFalse(former.is_manager)
        self.assertEqual(len(former.management_history), 1)

    def test_timeline_is_chronological(self):
        timeline = selectors.get_employee_profile(10005).timeline
        self.assertEqual(timeline[0].kind, "joined")
        self.assertEqual([e.date for e in timeline], sorted(e.date for e in timeline))
        self.assertIn("Moved to Development", [e.label for e in timeline])

    def test_profile_query_count_is_bounded(self):
        with QueryCounter() as counter:
            selectors.get_employee_profile(10005)
        self.assertLessEqual(counter.count, 6)


class StatisticsTests(HRTestCase):
    def test_snapshot_is_latest_recorded_date(self):
        self.assertEqual(selectors.snapshot_date(), date(2000, 1, 1))

    def test_workforce_totals(self):
        totals = selectors.workforce_totals()
        self.assertEqual(totals["total_employees"], 10)
        self.assertEqual(totals["current_employees"], 8)
        self.assertEqual(totals["former_employees"], 2)
        self.assertAlmostEqual(totals["former_pct"], 20.0)
        self.assertEqual(totals["department_count"], 3)

    def test_department_overview(self):
        rows = {row["dept_no"]: row for row in selectors.department_overview()}
        self.assertEqual({k: v["headcount"] for k, v in rows.items()}, {"d001": 2, "d004": 2, "d005": 4})
        self.assertEqual({k: v["all_time"] for k, v in rows.items()}, {"d001": 4, "d004": 3, "d005": 5})
        self.assertEqual(rows["d005"]["manager_name"], "Tzvetan Zielinski")
        self.assertEqual(rows["d001"]["manager_emp_no"], 10009)
        self.assertIsNone(rows["d004"]["manager_emp_no"])
        self.assertAlmostEqual(rows["d005"]["share"], 50.0)
        self.assertEqual(rows["d005"]["fraction"], "0.5000")

    def test_title_headcounts(self):
        counts = {row["title"]: row["headcount"] for row in selectors.title_headcounts()}
        self.assertEqual(counts, {"Senior Engineer": 3, "Manager": 2, "Staff": 1, "Senior Staff": 1, "Technique Leader": 1})
        in_d005 = {row["title"]: row["headcount"] for row in selectors.title_headcounts(department="d005")}
        self.assertEqual(in_d005, {"Senior Engineer": 1, "Senior Staff": 1, "Manager": 1, "Technique Leader": 1})

    def test_hires_by_year(self):
        self.assertEqual(
            [(r["year"], r["hires"]) for r in selectors.hires_by_year()], [(1985, 2), (1986, 3), (1989, 4), (1994, 1)]
        )

    def test_gender_split_is_aggregate_of_current_workforce(self):
        split = {row["code"]: row["count"] for row in selectors.gender_split()}
        self.assertEqual(split, {"M": 4, "F": 4})

    def test_average_tenure(self):
        snapshot = date(2000, 1, 1)
        hires = [date(1986, 6, 26), date(1985, 11, 21), date(1986, 8, 28), date(1986, 12, 1),
                 date(1989, 9, 12), date(1989, 2, 10), date(1985, 2, 18), date(1989, 8, 24)]
        expected = round(sum((snapshot - h).days for h in hires) / len(hires) / 365.25, 1)
        self.assertEqual(selectors.average_tenure_years(), expected)

    def test_recent_hires(self):
        hires = selectors.recent_hires(limit=3)
        self.assertEqual([h["emp_no"] for h in hires], [10008, 10005, 10010])
        self.assertEqual(hires[0]["department"], "Marketing")

    def test_job_titles(self):
        self.assertEqual(
            selectors.job_titles(),
            ["Assistant Engineer", "Engineer", "Manager", "Senior Engineer", "Senior Staff", "Staff", "Technique Leader"],
        )


class SalaryHistoryTests(HRTestCase):
    """Prepared for Phase 3: works, but no view may call it yet."""

    def test_salary_history_is_ordered(self):
        history = selectors.salary_history(10001)
        self.assertEqual([s.salary for s in history], [60117, 88958])
        self.assertTrue(history[-1].is_current)


class QueryCheckCommandTests(HRTestCase):
    def test_command_runs_all_checks(self):
        output = StringIO()
        call_command("check_hr_queries", "--allow-writable", "--max-seconds", "30", stdout=output)
        self.assertIn("queries completed", output.getvalue())
