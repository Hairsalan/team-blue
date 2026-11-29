from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import services
from .forms import CommentForm, TicketFilterForm, TicketForm, TicketUpdateForm
from .models import Ticket


def _form_errors(form, error):
    for field, messages_ in error.message_dict.items():
        form.add_error(field if field in form.fields else None, messages_)


@require_GET
@permission_required(services.SUBMIT, raise_exception=True)
def my_tickets(request):
    tickets = (services.visible_tickets(request.user).filter(requester=request.user)
               .select_related("assignee").annotate(n_comments=Count("comments", filter=Q(comments__is_internal=False))))
    return render(request, "tickets/my_list.html", {"tickets": tickets, "nav_item": "my_tickets"})


@require_http_methods(["GET", "POST"])
@permission_required(services.SUBMIT, raise_exception=True)
def new_ticket(request):
    form = TicketForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            ticket = services.create_ticket(request, **form.cleaned_data)
        except ValidationError as error:
            _form_errors(form, error)
        else:
            messages.success(request, f"Your request {ticket.reference} was submitted. HR will respond here.")
            return redirect("tickets:detail", pk=ticket.pk)
    return render(request, "tickets/new.html", {"form": form, "nav_item": "my_tickets"})


@require_GET
def ticket_detail(request, pk):
    ticket = services.get_ticket_for(request, pk)
    manager = services.can_manage(request.user)
    context = {
        "ticket": ticket,
        "comments": services.conversation(ticket, request.user),
        "events": services.history(ticket, request.user),
        "comment_form": CommentForm(),
        "is_manager": manager,
        "is_requester": ticket.requester_id == request.user.pk,
        "nav_item": "manage_tickets" if manager and ticket.requester_id != request.user.pk else "my_tickets",
    }
    if manager:
        context["update_form"] = TicketUpdateForm(
            staff=services.hr_staff(),
            initial={"status": ticket.status, "priority": ticket.priority,
                     "assignee": str(ticket.assignee_id or "")},
        )
    return render(request, "tickets/detail.html", context)


@require_POST
def add_comment(request, pk):
    ticket = services.get_ticket_for(request, pk)
    form = CommentForm(request.POST)
    if form.is_valid():
        try:
            services.add_comment(request, ticket, form.cleaned_data["body"], internal=form.cleaned_data["internal"])
        except ValidationError as error:
            messages.error(request, " ".join(m for ms in error.message_dict.values() for m in ms))
        else:
            messages.success(request, "Internal note added." if form.cleaned_data["internal"] else "Message sent.")
    else:
        messages.error(request, "Please write a message (at most 5,000 characters).")
    return redirect("tickets:detail", pk=ticket.pk)


@require_POST
@permission_required(services.MANAGE, raise_exception=True)
def update_ticket(request, pk):
    ticket = services.get_ticket_for(request, pk)
    form = TicketUpdateForm(request.POST, staff=services.hr_staff())
    if form.is_valid():
        try:
            changed = services.update_ticket(
                request, ticket, status=form.cleaned_data["status"], priority=form.cleaned_data["priority"],
                assignee=form.cleaned_data["assignee"], change_assignee=True,
            )
        except ValidationError as error:
            messages.error(request, " ".join(m for ms in error.message_dict.values() for m in ms))
        else:
            messages.success(request, "Ticket updated." if changed else "No changes.")
    else:
        messages.error(request, "Invalid update: " + "; ".join(f"{k}: {v[0]}" for k, v in form.errors.items()))
    return redirect("tickets:detail", pk=ticket.pk)


@require_GET
@permission_required(services.MANAGE, raise_exception=True)
def manage_tickets(request):
    staff = list(services.hr_staff())
    params = request.GET.copy()
    params.setdefault("status", TicketFilterForm.ACTIVE)
    form = TicketFilterForm(params, staff=staff)
    form.is_valid()
    data = form.cleaned_data
    tickets = Ticket.objects.select_related("requester", "assignee")

    status = data.get("status", TicketFilterForm.ACTIVE)
    if status == TicketFilterForm.ACTIVE:
        tickets = tickets.filter(status__in=Ticket.ACTIVE_STATUSES)
    elif status:
        tickets = tickets.filter(status=status)
    if data.get("priority"):
        tickets = tickets.filter(priority=data["priority"])
    if data.get("category"):
        tickets = tickets.filter(category=data["category"])
    assignee = data.get("assignee")
    if assignee == "me":
        tickets = tickets.filter(assignee=request.user)
    elif assignee == "none":
        tickets = tickets.filter(assignee__isnull=True)
    elif assignee:
        tickets = tickets.filter(assignee_id=assignee)
    q = data.get("q", "")
    if q:
        ref = q.upper().removeprefix("HR-").lstrip("0")
        match = (Q(subject__icontains=q) | Q(description__icontains=q) | Q(requester__username__icontains=q)
                 | Q(requester__first_name__icontains=q) | Q(requester__last_name__icontains=q))
        if ref.isdigit():
            match |= Q(pk=int(ref)) | Q(requester_emp_no=int(ref))
        tickets = tickets.filter(match)

    paginator = Paginator(tickets, 25)
    page = paginator.get_page(request.GET.get("page"))
    return render(request, "tickets/manage_list.html", {
        "form": form, "filters": data, "page_obj": page, "tickets": page.object_list,
        "page_range": paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1),
        "counts": services.status_counts(), "nav_item": "manage_tickets",
    })
