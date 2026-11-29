from django.conf import settings


def portal(request):
    """Values every page needs: which sidebar entry is active, build info."""
    match = getattr(request, "resolver_match", None)
    return {
        "nav": match.namespace if match else "",
        "APP_NAME": "BluePortal",
        "APP_PHASE": "Phase 2",
        "APP_BUILD": settings.BLUEPORTAL_BUILD,
    }
