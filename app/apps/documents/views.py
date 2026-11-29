from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import services
from .forms import DocumentFilterForm, DocumentMetadataForm, DocumentUploadForm
from .models import Document


def _apply_errors(form, error):
    for field, errs in error.message_dict.items():
        form.add_error(field if field in form.fields else None, errs)


def _page(request, queryset, size=20):
    paginator = Paginator(queryset, size)
    page = paginator.get_page(request.GET.get("page"))
    return page, paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1)


@require_GET
def repository(request):
    if not services.can_browse(request.user):
        raise PermissionDenied
    form = DocumentFilterForm(request.GET or None)
    form.is_valid() if form.is_bound else None
    data = form.cleaned_data if form.is_bound else {}
    documents = services.search(services.visible_documents(request.user), data.get("q", ""),
                                data.get("category", ""),
                                data.get("visibility", "") if services.can_manage(request.user) else "")
    page, page_range = _page(request, documents.select_related("uploaded_by"))
    return render(request, "documents/repository.html", {
        "form": form, "filters": data, "page_obj": page, "page_range": page_range, "documents": page.object_list,
        "is_manager": services.can_manage(request.user), "nav_item": "documents",
    })


@require_GET
def document_detail(request, pk):
    document = services.get_document_for(request, pk)
    return render(request, "documents/detail.html", {
        "document": document, "is_manager": services.can_manage(request.user),
        "file_present": services.file_exists(document), "nav_item": "documents",
    })


@require_GET
def download(request, pk):
    return services.download_response(request, pk)


@require_GET
@permission_required(services.MANAGE, raise_exception=True)
def manage(request):
    form = DocumentFilterForm(request.GET or None)
    form.is_valid() if form.is_bound else None
    data = form.cleaned_data if form.is_bound else {}
    deleted = data.get("state") == "deleted"
    documents = services.visible_documents(request.user, include_deleted=True).filter(is_deleted=deleted)
    documents = services.search(documents, data.get("q", ""), data.get("category", ""), data.get("visibility", ""))
    page, page_range = _page(request, documents.select_related("uploaded_by"))
    counts = {
        "all": Document.objects.filter(is_deleted=False, visibility=Document.Visibility.ALL_EMPLOYEES).count(),
        "hr": Document.objects.filter(is_deleted=False, visibility=Document.Visibility.HR_ONLY).count(),
        "removed": Document.objects.filter(is_deleted=True).count(),
    }
    return render(request, "documents/manage.html", {
        "form": form, "filters": data, "page_obj": page, "page_range": page_range, "documents": page.object_list,
        "counts": counts, "showing_deleted": deleted, "nav_item": "manage_documents",
    })


@require_http_methods(["GET", "POST"])
@permission_required(services.MANAGE, raise_exception=True)
def upload(request):
    form = DocumentUploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            document = services.upload_document(
                request, uploaded_file=data["file"], title=data["title"], description=data["description"],
                category=data["category"], visibility=data["visibility"],
            )
        except ValidationError as error:
            _apply_errors(form, error)
        else:
            messages.success(request, f"“{document.title}” was uploaded.")
            return redirect("documents:detail", pk=document.pk)
    return render(request, "documents/upload.html", {
        "form": form, "max_mb": settings.DOCUMENT_MAX_UPLOAD_BYTES / (1024 * 1024), "nav_item": "manage_documents",
    })


@require_http_methods(["GET", "POST"])
@permission_required(services.MANAGE, raise_exception=True)
def edit(request, pk):
    document = services.get_document_for(request, pk, include_deleted=True)
    initial = {"title": document.title, "description": document.description, "category": document.category,
               "visibility": document.visibility}
    form = DocumentMetadataForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            services.update_document(request, document, **form.cleaned_data)
        except ValidationError as error:
            _apply_errors(form, error)
        else:
            messages.success(request, "Document details saved.")
            return redirect("documents:detail", pk=document.pk) if not document.is_deleted else redirect(
                "documents:manage")
    return render(request, "documents/edit.html", {"form": form, "document": document,
                                                    "nav_item": "manage_documents"})


@require_POST
@permission_required(services.MANAGE, raise_exception=True)
def remove(request, pk):
    document = services.get_document_for(request, pk)
    services.remove_document(request, document)
    messages.success(request, f"“{document.title}” was removed. It can be restored from Document management.")
    return redirect("documents:manage")


@require_POST
@permission_required(services.MANAGE, raise_exception=True)
def restore(request, pk):
    document = services.get_document_for(request, pk, include_deleted=True)
    services.restore_document(request, document)
    messages.success(request, f"“{document.title}” was restored.")
    return redirect("documents:detail", pk=document.pk)
