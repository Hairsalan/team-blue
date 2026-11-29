from django.contrib.auth.decorators import login_not_required
from django.db import connections
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET


@login_not_required  # used by Docker/Caddy/Jenkins; reveals no data
@require_GET
@never_cache
def healthz(request):
    """Liveness/readiness check for Docker, Caddy and Jenkins.

    Reports only "ok"/"unavailable" per database; never error details.
    """
    checks, healthy = {}, True
    for alias in ("default", "employees"):
        try:
            with connections[alias].cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
            checks[alias] = "ok"
        except Exception:  # noqa: BLE001 - any failure means "unavailable"
            checks[alias] = "unavailable"
            healthy = False
    return JsonResponse(
        {"status": "ok" if healthy else "degraded", "databases": checks},
        status=200 if healthy else 503,
    )
