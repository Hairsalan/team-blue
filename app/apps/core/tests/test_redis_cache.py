"""
Phase 8: Redis cache with MySQL-cache fallback (apps.core.caching).

These tests talk to the real Redis service as the restricted ACL user
"blueportal_test" (keys "blueportal-test:*" only, database 1): they can never
read or delete the application's cache. Skipped when REDIS_HOST is not set.
"""

import pickle
import time
import unittest
from io import StringIO

from django.conf import settings
from django.core.cache import caches
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connections
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.test.utils import CaptureQueriesContext

from apps.accounts.roles import Role
from apps.accounts.services import create_portal_user
from apps.core import caching
from apps.core.testing import SecureClient
from apps.hr.models import Employee
from apps.hr.tests.base import SECRET_SALARIES, HRTestCase, sign_in
from apps.tickets import services as ticket_services

TEST_REDIS = getattr(settings, "REDIS_TEST_CACHE", None)
LOCMEM = {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "redis-tests-fallback"}
REDIS_CACHES = {"default": TEST_REDIS, "fallback": LOCMEM}
UNREACHABLE = dict(TEST_REDIS or {}, LOCATION="redis://blueportal_test:wrong@redis:1/1")


def redis_client():
    return caches["default"]._cache.get_client(write=True)


def test_keys():
    return list(redis_client().scan_iter(match="blueportal-test:*", count=500))


def flush_test_namespace():
    client = redis_client()
    keys = test_keys()
    if keys:
        client.delete(*keys)
    caches["fallback"].clear()
    caching.circuit.reset()
    for name in caching.stats:
        caching.stats[name] = 0


@unittest.skipUnless(TEST_REDIS, "REDIS_HOST is not configured")
@override_settings(CACHES=REDIS_CACHES)
class RedisCacheTests(SimpleTestCase):
    def setUp(self):
        flush_test_namespace()

    def test_redis_is_reachable_as_the_restricted_test_user(self):
        info = caching.redis_info()
        self.assertIsNot(info, caching.MISSING)
        self.assertTrue(info["version"].startswith("8."))
        self.assertEqual(info["policy"], "allkeys-lru")
        # The test user cannot touch the application's keys (Redis ACL).
        import redis

        with self.assertRaises(redis.exceptions.NoPermissionError):
            redis_client().get("blueportal:1:bp:hr:v1:totals")

    def test_miss_then_hit_with_ttl(self):
        calls = []
        compute = lambda: calls.append(1) or {"answer": 42}  # noqa: E731
        self.assertEqual(caching.get_or_compute("bp:test:v1:answer", compute, 300), {"answer": 42})
        self.assertEqual(caching.get_or_compute("bp:test:v1:answer", compute, 300), {"answer": 42})
        self.assertEqual(len(calls), 1)                       # computed once
        self.assertEqual((caching.stats["computed"], caching.stats["l1_hits"]), (1, 1))
        ttl = redis_client().ttl(caches["default"].make_key("bp:test:v1:answer"))
        self.assertTrue(0 < ttl <= 300, ttl)

    def test_none_is_cached_too(self):
        calls = []
        for _ in range(2):
            self.assertIsNone(caching.get_or_compute("bp:test:v1:none", lambda: calls.append(1), 60))
        self.assertEqual(len(calls), 1)

    def test_ttl_expiry_recomputes(self):
        calls = []
        compute = lambda: calls.append(1) or len(calls)  # noqa: E731
        self.assertEqual(caching.get_or_compute("bp:test:v1:short", compute, 1), 1)
        time.sleep(1.3)
        self.assertEqual(caching.get_or_compute("bp:test:v1:short", compute, 1), 2)

    def test_mysql_tier_refills_redis_after_redis_lost_the_data(self):
        calls = []
        caching.get_or_compute("bp:test:v1:x", lambda: calls.append(1) or "value", 300)
        redis_client().delete(caches["default"].make_key("bp:test:v1:x"))   # e.g. Redis restarted
        self.assertEqual(caching.get_or_compute("bp:test:v1:x", lambda: calls.append(1) or "other", 300), "value")
        self.assertEqual(len(calls), 1)
        self.assertEqual(caching.stats["l2_hits"], 1)
        self.assertEqual(caches["default"].get("bp:test:v1:x"), "value")      # refilled

    def test_invalidate_removes_both_tiers(self):
        caching.get_or_compute("bp:test:v1:y", lambda: "old", 300)
        caching.invalidate("bp:test:v1:y")
        self.assertIsNone(caches["default"].get("bp:test:v1:y"))
        self.assertIsNone(caches["fallback"].get("bp:test:v1:y"))
        self.assertEqual(caching.get_or_compute("bp:test:v1:y", lambda: "new", 300), "new")

    def test_clear_all_removes_only_the_namespace(self):
        caching.get_or_compute("bp:test:v1:a", lambda: 1, 300)
        caching.get_or_compute("bp:test:v1:b", lambda: 2, 300)
        removed, ok = caching.clear_all()
        self.assertTrue(ok)
        self.assertEqual(removed, 2)
        self.assertEqual(test_keys(), [])

    def test_management_command(self):
        caching.get_or_compute("bp:test:v1:c", lambda: 1, 300)
        out = StringIO()
        call_command("cache", stdout=out)
        self.assertIn("reachable", out.getvalue())
        self.assertIn("BluePortal keys     1", out.getvalue())
        call_command("cache", "--check", stdout=StringIO())
        out = StringIO()
        call_command("cache", "--clear", stdout=out)
        self.assertIn("Cleared: 1 Redis keys", out.getvalue())


@unittest.skipUnless(TEST_REDIS, "REDIS_HOST is not configured")
@override_settings(CACHES={"default": UNREACHABLE, "fallback": LOCMEM})
class RedisOutageTests(HRTestCase):
    """Redis down: every page keeps working on the MySQL cache / database."""

    def setUp(self):
        super().setUp()
        caches["fallback"].clear()
        caching.circuit.reset()
        for name in caching.stats:
            caching.stats[name] = 0

    def tearDown(self):
        caching.circuit.reset()
        super().tearDown()

    def test_pages_keep_working_and_use_the_fallback(self):
        with self.assertLogs("blueportal.cache", "WARNING") as logs:
            for path in ("/", "/employees/", "/departments/", "/departments/d005/", "/employees/10001/"):
                self.assertEqual(self.client.get(path).status_code, 200, path)
        self.assertEqual(len([m for m in logs.output if "Redis unavailable" in m]), 1)   # logged once
        self.assertEqual(caching.stats["l1_errors"], 1)    # circuit open: no further connection attempts
        self.assertGreater(caching.stats["computed"], 0)
        # A second dashboard view is served from the MySQL cache tier without HR queries.
        with CaptureQueriesContext(connections["employees"]) as queries:
            self.assertContains(self.client.get("/"), "Current workforce")
        self.assertEqual(len(queries), 0)

    def test_check_command_reports_the_outage(self):
        with self.assertRaises(CommandError):
            call_command("cache", "--check", stdout=StringIO())
        out = StringIO()
        call_command("cache", stdout=out)
        self.assertIn("NOT reachable", out.getvalue())

    def test_circuit_closes_again_after_the_retry_period(self):
        with self.assertLogs("blueportal.cache", "WARNING"):
            caching.get_or_compute("bp:test:v1:z", lambda: 1, 60)
        self.assertFalse(caching.circuit.allow())
        caching.circuit.open_until = 0          # retry period over
        self.assertTrue(caching.circuit.allow())

    @override_settings(REDIS_RETRY_SECONDS=30, REDIS_MAX_RETRY_SECONDS=300)
    def test_retry_pause_doubles_during_a_long_outage(self):
        pauses = []
        with self.assertLogs("blueportal.cache", "WARNING"):
            for _ in range(6):
                caching.circuit.open_until = 0                     # pretend the pause is over
                caching.get_or_compute("bp:test:v1:w", lambda: 1, 60)
                pauses.append(caching.circuit.pause())
        self.assertEqual(pauses, [30, 60, 120, 240, 300, 300])
        caching.circuit.succeeded()
        self.assertEqual(caching.circuit.pause(), 30)               # reset after success


@unittest.skipUnless(TEST_REDIS, "REDIS_HOST is not configured")
@override_settings(CACHES=REDIS_CACHES)
class CachedFeatureTests(HRTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.employee = create_portal_user("emp.cache", [Role.EMPLOYEE], emp_no=10001, first_name="Georgi", last_name="Facello")
        cls.hr = create_portal_user("hr.cache", [Role.EMPLOYEE, Role.HR], emp_no=10009, first_name="Sumant", last_name="Peac")

    def setUp(self):
        super().setUp()
        flush_test_namespace()

    def client_for(self, user):
        client = SecureClient()
        sign_in(client, user)
        return client

    def test_dashboard_statistics_come_from_redis_on_repeat_visits(self):
        with CaptureQueriesContext(connections["employees"]) as first:
            self.assertContains(self.client.get("/"), "Current workforce")
        with CaptureQueriesContext(connections["employees"]) as second:
            self.assertContains(self.client.get("/"), "Current workforce")
        self.assertGreater(len(first), 5)
        self.assertEqual(len(second), 0)                    # every statistic was a Redis hit
        self.assertGreater(caching.stats["l1_hits"], 5)
        names = {k.decode().split(":", 2)[2] for k in test_keys()}
        for expected in ("bp:hr:v1:totals", "bp:hr:v1:dept-overview", "bp:hr:v1:gender-split"):
            self.assertIn(expected, names)

    def test_directory_counts_are_keyed_by_every_filter(self):
        hr = self.client_for(self.hr)

        def count_keys():
            return {k for k in test_keys() if b":bp:count:" in k}

        hr.get("/employees/?department=d005")
        after_d005 = count_keys()
        self.assertTrue(after_d005)
        hr.get("/employees/?department=d005&page=2&sort=name")  # same filter: same entry
        self.assertEqual(count_keys(), after_d005)
        hr.get("/employees/?department=d004")                   # other filter: its own entry
        self.assertGreater(len(count_keys()), len(after_d005))
        self.assertIn(b":bp:hr:v1:departments", b" ".join(test_keys()))  # filter reference data

    def test_ticket_counts_are_invalidated_when_a_ticket_changes(self):
        hr = self.client_for(self.hr)
        self.assertEqual(ticket_services.status_counts()["open"], 0)
        request = RequestFactory().post("/")
        request.user = self.employee
        with self.captureOnCommitCallbacks(execute=True):
            ticket = ticket_services.create_ticket(request, category="leave", subject="Cache test",
                                                   description="Does the counter update?")
        self.assertEqual(ticket_services.status_counts()["open"], 1)             # invalidated on create
        request.user = self.hr
        with self.captureOnCommitCallbacks(execute=True):
            ticket_services.update_ticket(request, ticket, status="resolved")
        counts = ticket_services.status_counts()
        self.assertEqual((counts["open"], counts["resolved"]), (0, 1))         # invalidated on change
        self.assertEqual(hr.get("/requests/manage/").status_code, 200)

    def test_cache_never_bypasses_permissions(self):
        self.client.get("/")                                  # warm the dashboard statistics
        self.client_for(self.hr).get("/requests/manage/")     # warm the ticket counts
        employee = self.client_for(self.employee)
        self.assertEqual(employee.get("/requests/manage/").status_code, 403)
        self.assertNotContains(employee.get("/", follow=True), "Current workforce")

    def test_no_sensitive_or_user_specific_data_is_cached(self):
        hr = self.client_for(self.hr)
        for path in ("/", "/employees/", "/employees/10001/", "/departments/", "/departments/d005/",
                     "/requests/", "/requests/manage/", "/documents/"):
            hr.get(path)
        request = RequestFactory().post("/")
        request.user = self.employee
        ticket_services.create_ticket(request, category="payroll", subject="SECRET-SUBJECT-123",
                                      description="SECRET-BODY-456")
        hr.get("/requests/manage/")
        self.client_for(self.employee).get("/employees/10001/")

        client = redis_client()
        dump = []
        for key in test_keys():
            raw = client.get(key)
            try:
                value = int(raw)
            except ValueError:
                value = pickle.loads(raw)
            dump.append(key.decode() + " " + _deep_repr(value))
        text = "\n".join(dump)
        self.assertTrue(dump)
        for amount in SECRET_SALARIES:
            self.assertNotIn(str(amount), text)
        for birth in Employee.objects.values_list("birth_date", flat=True):
            self.assertNotIn(repr(birth), text)
        for secret in ("SECRET-SUBJECT-123", "SECRET-BODY-456", "hr.cache", "emp.cache", "sessionid", "token"):
            self.assertNotIn(secret, text)
        # Every key is in a BluePortal namespace and none depends on the user.
        for key in test_keys():
            name = key.decode().split(":", 2)[2]
            self.assertTrue(name.startswith(("bp:hr:", "bp:count:", "bp:tickets:")), name)


def _deep_repr(value):
    """repr() that also shows the fields of model instances and dataclasses."""
    if isinstance(value, (list, tuple, set)):
        return "[" + ", ".join(_deep_repr(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k!r}: {_deep_repr(v)}" for k, v in value.items()) + "}"
    if hasattr(value, "__dict__"):
        return f"{type(value).__name__}({_deep_repr({k: v for k, v in vars(value).items() if k != '_state'})})"
    return repr(value)
