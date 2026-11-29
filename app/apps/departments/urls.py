from django.urls import path, re_path

from . import views

app_name = "departments"

urlpatterns = [
    path("", views.department_list, name="list"),
    re_path(r"^(?P<dept_no>d\d{3})/$", views.department_detail, name="detail"),
]
