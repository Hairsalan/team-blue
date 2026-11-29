from django.urls import include, path

urlpatterns = [
    path("", include("apps.dashboard.urls")),
    path("employees/", include("apps.directory.urls")),
    path("departments/", include("apps.departments.urls")),
    path("", include("apps.core.urls")),
]
