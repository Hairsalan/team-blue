from django.conf import settings

#: Marker cookie (contains no data): "this browser had a BluePortal session".
#: Lets the login page say "your session has ended" instead of a bare prompt.
SESSION_HINT_COOKIE = "bp_auth_hint"


class SessionHintMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and SESSION_HINT_COOKIE not in request.COOKIES:
            response.set_cookie(
                SESSION_HINT_COOKIE, "1", httponly=True, samesite="Lax", secure=settings.SESSION_COOKIE_SECURE
            )  # browser-session cookie: no max_age
        return response
