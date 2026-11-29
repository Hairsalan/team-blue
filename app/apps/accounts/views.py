from urllib.parse import urlencode

from django.conf import settings
from django.contrib import auth, messages
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponseRedirect
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST
from mozilla_django_oidc.views import OIDCAuthenticationCallbackView, OIDCAuthenticationRequestView

from apps.audit.services import Category, Outcome, record

from .authorization import employee_number
from .middleware import SESSION_HINT_COOKIE

PROVIDER_ERRORS = {
    "login_required": "Your single sign-on session has ended. Please sign in again.",
    "access_denied": "Sign-in was cancelled.",
}


def _safe_next(request):
    candidate = request.GET.get("next") or ""
    if candidate and url_has_allowed_host_and_scheme(
        candidate, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return candidate
    return ""


@login_not_required
@never_cache
@require_GET
def login_page(request):
    """Landing page for signed-out visitors. Sign-in itself happens at Keycloak."""
    next_url = _safe_next(request)
    if request.user.is_authenticated:
        return redirect(next_url or settings.LOGIN_REDIRECT_URL)
    sign_in_url = reverse("oidc_authentication_init")
    if next_url:
        sign_in_url += "?" + urlencode({"next": next_url})
    # The browser had a session (marker cookie) but is now signed out and was
    # sent here from a protected page: the session expired or was ended.
    # Failed sign-ins arrive with ?failed=1 and show their own message.
    session_ended = (
        bool(next_url) and SESSION_HINT_COOKIE in request.COOKIES and not request.GET.get("failed")
    )
    response = render(request, "accounts/login.html", {"sign_in_url": sign_in_url, "session_ended": session_ended})
    response.delete_cookie(SESSION_HINT_COOKIE, samesite="Lax")
    return response


# mozilla-django-oidc's views, explicitly exempted from the global sign-in requirement.
oidc_authenticate = login_not_required(OIDCAuthenticationRequestView.as_view())


class BluePortalCallbackView(OIDCAuthenticationCallbackView):
    """Keycloak redirects here after sign-in (and after silent session refreshes).

    Difference from the library: ANY failure signs the user out. Otherwise a
    user whose roles were revoked in Keycloak could keep their old session
    after a failed silent refresh.
    """

    def login_failure(self):
        request = self.request
        error = request.GET.get("error")
        if error in PROVIDER_ERRORS:
            messages.warning(request, PROVIDER_ERRORS[error], extra_tags="auth")
        if request.user.is_authenticated:
            record(category=Category.AUTHENTICATION, action="session_ended", outcome=Outcome.SUCCESS,
                   request=request, detail={"reason": error or "refresh_rejected"})
            auth.logout(request)
        return HttpResponseRedirect(self.failure_url)


oidc_callback = login_not_required(BluePortalCallbackView.as_view())


@require_POST
def logout_view(request):
    """Sign out of BluePortal AND end the Keycloak single sign-on session.

    POST only (CSRF-protected), so another site cannot sign users out.
    """
    id_token = request.session.get("oidc_id_token")
    record(category=Category.AUTHENTICATION, action="logout", request=request)
    auth.logout(request)  # flushes the session server-side
    params = {
        "client_id": settings.OIDC_RP_CLIENT_ID,
        "post_logout_redirect_uri": request.build_absolute_uri(reverse("accounts:logged_out")),
    }
    if id_token:
        params["id_token_hint"] = id_token
    response = HttpResponseRedirect(f"{settings.OIDC_OP_LOGOUT_ENDPOINT}?{urlencode(params)}")
    response.delete_cookie(SESSION_HINT_COOKIE, samesite="Lax")  # a deliberate sign-out is not "expired"
    return response


@login_not_required
@never_cache
@require_GET
def logged_out(request):
    if request.user.is_authenticated:
        return redirect(settings.LOGIN_REDIRECT_URL)
    return render(request, "accounts/logged_out.html")


@require_GET
def my_profile(request):
    """Shortcut to the signed-in user's own employee profile."""
    emp_no = employee_number(request.user)
    if emp_no is None:
        messages.info(request, "Your account is not linked to an employee record.")
        return redirect("directory:list")
    return redirect("directory:detail", emp_no=emp_no)
