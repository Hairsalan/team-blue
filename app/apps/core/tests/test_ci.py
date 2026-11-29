"""Phase 6: what the Jenkins pipeline relies on inside the application image."""

import io
import os
import tempfile
import unittest
from xml.etree import ElementTree as ET

from django.conf import settings
from django.test import SimpleTestCase, override_settings

from apps.hr.tests.base import HRTestCase
from blueportal.junit import JUnitTextTestResult, write_junit_xml


def sample_case():
    """A small TestCase with every outcome (built here so discovery never runs it)."""

    class Sample(unittest.TestCase):
        def test_pass(self):
            pass

        def test_fail(self):
            self.assertEqual(1, 2)

        def test_error(self):
            raise RuntimeError("boom")

        @unittest.skip("not today")
        def test_skip(self):
            pass

        def test_subtests(self):
            for value in (1, 2):
                with self.subTest(value=value):
                    self.assertEqual(value, 1)

    return Sample


class JUnitReportTests(SimpleTestCase):
    def run_sample(self):
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(sample_case())
        result = JUnitTextTestResult(io.StringIO(), descriptions=False, verbosity=0)
        suite.run(result)
        handle, path = tempfile.mkstemp(suffix=".xml")
        os.close(handle)
        self.addCleanup(os.unlink, path)
        write_junit_xml(result.records, path)
        return ET.parse(path).getroot()

    def test_outcomes_are_reported_for_jenkins(self):
        suite = self.run_sample()
        self.assertEqual(suite.tag, "testsuite")
        self.assertEqual((suite.get("tests"), suite.get("failures"), suite.get("errors"), suite.get("skipped")),
                         ("5", "2", "1", "1"))
        cases = {case.get("name"): case for case in suite.iter("testcase")}
        self.assertEqual(cases["test_pass"].get("classname"), f"{__name__}.sample_case.<locals>.Sample")
        self.assertEqual(list(cases["test_pass"]), [])
        self.assertIn("AssertionError", cases["test_fail"].find("failure").text)
        self.assertIn("RuntimeError: boom", cases["test_error"].find("error").text)
        self.assertEqual(cases["test_skip"].find("skipped").get("message"), "not today")
        self.assertIn("test_subtests (value=2)", cases)  # the failing subtest, named precisely

    def test_runner_writes_xml_only_when_asked(self):
        from blueportal.test_runner import BluePortalTestRunner

        runner = BluePortalTestRunner(verbosity=0)
        runner.junit_path = "/tmp/report.xml"
        self.assertIs(runner.get_resultclass(), JUnitTextTestResult)
        runner.junit_path = None
        self.assertIsNone(runner.get_resultclass())


class ImageContentsTests(SimpleTestCase):
    def test_realm_file_is_part_of_the_image(self):
        # Phase 6: baked in at build time instead of a bind mount, so the
        # Jenkins agent can deploy the container from any directory.
        self.assertTrue(os.path.isfile(settings.KEYCLOAK_REALM_FILE), settings.KEYCLOAK_REALM_FILE)


class BuildLabelTests(HRTestCase):
    @override_settings(BLUEPORTAL_BUILD="Jenkins #7 · abc1234")
    def test_footer_shows_the_running_build(self):
        response = self.client.get("/")
        self.assertContains(response, "build Jenkins #7 · abc1234")
