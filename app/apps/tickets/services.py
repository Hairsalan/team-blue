"""
The only way tickets are read or changed. Every function checks permissions
on the server, writes the ticket history and the audit log, and never trusts
anything the browser says about who may do what.

    Employee (tickets.submit_ticket)   submit, read and comment on OWN tickets
    HR       (tickets.manage_tickets)  read every ticket, assign, change status
                                       and priority, respond, add internal notes
    Administrator                      nothing, unless Keycloak also grants HR
"""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.utils import timezone

from apps.accounts.authorization import employee_number
from apps.audit.services import Category, Outcome, record
from apps.core import caching

from .models import Ticket, TicketComment, TicketEvent

SUBMIT = "tickets.submit_ticket"
MANAGE = "tickets.manage_tickets"


def can_manage(user):
    return user.has_perm(MANAGE)


def can_submit(user):
    return user.has_perm(SUBMIT)


def _display_name(user):
    if user is None:
        return ""
    return (user.get_full_name() or user.get_username())[:150]


def _audit(request, action, ticket, outcome=Outcome.SUCCESS, **detail):
    record(category=Category.TICKETS, action=action, outcome=outcome, request=request,
           target=ticket.reference, target_emp_no=ticket.requester_emp_no, detail={"ticket_id": ticket.pk, **detail})


def _event(ticket, kind, actor, from_value="", to_value=""):
    TicketEvent.objects.create(ticket=ticket, kind=kind, actor=actor, actor_name=_display_name(actor),
                               from_value=str(from_value)[:150], to_value=str(to_value)[:150])


# ---------------------------------------------------------------- reading
def visible_tickets(user):
    """Tickets this user may see (never another employee's for non-HR users)."""
    if can_manage(user):
        return Ticket.objects.all()
    if can_submit(user):
        return Ticket.objects.filter(requester=user)
    return Ticket.objects.none()


def get_ticket_for(request, pk):
    """Fetch a ticket the user may see. Anything else is a 404 (existence is not
    revealed) and, if the ticket exists, an audited denial."""
    user = request.user
    if not (can_manage(user) or can_submit(user)):
        raise PermissionDenied
    ticket = Ticket.objects.select_related("requester", "assignee").filter(pk=pk).first()
    if ticket is None:
        raise Http404("No such request")
    if not (can_manage(user) or ticket.requester_id == user.pk):
        _audit(request, "ticket.view", ticket, outcome=Outcome.DENIED)
        raise Http404("No such request")
    return ticket


def conversation(ticket, user):
    comments = ticket.comments.select_related("author")
    if not can_manage(user):
        comments = comments.filter(is_internal=False)
    return list(comments)


def history(ticket, user):
    events = ticket.events.all()
    if not can_manage(user):
        events = events.filter(kind__in=TicketEvent.PUBLIC_KINDS)
    return list(events)


def hr_staff():
    """Active users who may be assigned tickets (they hold the HR permission)."""
    User = get_user_model()
    return (User.objects.filter(is_active=True)
            .filter(Q(groups__permissions__codename="manage_tickets",
                      groups__permissions__content_type__app_label="tickets"))
            .distinct().order_by("first_name", "last_name", "username"))


#: Cache key of the HR overview counts (numbers only, never ticket contents).
STATUS_COUNTS_KEY = "bp:tickets:v1:status-counts"


def status_counts():
    """Number of requests per status, plus active unassigned ones (HR overview).

    Cached briefly (Redis, then MySQL cache) and invalidated whenever a request
    is created or its status or assignee changes. Callers check the HR
    permission first; the counts are the same for every HR user.
    """
    def compute():
        counts = dict(Ticket.objects.values_list("status").annotate(n=Count("id")).order_by())
        unassigned = Ticket.objects.filter(status__in=Ticket.ACTIVE_STATUSES, assignee__isnull=True).count()
        return {**{status: counts.get(status, 0) for status in Ticket.Status.values}, "unassigned": unassigned}

    return caching.get_or_compute(STATUS_COUNTS_KEY, compute, settings.TICKET_COUNTS_CACHE_SECONDS)


def _invalidate_counts():
    # After the transaction commits, so no reader caches the pre-change counts.
    transaction.on_commit(lambda: caching.invalidate(STATUS_COUNTS_KEY))


# --------------------------------------------------------------- changing
def _clean_text(value, field, limit=5000):
    value = (value or "").strip()
    if not value:
        raise ValidationError({field: "This field is required."})
    if len(value) > limit:
        raise ValidationError({field: f"Use at most {limit} characters."})
    return value


@transaction.atomic
def create_ticket(request, *, category, subject, description):
    user = request.user
    if not can_submit(user):
        raise PermissionDenied
    if category not in Ticket.Category.values:
        raise ValidationError({"category": "Choose a valid category."})
    ticket = Ticket.objects.create(
        requester=user,
        requester_emp_no=employee_number(user),
        category=category,
        subject=_clean_text(subject, "subject", 150),
        description=_clean_text(description, "description"),
    )
    _event(ticket, TicketEvent.Kind.CREATED, user, to_value=ticket.get_status_display())
    _audit(request, "ticket.create", ticket, category=category)
    _invalidate_counts()
    return ticket


@transaction.atomic
def add_comment(request, ticket, body, *, internal=False):
    user = request.user
    manager = can_manage(user)
    if internal and not manager:
        raise PermissionDenied("Only HR can add internal notes.")
    if not manager:
        if ticket.requester_id != user.pk or not can_submit(user):
            raise PermissionDenied
        if ticket.status == Ticket.Status.RESOLVED:
            raise ValidationError({"body": "This request is resolved. Please submit a new request."})
    comment = TicketComment.objects.create(ticket=ticket, author=user, body=_clean_text(body, "body"),
                                           is_internal=internal)
    if internal:
        kind, action = TicketEvent.Kind.INTERNAL_NOTE, "ticket.internal_note"
    elif manager and ticket.requester_id != user.pk:
        kind, action = TicketEvent.Kind.HR_RESPONSE, "ticket.hr_response"
    else:
        kind, action = TicketEvent.Kind.EMPLOYEE_COMMENT, "ticket.employee_comment"
    _event(ticket, kind, user)
    ticket.save(update_fields=["updated_at"])
    # The text itself is never written to the audit log.
    _audit(request, action, ticket, comment_id=comment.pk, length=len(comment.body))
    return comment


@transaction.atomic
def update_ticket(request, ticket, *, status=None, priority=None, assignee=None, change_assignee=False):
    """HR-only changes. Returns the list of changed fields."""
    user = request.user
    if not can_manage(user):
        raise PermissionDenied("Only HR can change status, priority or assignment.")
    changed = []
    if status is not None and status != ticket.status:
        if status not in Ticket.Status.values:
            raise ValidationError({"status": "Choose a valid status."})
        old = ticket.get_status_display()
        ticket.status = status
        ticket.resolved_at = timezone.now() if status == Ticket.Status.RESOLVED else None
        _event(ticket, TicketEvent.Kind.STATUS, user, old, ticket.get_status_display())
        _audit(request, "ticket.status_change", ticket, **{"from": old, "to": ticket.get_status_display()})
        changed.append("status")
    if priority is not None and priority != ticket.priority:
        if priority not in Ticket.Priority.values:
            raise ValidationError({"priority": "Choose a valid priority."})
        old = ticket.get_priority_display()
        ticket.priority = priority
        _event(ticket, TicketEvent.Kind.PRIORITY, user, old, ticket.get_priority_display())
        _audit(request, "ticket.priority_change", ticket, **{"from": old, "to": ticket.get_priority_display()})
        changed.append("priority")
    if change_assignee and (assignee.pk if assignee else None) != ticket.assignee_id:
        if assignee is not None and not (assignee.is_active and assignee.has_perm(MANAGE)):
            raise ValidationError({"assignee": "Tickets can only be assigned to active HR staff."})
        old = _display_name(ticket.assignee) or "Unassigned"
        ticket.assignee = assignee
        new = _display_name(assignee) or "Unassigned"
        _event(ticket, TicketEvent.Kind.ASSIGNED, user, old, new)
        _audit(request, "ticket.assign", ticket, **{"from": old, "to": new})
        changed.append("assignee")
    if changed:
        ticket.save()
        if {"status", "assignee"} & set(changed):
            _invalidate_counts()
    return changed
