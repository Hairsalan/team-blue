from django.urls import path

from . import views

app_name = "tickets"

urlpatterns = [
    path("", views.my_tickets, name="my_list"),
    path("new/", views.new_ticket, name="new"),
    path("manage/", views.manage_tickets, name="manage"),
    path("<int:pk>/", views.ticket_detail, name="detail"),
    path("<int:pk>/comment/", views.add_comment, name="comment"),
    path("<int:pk>/update/", views.update_ticket, name="update"),
]
