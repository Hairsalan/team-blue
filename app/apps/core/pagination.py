import hashlib

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import EmptyResultSet
from django.core.paginator import Paginator
from django.utils.functional import cached_property


class CachedCountPaginator(Paginator):
    """Paginator that caches COUNT(*) per distinct query.

    Counting 240,000+ filtered rows takes a few hundred milliseconds. The
    employees data is read-only, so a cached count is always accurate and
    turning pages stays fast.
    """

    @cached_property
    def count(self):
        queryset = self.object_list
        try:
            # Ordering never changes a count, so every sort order shares one entry.
            sql, params = queryset.order_by().query.sql_with_params()
        except EmptyResultSet:
            return 0
        digest = hashlib.sha256(f"{queryset.db}|{sql}|{params!r}".encode()).hexdigest()
        key = f"bp:count:{digest}"
        value = cache.get(key)
        if value is None:
            value = queryset.count()
            cache.set(key, value, settings.HR_STATS_CACHE_SECONDS)
        return value
