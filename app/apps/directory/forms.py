from dataclasses import dataclass

from django import forms
from django.conf import settings

from apps.hr.selectors import DEFAULT_SORT, SORT_OPTIONS, Status


@dataclass
class DirectoryFilters:
    q: str = ""
    department: str = ""
    title: str = ""
    status: str = Status.CURRENT
    sort: str = DEFAULT_SORT
    per_page: int = 25

    @property
    def is_filtered(self):
        return bool(self.q or self.department or self.title or self.status != Status.CURRENT)


class DirectoryFilterForm(forms.Form):
    """Validates directory query parameters. Invalid values fall back to defaults."""

    q = forms.CharField(required=False, max_length=60, strip=True, label="Search")
    department = forms.ChoiceField(required=False, label="Department")
    title = forms.ChoiceField(required=False, label="Job title")
    status = forms.ChoiceField(required=False, choices=Status.CHOICES, label="Status")
    sort = forms.ChoiceField(
        required=False, choices=[(key, label) for key, (label, _) in SORT_OPTIONS.items()], label="Sort by"
    )
    per_page = forms.TypedChoiceField(required=False, coerce=int, empty_value=None, label="Rows")

    def __init__(self, data=None, *, departments, titles):
        super().__init__(data)
        self.fields["department"].choices = [("", "All departments")] + [(d.dept_no, d.dept_name) for d in departments]
        self.fields["title"].choices = [("", "All job titles")] + [(t, t) for t in titles]
        self.fields["per_page"].choices = [(n, f"{n} per page") for n in settings.DIRECTORY_PAGE_SIZES]
        self.department_names = {d.dept_no: d.dept_name for d in departments}

    def filters(self) -> DirectoryFilters:
        defaults = DirectoryFilters(per_page=settings.DIRECTORY_PAGE_SIZES[0])
        if not self.is_bound:
            return defaults
        self.is_valid()  # cleaned_data keeps only the valid fields
        data = self.cleaned_data
        return DirectoryFilters(
            q=data.get("q") or "",
            department=data.get("department") or "",
            title=data.get("title") or "",
            status=data.get("status") or Status.CURRENT,
            sort=data.get("sort") or DEFAULT_SORT,
            per_page=data.get("per_page") or defaults.per_page,
        )
