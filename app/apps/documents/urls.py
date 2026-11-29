from django.urls import path

from . import views

app_name = "documents"

urlpatterns = [
    path("", views.repository, name="repository"),
    path("<int:pk>/", views.document_detail, name="detail"),
    path("<int:pk>/download/", views.download, name="download"),
    path("manage/", views.manage, name="manage"),
    path("manage/upload/", views.upload, name="upload"),
    path("manage/<int:pk>/edit/", views.edit, name="edit"),
    path("manage/<int:pk>/remove/", views.remove, name="remove"),
    path("manage/<int:pk>/restore/", views.restore, name="restore"),
]
