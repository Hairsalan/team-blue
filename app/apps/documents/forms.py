from django import forms
from django.conf import settings

from .models import Document


class DocumentMetadataForm(forms.Form):
    title = forms.CharField(max_length=200, strip=True)
    description = forms.CharField(required=False, max_length=2000, strip=True,
                                  widget=forms.Textarea(attrs={"rows": 4}))
    category = forms.ChoiceField(choices=[("", "Choose a category")] + list(Document.Category.choices))
    visibility = forms.ChoiceField(choices=Document.Visibility.choices, initial=Document.Visibility.HR_ONLY,
                                   widget=forms.RadioSelect)


class DocumentUploadForm(DocumentMetadataForm):
    file = forms.FileField()

    @property
    def max_mb(self):
        return settings.DOCUMENT_MAX_UPLOAD_BYTES / (1024 * 1024)


class DocumentFilterForm(forms.Form):
    q = forms.CharField(required=False, max_length=100, strip=True)
    category = forms.ChoiceField(required=False, choices=[("", "All categories")] + list(Document.Category.choices))
    visibility = forms.ChoiceField(required=False,
                                   choices=[("", "Any visibility")] + list(Document.Visibility.choices))
    state = forms.ChoiceField(required=False, choices=[("", "Available"), ("deleted", "Removed")])
