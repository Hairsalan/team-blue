"""HR document repository: upload validation, private storage, authorization, soft delete, audit."""

import hashlib
import io
import os
import shutil
import tempfile
import zipfile

from django.core.exceptions import SuspiciousFileOperation
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import Resolver404, resolve

from apps.accounts.roles import Role
from apps.accounts.services import create_portal_user
from apps.audit.models import AuditEvent
from apps.core.testing import SecureClient
from apps.documents.models import Document
from apps.documents.storage import STORED_NAME, safe_path
from apps.hr.tests.base import HRTestCase, sign_in

PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"


def docx_bytes(extra=None, content_types=b'<Types><Default Extension="xml" ContentType="application/xml"/></Types>'):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        package.writestr("[Content_Types].xml", content_types)
        package.writestr("word/document.xml", b"<w:document/>")
        for name, data in (extra or {}).items():
            package.writestr(name, data)
    return buffer.getvalue()


def upload(name, data, content_type="application/octet-stream"):
    return SimpleUploadedFile(name, data, content_type=content_type)


class DocumentTestCase(HRTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.employee = create_portal_user("emp.georgi", [Role.EMPLOYEE], emp_no=10001)
        cls.hr = create_portal_user("hr.sumant", [Role.EMPLOYEE, Role.HR], emp_no=10009)
        cls.admin = create_portal_user("admin.parto", [Role.ADMIN], emp_no=10003)
        cls.admin_hr = create_portal_user("adminhr.chirstian", [Role.ADMIN, Role.HR], emp_no=10004)

    def setUp(self):
        super().setUp()
        self.storage_dir = tempfile.mkdtemp(prefix="bp-doc-test-")
        override = override_settings(DOCUMENT_STORAGE_ROOT=self.storage_dir)
        override.enable()
        self.addCleanup(override.disable)
        self.addCleanup(shutil.rmtree, self.storage_dir, ignore_errors=True)

    def client_for(self, user):
        client = SecureClient()
        sign_in(client, user)
        return client

    def post_upload(self, client, file, title="Leave policy", visibility="all", category="policy"):
        return client.post("/documents/manage/upload/", {"title": title, "description": "Rules for annual leave.",
                                                         "category": category, "visibility": visibility, "file": file})

    def stored_files(self):
        return sorted(os.listdir(self.storage_dir))

    def make_doc(self, visibility="all", title=None, data=PDF, name="policy.pdf"):
        response = self.post_upload(self.client_for(self.hr), upload(name, data), title=title or f"{visibility} doc",
                                    visibility=visibility)
        self.assertEqual(response.status_code, 302, getattr(response, "context", None) and response.context["form"].errors)
        return Document.objects.get(title=title or f"{visibility} doc")


class UploadTests(DocumentTestCase):
    def test_hr_uploads_a_pdf(self):
        response = self.post_upload(self.client_for(self.hr), upload("Leave Policy 2024.pdf", PDF, "application/pdf"))
        document = Document.objects.get()
        self.assertRedirects(response, f"/documents/{document.pk}/", fetch_redirect_response=False)
        self.assertRegex(document.stored_name, STORED_NAME)
        self.assertEqual(document.original_filename, "Leave_Policy_2024.pdf")
        self.assertEqual((document.file_type, document.content_type, document.size_bytes),
                         ("pdf", "application/pdf", len(PDF)))
        self.assertEqual(document.sha256, hashlib.sha256(PDF).hexdigest())
        self.assertEqual(self.stored_files(), [document.stored_name])
        with open(os.path.join(self.storage_dir, document.stored_name), "rb") as fh:
            self.assertEqual(fh.read(), PDF)
        event = AuditEvent.objects.get(action="document.upload", outcome="success")
        self.assertEqual(event.actor_username, "hr.sumant")
        self.assertEqual(event.detail["sha256"], document.sha256)
        self.assertNotIn("PDF-1.4", str(event.detail))  # never the contents

    def test_hr_uploads_a_docx(self):
        self.post_upload(self.client_for(self.hr), upload("contract.docx", docx_bytes()), visibility="hr")
        document = Document.objects.get()
        self.assertEqual((document.file_type, document.visibility), ("docx", "hr"))

    def test_invalid_types_are_rejected(self):
        client = self.client_for(self.hr)
        cases = [
            ("tool.exe", b"MZ\x90\x00"),                                   # wrong extension
            ("fake.pdf", b"Hello, I am not a PDF"),                        # renamed text file
            ("fake.docx", PDF),                                            # PDF renamed to DOCX
            ("macro.docx", docx_bytes({"word/vbaProject.bin": b"x"})),     # macros
            ("macro2.docx", docx_bytes(content_types=b"<Types>application/vnd.ms-word.document.macroEnabled.main+xml</Types>")),
            ("notes.docm", docx_bytes()),                                  # macro-enabled extension
            ("page.html", b"<script>alert(1)</script>"),
            ("empty.pdf", b""),
        ]
        for name, data in cases:
            response = self.post_upload(client, upload(name, data), title=f"bad {name}")
            self.assertEqual(response.status_code, 200, name)
            self.assertContains(response, "form-error")
        self.assertFalse(Document.objects.exists())
        self.assertEqual(self.stored_files(), [])  # nothing written to storage
        self.assertGreaterEqual(AuditEvent.objects.filter(action="document.upload", outcome="denied").count(), 6)

    def test_pdfs_with_active_content_are_rejected(self):
        # Phase 7: scripts, launch actions and embedded files (also #-escaped names).
        client = self.client_for(self.hr)
        cases = {
            "script.pdf": b"%PDF-1.4\n1 0 obj << /Type /Catalog /OpenAction << /S /JavaScript /JS (app.alert(1)) >> >> endobj\n%%EOF\n",
            "escaped.pdf": b"%PDF-1.4\n1 0 obj << /OpenAction << /S /J#61vaScript /J#53 (x) >> >> endobj\n%%EOF\n",
            "launch.pdf": b"%PDF-1.4\n1 0 obj << /OpenAction << /S /Launch /F (cmd.exe) >> >> endobj\n%%EOF\n",
            "attached.pdf": b"%PDF-1.4\n1 0 obj << /Names << /EmbeddedFiles 2 0 R >> >> endobj\n%%EOF\n",
        }
        for name, data in cases.items():
            response = self.post_upload(client, upload(name, data, "application/pdf"), title=f"bad {name}")
            self.assertContains(response, "PDF files with scripts, launch actions or attached files are not accepted",
                                msg_prefix=name)
        self.assertFalse(Document.objects.exists())
        self.assertEqual(self.stored_files(), [])
        self.assertEqual(AuditEvent.objects.filter(action="document.upload", outcome="denied").count(), 4)

    def test_ordinary_pdf_names_are_not_mistaken_for_scripts(self):
        pdf = b"%PDF-1.4\n1 0 obj << /Type /Catalog /JSONData (x) /Title (JavaScript guide) >> endobj\n%%EOF\n"
        self.post_upload(self.client_for(self.hr), upload("guide.pdf", pdf, "application/pdf"))
        self.assertEqual(Document.objects.count(), 1)

    @override_settings(DOCUMENT_MAX_UPLOAD_BYTES=1024)
    def test_oversized_files_are_rejected(self):
        response = self.post_upload(self.client_for(self.hr), upload("big.pdf", PDF + b"0" * 2048))
        self.assertContains(response, "the maximum is 1.0 KB")
        self.assertFalse(Document.objects.exists())
        self.assertEqual(self.stored_files(), [])

    def test_path_traversal_names_cannot_reach_the_disk(self):
        self.post_upload(self.client_for(self.hr), upload("../../../etc/cron.d/evil.pdf", PDF))
        document = Document.objects.get()
        self.assertEqual(document.original_filename, "evil.pdf")
        self.assertRegex(document.stored_name, STORED_NAME)
        self.assertEqual(self.stored_files(), [document.stored_name])
        for bad in ("../secret.pdf", "/etc/passwd", "..\\x.pdf", "a" * 32 + ".exe", "../" + document.stored_name, ""):
            with self.assertRaises(SuspiciousFileOperation, msg=bad):
                safe_path(bad)

    def test_only_hr_can_upload_edit_or_remove(self):
        document = self.make_doc()
        for user in (self.employee, self.admin):
            client = self.client_for(user)
            self.assertEqual(self.post_upload(client, upload("x.pdf", PDF), title="intruder").status_code, 403)
            self.assertEqual(client.get("/documents/manage/").status_code, 403)
            self.assertEqual(client.post(f"/documents/manage/{document.pk}/edit/",
                                         {"title": "hacked", "category": "policy", "visibility": "all"}).status_code, 403)
            self.assertEqual(client.post(f"/documents/manage/{document.pk}/remove/").status_code, 403)
        document.refresh_from_db()
        self.assertEqual((document.title, document.is_deleted), ("all doc", False))
        self.assertFalse(Document.objects.filter(title="intruder").exists())


class AccessTests(DocumentTestCase):
    def test_employees_see_general_documents_only(self):
        general = self.make_doc("all", "Employee handbook")
        private = self.make_doc("hr", "Salary bands 2025")
        page = self.client_for(self.employee).get("/documents/")
        self.assertContains(page, "Employee handbook")
        self.assertNotContains(page, "Salary bands 2025")
        hr_page = self.client_for(self.hr).get("/documents/")
        self.assertContains(hr_page, "Salary bands 2025")
        self.assertContains(hr_page, "HR only")
        self.assertEqual(self.client_for(self.employee).get(f"/documents/{general.pk}/").status_code, 200)
        self.assertEqual(self.client_for(self.employee).get(f"/documents/{private.pk}/").status_code, 404)

    def test_permitted_download_goes_through_django(self):
        general = self.make_doc("all", "Employee handbook", name="Handbook.pdf")
        response = self.client_for(self.employee).get(f"/documents/{general.pk}/download/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), PDF)
        self.assertIn('attachment; filename="Handbook.pdf"', response["Content-Disposition"])
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertIn("sandbox", response["Content-Security-Policy"])
        event = AuditEvent.objects.get(action="document.download", outcome="success")
        self.assertEqual((event.actor_username, event.target), ("emp.georgi", f"document:{general.pk}"))

    def test_hr_only_documents_cannot_be_downloaded_by_employees_or_admins(self):
        private = self.make_doc("hr", "Salary bands 2025")
        for user in (self.employee, self.admin):
            response = self.client_for(user).get(f"/documents/{private.pk}/download/")
            self.assertIn(response.status_code, (403, 404), user.username)
            self.assertNotIn(PDF, response.content)
        denied = AuditEvent.objects.filter(action="document.download", outcome="denied")
        self.assertEqual(denied.get().actor_username, "emp.georgi")  # admin is refused before any lookup (403)
        self.assertEqual(self.client_for(self.hr).get(f"/documents/{private.pk}/download/").status_code, 200)
        self.assertEqual(self.client_for(self.admin_hr).get(f"/documents/{private.pk}/download/").status_code, 200)

    def test_admin_without_hr_role_has_no_repository_access(self):
        general = self.make_doc("all")
        client = self.client_for(self.admin)
        for url in ("/documents/", f"/documents/{general.pk}/", f"/documents/{general.pk}/download/"):
            self.assertEqual(client.get(url).status_code, 403, url)

    def test_anonymous_users_are_sent_to_sign_in(self):
        general = self.make_doc("all")
        response = SecureClient().get(f"/documents/{general.pk}/download/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])

    def test_storage_is_not_publicly_reachable(self):
        document = self.make_doc("all")
        client = self.client_for(self.hr)
        for url in (f"/media/{document.stored_name}", f"/documents/{document.stored_name}",
                    f"/documents/files/{document.stored_name}", f"/static/{document.stored_name}",
                    f"/static/../documents/{document.stored_name}"):
            self.assertEqual(client.get(url).status_code, 404, url)
            with self.assertRaises(Resolver404):
                resolve(url)
        from django.conf import settings
        self.assertFalse(os.path.abspath(settings.DOCUMENT_STORAGE_ROOT).startswith(str(settings.STATIC_ROOT)))
        self.assertFalse(os.path.abspath(settings.DOCUMENT_STORAGE_ROOT).startswith(str(settings.BASE_DIR)))


class LifecycleTests(DocumentTestCase):
    def test_hr_updates_metadata_and_visibility(self):
        document = self.make_doc("hr", "Draft policy")
        response = self.client_for(self.hr).post(f"/documents/manage/{document.pk}/edit/", {
            "title": "Final policy", "description": "Approved.", "category": "policy", "visibility": "all"})
        self.assertRedirects(response, f"/documents/{document.pk}/", fetch_redirect_response=False)
        document.refresh_from_db()
        self.assertEqual((document.title, document.visibility), ("Final policy", "all"))
        event = AuditEvent.objects.get(action="document.update")
        self.assertEqual(event.detail["changes"]["visibility"], ["hr", "all"])
        self.assertContains(self.client_for(self.employee).get("/documents/"), "Final policy")

    def test_soft_delete_and_restore(self):
        document = self.make_doc("all", "Old handbook")
        hr = self.client_for(self.hr)
        hr.post(f"/documents/manage/{document.pk}/remove/")
        document.refresh_from_db()
        self.assertTrue(document.is_deleted)
        self.assertEqual(document.deleted_by, self.hr)
        self.assertEqual(self.stored_files(), [document.stored_name])  # file kept for recovery
        employee = self.client_for(self.employee)
        self.assertNotContains(employee.get("/documents/"), "Old handbook")
        self.assertEqual(employee.get(f"/documents/{document.pk}/download/").status_code, 404)
        self.assertEqual(hr.get(f"/documents/{document.pk}/download/").status_code, 404)  # removed for everyone
        self.assertContains(hr.get("/documents/manage/", {"state": "deleted"}), "Old handbook")
        hr.post(f"/documents/manage/{document.pk}/restore/")
        document.refresh_from_db()
        self.assertFalse(document.is_deleted)
        self.assertEqual(employee.get(f"/documents/{document.pk}/download/").status_code, 200)
        actions = list(AuditEvent.objects.filter(category="document").values_list("action", flat=True))
        for action in ("document.upload", "document.delete", "document.restore", "document.download"):
            self.assertIn(action, actions)

    def test_remove_requires_post(self):
        document = self.make_doc("all")
        self.assertEqual(self.client_for(self.hr).get(f"/documents/manage/{document.pk}/remove/").status_code, 405)
        document.refresh_from_db()
        self.assertFalse(document.is_deleted)

    def test_search_and_filters(self):
        self.make_doc("all", "Travel expenses form")
        self.make_doc("all", "Code of conduct")
        client = self.client_for(self.employee)
        titles = lambda **p: [d.title for d in client.get("/documents/", p).context["documents"]]  # noqa: E731
        self.assertEqual(titles(q="travel"), ["Travel expenses form"])
        self.assertEqual(titles(category="training"), [])
        self.assertEqual(sorted(titles()), ["Code of conduct", "Travel expenses form"])
