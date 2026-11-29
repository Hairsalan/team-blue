from django.urls import include, path

from apps.accounts import views as account_views

urlpatterns = [
    path("", include("apps.dashboard.urls")),
    path("employees/", include("apps.directory.urls")),
    path("departments/", include("apps.departments.urls")),
    path("accounts/", include("apps.accounts.urls")),
    path("requests/", include("apps.tickets.urls")),
    path("documents/", include("apps.documents.urls")),
    path("administration/", include("apps.administration.urls")),
    # OpenID Connect endpoints (names are required by mozilla-django-oidc).
    path("oidc/authenticate/", account_views.oidc_authenticate, name="oidc_authentication_init"),
    path("oidc/callback/", account_views.oidc_callback, name="oidc_authentication_callback"),
    # Same POST-only logout as accounts:logout, under the name the library's middleware expects.
    path("oidc/logout/", account_views.logout_view, name="oidc_logout"),
    path("", include("apps.core.urls")),
]
