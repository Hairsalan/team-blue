from django.apps import AppConfig


class TicketsConfig(AppConfig):
    """HR support requests: submission, assignment, status workflow, conversation, history."""

    name = "apps.tickets"
    label = "tickets"
    verbose_name = "HR requests"
