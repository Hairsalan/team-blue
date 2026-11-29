"""
Private document storage.

Files live in settings.DOCUMENT_STORAGE_ROOT (a Docker volume mounted only into
the app container). Nothing maps a URL to this directory: it is not under
STATIC_ROOT, there is no MEDIA_URL, and Caddy only proxies to Django. The only
way to read a file is the authorized download view.
"""

import re
import uuid

from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation
from django.core.files.storage import FileSystemStorage

#: The only shape a stored name may have. Checked before every file access, so
#: nothing resembling a path ("../", "/", "\\") can ever be opened.
STORED_NAME = re.compile(r"^[0-9a-f]{32}\.(pdf|docx)$")


def document_storage():
    return FileSystemStorage(
        location=settings.DOCUMENT_STORAGE_ROOT,
        base_url=None,  # no public URL exists for these files
        file_permissions_mode=0o640,
        directory_permissions_mode=0o750,
    )


def new_stored_name(extension):
    return f"{uuid.uuid4().hex}.{extension}"


def safe_path(stored_name):
    """Absolute path of a stored file, after validating the name strictly."""
    if not STORED_NAME.fullmatch(stored_name or ""):
        raise SuspiciousFileOperation("Invalid stored document name")
    # FileSystemStorage.path() additionally refuses anything outside its root.
    return document_storage().path(stored_name)
