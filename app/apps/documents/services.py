"""
The only way documents are listed, read, uploaded, changed or downloaded.

    Employee (documents.view_general_documents)  browse/download documents shared
                                                 with all employees
    HR       (documents.manage_documents)        everything, including HR-only
                                                 documents; upload, edit, remove, restore
    Administrator                                nothing, unless Keycloak also grants HR

Documents a user may not see are reported as "not found" (their existence is
not revealed) and the attempt is audited.
"""

import os

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404
from django.utils import timezone

from apps.audit.services import Category, Outcome, record

from .models import Document
from .storage import document_storage, new_stored_name, safe_path
from .validation import clean_original_filename, validate_upload

VIEW_GENERAL = "documents.view_general_documents"
MANAGE = "documents.manage_documents"


def can_manage(user):
    return user.has_perm(MANAGE)


def can_browse(user):
    return can_manage(user) or user.has_perm(VIEW_GENERAL)


def _audit(request, action, document, outcome=Outcome.SUCCESS, **detail):
    # Metadata only: never file contents.
    record(category=Category.DOCUMENTS, action=action, outcome=outcome, request=request,
           target=f"document:{document.pk}",
           detail={"document_id": document.pk, "title": document.title[:100], "visibility": document.visibility,
                   **detail})


# ---------------------------------------------------------------- reading
def visible_documents(user, include_deleted=False):
    if can_manage(user):
        documents = Document.objects.all()
        return documents if include_deleted else documents.filter(is_deleted=False)
    if user.has_perm(VIEW_GENERAL):
        return Document.objects.filter(is_deleted=False, visibility=Document.Visibility.ALL_EMPLOYEES)
    return Document.objects.none()


def search(queryset, q="", category="", visibility=""):
    if q:
        queryset = queryset.filter(Q(title__icontains=q) | Q(description__icontains=q)
                                   | Q(original_filename__icontains=q))
    if category in Document.Category.values:
        queryset = queryset.filter(category=category)
    if visibility in Document.Visibility.values:
        queryset = queryset.filter(visibility=visibility)
    return queryset


def get_document_for(request, pk, *, action="document.view", include_deleted=False):
    user = request.user
    if not can_browse(user):
        raise PermissionDenied
    document = Document.objects.select_related("uploaded_by").filter(pk=pk).first()
    if document is None:
        raise Http404("No such document")
    allowed = visible_documents(user, include_deleted=include_deleted).filter(pk=pk).exists()
    if not allowed:
        if not document.is_deleted:
            _audit(request, action, document, outcome=Outcome.DENIED)
        raise Http404("No such document")
    return document


def download_response(request, pk):
    """Stream a permitted file from private storage, as an attachment."""
    document = get_document_for(request, pk, action="document.download")
    try:
        handle = open(safe_path(document.stored_name), "rb")
    except FileNotFoundError:
        raise Http404("File missing")
    _audit(request, "document.download", document, size=document.size_bytes)
    response = FileResponse(handle, as_attachment=True, filename=document.original_filename,
                            content_type=document.content_type)
    response["Cache-Control"] = "private, no-store"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


# --------------------------------------------------------------- changing
def _require_manager(user):
    if not can_manage(user):
        raise PermissionDenied("Only HR can manage documents.")


def _validate_metadata(title, category, visibility):
    title = (title or "").strip()
    errors = {}
    if not title:
        errors["title"] = "Enter a title."
    if category not in Document.Category.values:
        errors["category"] = "Choose a valid category."
    if visibility not in Document.Visibility.values:
        errors["visibility"] = "Choose who may see the document."
    if errors:
        raise ValidationError(errors)
    return title[:200]


def upload_document(request, *, uploaded_file, title, description, category, visibility):
    user = request.user
    _require_manager(user)
    title = _validate_metadata(title, category, visibility)
    try:
        file_type, content_type, size, sha256 = validate_upload(uploaded_file)
    except ValidationError as error:
        record(category=Category.DOCUMENTS, action="document.upload", outcome=Outcome.DENIED, request=request,
               target="document:new", detail={"reason": error.messages[0][:200],
                                              "filename": clean_original_filename(getattr(uploaded_file, "name", ""))})
        raise ValidationError({"file": error.messages})

    storage = document_storage()
    stored_name = storage.save(new_stored_name(file_type), uploaded_file)
    try:
        with transaction.atomic():
            document = Document.objects.create(
                title=title, description=(description or "").strip()[:2000], category=category,
                visibility=visibility, original_filename=clean_original_filename(uploaded_file.name),
                stored_name=stored_name, file_type=file_type, content_type=content_type, size_bytes=size,
                sha256=sha256, uploaded_by=user, updated_by=user,
            )
            _audit(request, "document.upload", document, file_type=file_type, size=size, sha256=sha256,
                   filename=document.original_filename)
    except Exception:
        storage.delete(stored_name)  # no orphaned file if the database write fails
        raise
    return document


@transaction.atomic
def update_document(request, document, *, title, description, category, visibility):
    _require_manager(request.user)
    title = _validate_metadata(title, category, visibility)
    before = {"title": document.title, "category": document.category, "visibility": document.visibility}
    document.title, document.description = title, (description or "").strip()[:2000]
    document.category, document.visibility = category, visibility
    document.updated_by = request.user
    document.save()
    changes = {k: [v, getattr(document, k)] for k, v in before.items() if v != getattr(document, k)}
    _audit(request, "document.update", document, changes=changes)
    return document


@transaction.atomic
def remove_document(request, document):
    """Soft delete: hidden everywhere, file kept in private storage for recovery."""
    _require_manager(request.user)
    if not document.is_deleted:
        document.is_deleted, document.deleted_at, document.deleted_by = True, timezone.now(), request.user
        document.save(update_fields=["is_deleted", "deleted_at", "deleted_by", "updated_at"])
        _audit(request, "document.delete", document)
    return document


@transaction.atomic
def restore_document(request, document):
    _require_manager(request.user)
    if document.is_deleted:
        document.is_deleted, document.deleted_at, document.deleted_by = False, None, None
        document.save(update_fields=["is_deleted", "deleted_at", "deleted_by", "updated_at"])
        _audit(request, "document.restore", document)
    return document


def file_exists(document):
    try:
        return os.path.exists(safe_path(document.stored_name))
    except Exception:  # noqa: BLE001
        return False
