"""
HR support requests ("tickets"), stored in the blueportal database.

Every change goes through apps.tickets.services, which checks permissions and
writes a TicketEvent (history shown on the ticket) and an AuditEvent.
"""

from django.conf import settings
from django.db import models


class Ticket(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        IN_PROGRESS = "in_progress", "In progress"
        WAITING = "waiting", "Waiting for employee"
        RESOLVED = "resolved", "Resolved"

    ACTIVE_STATUSES = (Status.OPEN, Status.IN_PROGRESS, Status.WAITING)

    class Priority(models.TextChoices):
        LOW = "low", "Low"
        NORMAL = "normal", "Normal"
        HIGH = "high", "High"
        URGENT = "urgent", "Urgent"

    class Category(models.TextChoices):
        PAYROLL = "payroll", "Payroll and salary"
        BENEFITS = "benefits", "Benefits"
        LEAVE = "leave", "Leave and time off"
        PERSONAL_DATA = "personal_data", "Personal data change"
        POLICY = "policy", "Policies and procedures"
        WORKPLACE = "workplace", "Workplace concern"
        OTHER = "other", "Other"

    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="hr_tickets")
    # Employee number at submission time (employees DB, verified at sign-in).
    requester_emp_no = models.IntegerField(null=True, blank=True)
    category = models.CharField(max_length=32, choices=Category.choices)
    subject = models.CharField(max_length=150)
    description = models.TextField(max_length=5000)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPEN, db_index=True)
    priority = models.CharField(max_length=16, choices=Priority.choices, default=Priority.NORMAL, db_index=True)
    assignee = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="assigned_hr_tickets")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-updated_at", "-id"]
        default_permissions = ()
        permissions = [
            ("submit_ticket", "Can submit and follow own HR requests"),
            ("manage_tickets", "Can view and manage all HR requests"),
        ]
        indexes = [models.Index(fields=["requester", "-updated_at"])]

    def __str__(self):
        return f"{self.reference} {self.subject}"

    @property
    def reference(self):
        return f"HR-{self.pk:06d}" if self.pk else "HR-new"

    @property
    def is_active(self):
        return self.status in self.ACTIVE_STATUSES


class TicketComment(models.Model):
    """A message on a ticket. Internal notes are visible to HR only."""

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    body = models.TextField(max_length=5000)
    is_internal = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        default_permissions = ()


class TicketEvent(models.Model):
    """Ticket history (append-only)."""

    class Kind(models.TextChoices):
        CREATED = "created", "Request submitted"
        STATUS = "status", "Status changed"
        PRIORITY = "priority", "Priority changed"
        ASSIGNED = "assigned", "Assignment changed"
        EMPLOYEE_COMMENT = "employee_comment", "Employee replied"
        HR_RESPONSE = "hr_response", "HR responded"
        INTERNAL_NOTE = "internal_note", "Internal note added"

    #: Event kinds an employee may see in their own ticket's history. Priority
    #: (HR triage) and internal notes are HR-only.
    PUBLIC_KINDS = (Kind.CREATED, Kind.STATUS, Kind.ASSIGNED, Kind.EMPLOYEE_COMMENT, Kind.HR_RESPONSE)

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="events")
    kind = models.CharField(max_length=24, choices=Kind.choices)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    actor_name = models.CharField(max_length=150, blank=True)
    from_value = models.CharField(max_length=150, blank=True)
    to_value = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        default_permissions = ()

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise RuntimeError("Ticket history cannot be modified.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("Ticket history cannot be deleted.")
