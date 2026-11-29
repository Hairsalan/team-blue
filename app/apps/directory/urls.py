from django.urls import path

from . import views

app_name = "directory"

urlpatterns = [
    path("", views.employee_list, name="list"),
    path("<int:emp_no>/", views.employee_detail, name="detail"),
    # Salary history has deliberately NO route until RBAC exists (Phase 3).
]
