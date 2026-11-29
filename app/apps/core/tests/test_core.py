from django.test import SimpleTestCase
from django.urls import reverse

from apps.core import charts
from apps.hr.tests.base import HRTestCase


class HealthCheckTests(HRTestCase):
    def test_reports_both_databases(self):
        response = self.client.get(reverse("core:healthz"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "databases": {"default": "ok", "employees": "ok"}})
        self.assertIn("no-cache", response["Cache-Control"])

    def test_only_get_is_allowed(self):
        self.assertEqual(self.client.post(reverse("core:healthz")).status_code, 405)


class LayoutAndSecurityTests(HRTestCase):
    def test_security_headers(self):
        response = self.client.get(reverse("dashboard:index"))
        self.assertEqual(response["X-Frame-Options"], "DENY")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response["Referrer-Policy"], "same-origin")

    def test_navigation_marks_active_page(self):
        response = self.client.get(reverse("directory:list"))
        self.assertContains(response, 'href="/employees/" aria-current="page"')
        self.assertContains(response, "Skip to main content")

    def test_unknown_page_uses_branded_404(self):
        response = self.client.get("/does-not-exist/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "find that page", status_code=404)

    def test_pages_reject_post(self):
        for name in ("dashboard:index", "directory:list", "departments:list"):
            self.assertEqual(self.client.post(reverse(name)).status_code, 405, name)


class ChartHelperTests(SimpleTestCase):
    def test_compact_number(self):
        self.assertEqual(charts.compact_number(950), "950")
        self.assertEqual(charts.compact_number(25000), "25K")
        self.assertEqual(charts.compact_number(2500), "2.5K")
        self.assertEqual(charts.compact_number(2_844_047), "2.8M")

    def test_nice_ticks(self):
        self.assertEqual(charts.nice_ticks(25000), [0, 10000, 20000, 30000])
        self.assertEqual(charts.nice_ticks(4), [0, 1, 2, 3, 4])
        self.assertEqual(charts.nice_ticks(0), [0, 1])

    def test_column_chart_marks(self):
        chart = charts.column_chart([("1985", 10), ("1986", 30), ("1987", 20)])
        self.assertEqual(len(chart["columns"]), 3)
        self.assertEqual([c["is_peak"] for c in chart["columns"]], [False, True, False])  # one direct label
        self.assertTrue(all(c["path"].startswith("M") for c in chart["columns"]))
        self.assertTrue(chart["yticks"][0]["is_base"])

    def test_column_bars_are_capped_at_24px(self):
        chart = charts.column_chart([("a", 1)], width=640)
        # path: "M{x},{base} V.. Q.. H.. Q{x+w},..": read the two x coordinates
        parts = chart["columns"][0]["path"].replace(",", " ").split()
        left = float(parts[0][1:])
        right = float(parts[-4])
        self.assertLessEqual(right - left, 24.0 + 1e-6)

    def test_bar_rows_are_relative_to_largest(self):
        rows = charts.bar_rows(
            [{"n": "A", "v": 50}, {"n": "B", "v": 25}], label="n", value="v", total=100
        )
        self.assertEqual([r["fraction"] for r in rows], ["1.0000", "0.5000"])
        self.assertEqual(rows[1]["tip"], "B: 25 employees (25.0%)")

    def test_percentage_filter_never_rounds_small_shares_to_zero(self):
        from apps.core.templatetags.bp_tags import pct

        self.assertEqual(pct(25.63), "25.6%")
        self.assertEqual(pct(0.0037), "<0.1%")
        self.assertEqual(pct(0), "0.0%")
        self.assertEqual(pct("bad"), "")

    def test_segments_skip_empty_parts(self):
        parts = charts.segments([{"label": "A", "count": 3, "share": 75.0}, {"label": "B", "count": 0, "share": 0.0}])
        self.assertEqual(len(parts), 1)
        self.assertEqual(parts[0]["slot"], 1)
