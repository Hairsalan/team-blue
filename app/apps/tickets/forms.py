from django import forms

from .models import Ticket


class TicketForm(forms.Form):
    category = forms.ChoiceField(choices=[("", "Choose a category")] + list(Ticket.Category.choices))
    subject = forms.CharField(max_length=150, strip=True)
    description = forms.CharField(max_length=5000, strip=True, widget=forms.Textarea(attrs={"rows": 8}))


class CommentForm(forms.Form):
    body = forms.CharField(max_length=5000, strip=True, widget=forms.Textarea(attrs={"rows": 4}))
    internal = forms.BooleanField(required=False)


class TicketUpdateForm(forms.Form):
    """HR only: status, priority and assignee in one submission."""

    status = forms.ChoiceField(choices=Ticket.Status.choices)
    priority = forms.ChoiceField(choices=Ticket.Priority.choices)
    assignee = forms.ChoiceField(
        required=False,
        help_text="HR colleagues appear here after their first sign-in to BluePortal "
                  "(accounts are created at first sign-in from Keycloak).",
    )

    def __init__(self, *args, staff=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.staff = {str(user.pk): user for user in staff}
        self.fields["assignee"].choices = [("", "Unassigned")] + [
            (pk, user.get_full_name() or user.get_username()) for pk, user in self.staff.items()
        ]

    def clean_assignee(self):
        value = self.cleaned_data.get("assignee") or ""
        if value and value not in self.staff:
            raise forms.ValidationError("Choose an HR staff member.")
        return self.staff.get(value)


class TicketFilterForm(forms.Form):
    ACTIVE = "active"
    q = forms.CharField(required=False, max_length=100, strip=True)
    status = forms.ChoiceField(required=False, choices=[(ACTIVE, "Active (not resolved)"), ("", "All statuses")]
                               + list(Ticket.Status.choices))
    priority = forms.ChoiceField(required=False, choices=[("", "All priorities")] + list(Ticket.Priority.choices))
    category = forms.ChoiceField(required=False, choices=[("", "All categories")] + list(Ticket.Category.choices))
    assignee = forms.ChoiceField(required=False)

    def __init__(self, *args, staff=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assignee"].choices = [("", "Anyone"), ("me", "Assigned to me"), ("none", "Unassigned")] + [
            (str(u.pk), u.get_full_name() or u.get_username()) for u in staff
        ]
