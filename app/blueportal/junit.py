"""
JUnit XML test report for Jenkins (Phase 6), standard library only.

The test runner uses JUnitTextTestResult when BLUEPORTAL_JUNIT_XML names an
output file. Console output is unchanged; each test's outcome and duration are
also recorded and written as JUnit XML, which Jenkins' "junit" step publishes.
"""

import time
import unittest
from xml.etree import ElementTree as ET


def _describe(test):
    """(classname, name) for a test, a subtest or an error placeholder."""
    if isinstance(test, unittest.case._SubTest):
        test_case = test.test_case
        return f"{type(test_case).__module__}.{type(test_case).__qualname__}", f"{test_case._testMethodName} {test._subDescription()}"
    method = getattr(test, "_testMethodName", None)
    if method:
        return f"{type(test).__module__}.{type(test).__qualname__}", method
    # Errors in setUpClass/setUpModule arrive as a placeholder "test".
    return "setup", str(test)


class JUnitTextTestResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.records = []
        self._started = {}

    def startTest(self, test):
        self._started[test.id()] = time.perf_counter()
        super().startTest(test)

    def _record(self, test, outcome, detail=""):
        started = self._started.get(getattr(test, "test_case", test).id())
        duration = time.perf_counter() - started if started else 0.0
        classname, name = _describe(test)
        self.records.append((classname, name, duration, outcome, detail))

    def addSuccess(self, test):
        super().addSuccess(test)
        self._record(test, "passed")

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._record(test, "failure", self._exc_info_to_string(err, test))

    def addError(self, test, err):
        super().addError(test, err)
        self._record(test, "error", self._exc_info_to_string(err, test))

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._record(test, "skipped", reason)

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self._record(test, "passed")

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self._record(test, "failure", "Unexpected success")

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:  # passing subtests are covered by their parent test
            failed = issubclass(err[0], test.failureException)
            self._record(subtest, "failure" if failed else "error", self._exc_info_to_string(err, test))


def write_junit_xml(records, path, suite_name="BluePortal"):
    """Write the recorded outcomes as one JUnit <testsuite>."""
    suite = ET.Element("testsuite", name=suite_name)
    counts = {"failure": 0, "error": 0, "skipped": 0}
    total = 0.0
    for classname, name, duration, outcome, detail in records:
        total += duration
        case = ET.SubElement(suite, "testcase", classname=classname, name=name, time=f"{duration:.3f}")
        if outcome in counts:
            counts[outcome] += 1
            message = detail.strip().splitlines()[-1] if detail.strip() else outcome
            element = ET.SubElement(case, outcome, message=message[:500])
            element.text = detail
    suite.set("tests", str(len(records)))
    suite.set("failures", str(counts["failure"]))
    suite.set("errors", str(counts["error"]))
    suite.set("skipped", str(counts["skipped"]))
    suite.set("time", f"{total:.3f}")
    ET.ElementTree(suite).write(path, encoding="utf-8", xml_declaration=True)
