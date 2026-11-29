from django.urls import path

from . import views

app_name = "administration"

urlpatterns = [
    path("", views.overview, name="overview"),
    path("users/", views.users, name="users"),
    path("users/<int:user_id>/access/", views.set_user_access, name="set_user_access"),
    path("audit/", views.audit_log, name="audit_log"),
]
