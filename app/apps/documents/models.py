"""
HR documents. Metadata lives in the blueportal database; the file itself lives
in private storage (a Docker volume, see apps.documents.storage) under a random
name. Documents are never hard-deleted by the application (soft delete).
"""

from django.conf import settings
from django.db import models


class Document(models.Model):
    class Visibility(models.TextChoices):
        ALL_EMPLOYEES = "all", "All employees"
        HR_ONLY = "hr", "HR only"

    class Category(models.TextChoices):
        POLICY = "policy", "Policy"
        HANDBOOK = "handbook", "Handbook and guides"
        FORM = "form", "Form or template"
        BENEFITS = "benefits", "Benefits"
        PAYROLL = "payroll", "Payroll"
        TRAINING = "training", "Training"
        INTERNAL = "internal", "HR internal"
        OTHER = "other", "Other"

    title = models.CharField(max_length=200)
    description = models.TextField(max_length=2000, blank=True)
    category = models.CharField(max_length=24, choices=Category.choices)
    visibility = models.CharField(max_length=8, choices=Visibility.choices, default=Visibility.HR_ONLY,
                                  db_index=True)

    # File facts. The original name is only metadata (download name); the file is
    # stored as "<random 32 hex>.<pdf|docx>" so a user-supplied name never reaches the disk.
    original_filename = models.CharField(max_length=255)
    stored_name = models.CharField(max_length=40, unique=True)
    file_type = models.CharField(max_length=8)          # pdf | docx
    content_type = models.CharField(max_length=100)
    size_bytes = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64)

    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    uploaded_at = models.DateTimeField(auto_now_add=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)
    is_deleted = models.BooleanField(default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="+")

    class Meta:
        ordering = ["title", "id"]
        default_permissions = ()
        permissions = [
            ("view_general_documents", "Can view documents shared with all employees"),
            ("manage_documents", "Can upload and manage HR documents, including HR-only documents"),
        ]

    def __str__(self):
        return self.title

    @property
    def is_hr_only(self):
        return self.visibility == self.Visibility.HR_ONLY
