"""
Two-tier, fail-safe cache for NON-SENSITIVE, role-independent data (Phase 8).

    L1  Redis ("default" cache)       fast, in memory, volatile (no persistence)
    L2  MySQL table bp_cache          ("fallback" cache, Django DatabaseCache)
    --  computed from MySQL           when neither tier has the value

Read path:  Redis -> (miss) MySQL cache -> (miss) compute; every computed value
is written to both tiers, and an L2 hit refills Redis. So a Redis restart or
eviction costs one fast MySQL lookup, not a 6-second recomputation.

If Redis is unreachable, every call falls through to L2 / the database: users
keep full functionality. After a Redis error the circuit "opens" for
REDIS_RETRY_SECONDS, so requests do not wait for connection timeouts again and
again; the outage and the recovery are each logged once.

Only values that are the same for every user may be cached here (aggregate
statistics, reference data, counts). Never salaries, personal data, ticket or
document contents, audit entries, sessions or tokens: callers check
permissions BEFORE calling get_or_compute, and the keys never depend on the user.
"""

import logging
import threading
import time

from django.conf import settings
from django.core.cache import caches
from django.core.signals import setting_changed
from django.dispatch import receiver

log = logging.getLogger("blueportal.cache")

L1, L2 = "default", "fallback"
_MISSING = object()


class _Circuit:
    """Process-wide Redis health state (one per gunicorn worker).

    After a failure Redis is skipped for REDIS_RETRY_SECONDS; every further
    consecutive failure doubles the pause (up to REDIS_MAX_RETRY_SECONDS). A
    stopped Redis container makes even the name lookup take seconds, so a long
    outage must not cost every worker a slow request every 30 seconds.
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.open_until = 0.0
        self.down = False
        self.failures = 0

    def allow(self):
        return time.monotonic() >= self.open_until

    def pause(self):
        return min(settings.REDIS_RETRY_SECONDS * 2 ** max(self.failures - 1, 0), settings.REDIS_MAX_RETRY_SECONDS)

    def failed(self, error):
        with self.lock:
            self.failures += 1
            self.open_until = time.monotonic() + self.pause()
            if not self.down:
                self.down = True
                log.warning("Redis unavailable (%s: %s); using the MySQL cache fallback, retrying in %ss.",
                            type(error).__name__, error, self.pause())

    def succeeded(self):
        if self.down or self.failures:
            with self.lock:
                if self.down:
                    log.warning("Redis available again; using it as the primary cache.")
                self.down, self.failures = False, 0

    def reset(self):
        with self.lock:
            self.open_until, self.down, self.failures = 0.0, False, 0


circuit = _Circuit()


@receiver(setting_changed)
def _reset_on_new_cache_settings(setting, **kwargs):
    # A different cache configuration (tests) starts with a fresh health state.
    if setting in ("CACHES", "REDIS_RETRY_SECONDS"):
        circuit.reset()

#: Per-process counters, shown by "manage.py cache --stats" and used by tests.
stats = {"l1_hits": 0, "l2_hits": 0, "computed": 0, "l1_errors": 0, "l2_errors": 0}


def _l1(operation):
    """Run a Redis operation; on any error open the circuit and return _MISSING."""
    if not circuit.allow():
        return _MISSING
    try:
        result = operation(caches[L1])
    except Exception as error:  # redis.exceptions.*, OSError, timeouts: never break the page
        stats["l1_errors"] += 1
        circuit.failed(error)
        return _MISSING
    circuit.succeeded()
    return result


def _l2(operation):
    try:
        return operation(caches[L2])
    except Exception as error:  # the database cache must never break the page either
        stats["l2_errors"] += 1
        log.warning("MySQL cache unavailable (%s); computing directly.", type(error).__name__)
        return _MISSING


def get_or_compute(key, compute, timeout):
    """Return the cached value for key (any value, also None), computing it when missing."""
    value = _l1(lambda c: c.get(key, _MISSING))
    if value is not _MISSING:
        stats["l1_hits"] += 1
        return value
    value = _l2(lambda c: c.get(key, _MISSING))
    if value is not _MISSING:
        stats["l2_hits"] += 1
    else:
        stats["computed"] += 1
        value = compute()
        _l2(lambda c: c.set(key, value, timeout))
    _l1(lambda c: c.set(key, value, timeout))
    return value


def invalidate(*keys):
    """Remove keys from both tiers (used when the underlying data changes)."""
    _l1(lambda c: c.delete_many(keys))
    _l2(lambda c: c.delete_many(keys))


def clear_all():
    """Remove every BluePortal cache entry from both tiers. Returns (redis_keys, ok)."""
    def scan_delete(cache):
        client = cache._cache.get_client(write=True)
        pattern = f"{settings.CACHES[L1].get('KEY_PREFIX', '')}:*"
        removed = 0
        for batch in _batched(client.scan_iter(match=pattern, count=500), 500):
            removed += client.delete(*batch)
        return removed

    removed = _l1(scan_delete) if redis_configured() else 0
    _l2(lambda c: c.clear())
    return (0 if removed is _MISSING else removed), removed is not _MISSING


def redis_configured():
    return settings.CACHES[L1]["BACKEND"].endswith("RedisCache")


def redis_info():
    """Server facts for the management command (no keys or values)."""
    def info(cache):
        client = cache._cache.get_client()
        server = client.info()
        pattern = f"{settings.CACHES[L1].get('KEY_PREFIX', '')}:*"
        return {
            "version": server.get("redis_version"),
            "used_memory": server.get("used_memory_human"),
            "maxmemory": server.get("maxmemory_human"),
            "policy": server.get("maxmemory_policy"),
            "hits": server.get("keyspace_hits"),
            "misses": server.get("keyspace_misses"),
            "evicted": server.get("evicted_keys"),
            "keys": sum(1 for _ in client.scan_iter(match=pattern, count=500)),
        }

    return _l1(info) if redis_configured() else _MISSING


def _batched(iterable, size):
    batch = []
    for item in iterable:
        batch.append(item)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch


MISSING = _MISSING
