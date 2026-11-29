"""
Inspect, clear or refresh BluePortal's cache (Phase 8).

    docker compose exec app python manage.py cache            # status (default)
    docker compose exec app python manage.py cache --check    # exit 1 if Redis is unreachable
    docker compose exec app python manage.py cache --clear    # remove all BluePortal entries (both tiers)
    docker compose exec app python manage.py cache --refresh  # clear, then pre-compute the HR statistics again

Prints counts and server facts only, never cached keys or values.
"""

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from apps.core import caching


class Command(BaseCommand):
    help = "Show, check, clear or refresh the BluePortal cache (Redis + MySQL fallback)."

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group()
        group.add_argument("--check", action="store_true", help="Fail (exit 1) if Redis is not reachable.")
        group.add_argument("--clear", action="store_true", help="Remove every BluePortal cache entry.")
        group.add_argument("--refresh", action="store_true", help="Clear, then pre-compute the HR statistics.")

    def handle(self, *args, check, clear, refresh, **options):
        caching.circuit.reset()  # a fresh, honest answer for this command
        if clear or refresh:
            removed, redis_ok = caching.clear_all()
            where = f"{removed} Redis keys" if redis_ok else "Redis NOT reachable"
            self.stdout.write(f"Cleared: {where}; MySQL cache table emptied.")
            if refresh:
                call_command("warm_hr_cache", stdout=self.stdout)
            return

        if not caching.redis_configured():
            message = "Redis is not configured (REDIS_HOST empty): MySQL cache only."
            if check:
                raise CommandError(message)
            self.stdout.write(message)
            return
        info = caching.redis_info()
        if info is caching.MISSING:
            message = (f"Redis at {settings.REDIS_HOST} is NOT reachable: BluePortal is using the MySQL "
                       "cache fallback (all features keep working).")
            if check:
                raise CommandError(message)
            self.stdout.write(self.style.WARNING(message))
            return
        lookups = (info["hits"] or 0) + (info["misses"] or 0)
        ratio = f"{100 * (info['hits'] or 0) / lookups:.1f}%" if lookups else "n/a"
        self.stdout.write(self.style.SUCCESS(f"Redis {info['version']} at {settings.REDIS_HOST}: reachable"))
        self.stdout.write(f"  BluePortal keys     {info['keys']}")
        self.stdout.write(f"  memory              {info['used_memory']} of {info['maxmemory']} (policy {info['policy']})")
        self.stdout.write(f"  hits / misses       {info['hits']} / {info['misses']}  (hit ratio {ratio}, since Redis started)")
        self.stdout.write(f"  evicted keys        {info['evicted']}")
        self.stdout.write(f"  TTL                 statistics {settings.HR_STATS_CACHE_SECONDS}s, "
                          f"ticket counts {settings.TICKET_COUNTS_CACHE_SECONDS}s")
