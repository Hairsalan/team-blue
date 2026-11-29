"""
Upload validation. A file is accepted only if its extension AND its content
match an allowed type, and it is within the configured size limit.

- PDF:  must start with the "%PDF-" signature and must not contain active
        content: JavaScript, launch actions, embedded files or rich media
        (Phase 7). This checks the PDF's own dictionaries (names may be
        #-escaped, which is decoded); content hidden inside compressed object
        streams is not decompressed, so it complements but does not replace
        an antivirus scan.
- DOCX: must be a ZIP package containing [Content_Types].xml and
        word/document.xml, with no macros (vbaProject.bin / macroEnabled
        content types), a bounded number of entries and a bounded total
        uncompressed size (zip-bomb protection).
"""

import hashlib
import os
import re
import zipfile

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.text import get_valid_filename

ALLOWED = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
DOCX_MAX_ENTRIES = 2000
DOCX_MAX_UNCOMPRESSED = 200 * 1024 * 1024
# PDF name objects that start scripts or programs, or carry other files.
PDF_NAME = re.compile(rb"/([^\s/<>\[\]()%{}]+)")
PDF_ACTIVE_NAMES = {b"JavaScript", b"JS", b"Launch", b"EmbeddedFile", b"EmbeddedFiles", b"RichMedia"}


def human_size(size):
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "bytes" else f"{size:.1f} {unit}"
        size /= 1024


def clean_original_filename(name):
    """Display/download name: base name only, safe characters, bounded length."""
    base = os.path.basename((name or "").replace("\\", "/"))
    stem, ext = os.path.splitext(base)
    stem = get_valid_filename(stem)[:150] or "document"
    return f"{stem}{ext.lower()}"


def _check_pdf(fileobj):
    fileobj.seek(0)
    data = b"".join(fileobj.chunks())
    for match in PDF_NAME.finditer(data):
        name = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), match.group(1))
        if name in PDF_ACTIVE_NAMES:
            raise ValidationError("PDF files with scripts, launch actions or attached files are not accepted. "
                                  "Save or print the document as a plain PDF and upload it again.")


def _check_docx(fileobj):
    fileobj.seek(0)
    if not zipfile.is_zipfile(fileobj):
        raise ValidationError("This file is not a valid DOCX document.")
    fileobj.seek(0)
    try:
        with zipfile.ZipFile(fileobj) as package:
            entries = package.infolist()
            names = {entry.filename for entry in entries}
            if len(entries) > DOCX_MAX_ENTRIES or sum(e.file_size for e in entries) > DOCX_MAX_UNCOMPRESSED:
                raise ValidationError("This DOCX package is too large when unpacked.")
            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                raise ValidationError("This file is not a valid DOCX document.")
            content_types = package.read("[Content_Types].xml")[:200_000]
            if b"macroEnabled" in content_types or any(n.lower().endswith("vbaproject.bin") for n in names):
                raise ValidationError("Documents containing macros are not allowed.")
    except zipfile.BadZipFile:
        raise ValidationError("This file is not a valid DOCX document.")


def validate_upload(uploaded):
    """Validate an UploadedFile. Returns (file_type, content_type, size, sha256)."""
    limit = settings.DOCUMENT_MAX_UPLOAD_BYTES
    if uploaded is None or uploaded.size == 0:
        raise ValidationError("Choose a non-empty file.")
    if uploaded.size > limit:
        raise ValidationError(f"The file is {human_size(uploaded.size)}; the maximum is {human_size(limit)}.")
    extension = os.path.splitext(uploaded.name or "")[1].lower().lstrip(".")
    if extension not in ALLOWED:
        raise ValidationError("Only PDF and DOCX files can be uploaded.")

    digest, size = hashlib.sha256(), 0
    uploaded.seek(0)
    head = b""
    for chunk in uploaded.chunks():
        if not head:
            head = chunk[:8]
        size += len(chunk)
        if size > limit:
            raise ValidationError(f"The file is larger than the maximum of {human_size(limit)}.")
        digest.update(chunk)

    if extension == "pdf" and not head.startswith(b"%PDF-"):
        raise ValidationError("This file is not a valid PDF document.")
    if extension == "pdf":
        _check_pdf(uploaded)
    if extension == "docx":
        _check_docx(uploaded)
    uploaded.seek(0)
    return extension, ALLOWED[extension], size, digest.hexdigest()
