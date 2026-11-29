"""
End-to-end check of the Phase 5 workflows on the RUNNING stack (HTTPS, real
Keycloak sign-in, the three demo accounts):

  HR requests   employee submits -> HR assigns, prioritises, replies, adds an
                internal note -> employee sees the reply but not the note ->
                employee follows up -> HR resolves. Role boundaries for all three.
  Documents     HR uploads a general PDF and an HR-only DOCX (and a rejected
                .exe) -> employee sees/downloads only the general one ->
                admin is refused -> HR removes both -> downloads stop.
  Audit         the administrator sees every ticket and document event.

Reuses the browser helpers of verify-sso.py (TLS verified against the local
CA, cookies, CSRF, Referer). Leaves a resolved test ticket and two removed
test documents behind (names start with "[verify]").

    python scripts\\sso\\verify-workflows.py
"""

import importlib.util
import io
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("verify_sso", Path(__file__).with_name("verify-sso.py"))
sso = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sso)
APP, check = sso.APP, sso.check

STAMP = time.strftime("%Y%m%d-%H%M%S")
PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"


def docx_bytes():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        package.writestr("[Content_Types].xml", b'<Types><Default Extension="xml" ContentType="application/xml"/></Types>')
        package.writestr("word/document.xml", b"<w:document/>")
    return buffer.getvalue()


def sign_in(username, env_key, next_path="/"):
    browser, (status, url, html) = sso.sign_in(username, sso.ENV[env_key], next_path=next_path)
    check(f"{username} signed in", status == 200 and url.startswith(APP), url)
    return browser


def csrf_of(browser, html, action=None):
    for form in browser.forms(html):
        if action is None or form["action"] == action:
            token = form["inputs"].get("csrfmiddlewaretoken")
            if token:
                return token
    return None


def post_form(browser, path, fields, page_path):
    status, url, html = browser.get(page_path)
    token = csrf_of(browser, html)
    return browser.request(APP + path, dict(fields, csrfmiddlewaretoken=token or ""), referer=APP + page_path)


def post_multipart(browser, path, fields, file_field, filename, data, content_type, page_path):
    status, url, html = browser.get(page_path)
    fields = dict(fields, csrfmiddlewaretoken=csrf_of(browser, html) or "")
    boundary = uuid.uuid4().hex
    body = io.BytesIO()
    for name, value in fields.items():
        body.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    body.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
               f"Content-Type: {content_type}\r\n\r\n".encode() + data + b"\r\n")
    body.write(f"--{boundary}--\r\n".encode())
    request = urllib.request.Request(APP + path, data=body.getvalue())
    request.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    request.add_header("Referer", APP + page_path)
    try:
        with browser.opener.open(request, timeout=30) as response:
            return response.status, response.geturl(), response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, error.geturl(), error.read().decode("utf-8", "replace")


def raw_get(browser, path):
    try:
        with browser.opener.open(APP + path, timeout=30) as response:
            return response.status, response.read(), response.headers
    except urllib.error.HTTPError as error:
        return error.code, error.read(), error.headers


def main():
    subject = f"[verify] Payslip question {STAMP}"
    note = f"INTERNAL-NOTE-{STAMP}"
    reply = f"HR reply {STAMP}: the deduction is the pension contribution."

    print("[HR requests]")
    employee = sign_in("employee.demo", "BLUEPORTAL_DEMO_EMPLOYEE_PASSWORD", "/requests/")
    status, url, html = post_form(employee, "/requests/new/", {
        "category": "payroll", "subject": subject, "description": "Why is my June net pay lower?"}, "/requests/new/")
    match = re.search(r"/requests/(\d+)/$", url)
    check("employee submitted a request and landed on it", status == 200 and match and subject in html, url)
    ticket_id = match.group(1) if match else "0"
    check("employee's list shows the request", subject in employee.get("/requests/")[2])
    check("employee cannot open ticket management (403)", employee.get("/requests/manage/")[0] == 403)
    status, _, _ = post_form(employee, f"/requests/{ticket_id}/update/",
                             {"status": "resolved", "priority": "urgent", "assignee": ""}, f"/requests/{ticket_id}/")
    check("employee cannot change status/assignment (403)", status == 403)

    hr = sign_in("hr.demo", "BLUEPORTAL_DEMO_HR_PASSWORD", "/requests/manage/")
    check("HR sees the request in ticket management", subject in hr.get("/requests/manage/")[2])
    status, url, html = hr.get(f"/requests/{ticket_id}/")
    me = re.search(r'<option value="(\d+)"[^>]*>Karsten Sigstam</option>', html)
    check("HR can open it and assign to HR staff", status == 200 and me is not None)
    post_form(hr, f"/requests/{ticket_id}/update/",
              {"status": "in_progress", "priority": "high", "assignee": me.group(1) if me else ""}, f"/requests/{ticket_id}/")
    post_form(hr, f"/requests/{ticket_id}/comment/", {"body": reply}, f"/requests/{ticket_id}/")
    status, url, html = post_form(hr, f"/requests/{ticket_id}/comment/", {"body": note, "internal": "on"},
                                  f"/requests/{ticket_id}/")
    check("HR sees status, assignment, reply and internal note",
          "In progress" in html and "Karsten Sigstam" in html and reply in html and note in html)

    status, url, html = employee.get(f"/requests/{ticket_id}/")
    check("employee sees HR's reply and the new status", reply in html and "In progress" in html)
    check("employee does NOT see the internal note", note not in html and "data-internal-note" not in html)
    post_form(employee, f"/requests/{ticket_id}/comment/", {"body": "Thanks, understood."}, f"/requests/{ticket_id}/")
    status, url, html = hr.get(f"/requests/{ticket_id}/")
    check("HR sees the employee's follow-up and the full history",
          "Thanks, understood." in html and "Status changed" in html and "Internal note added" in html)
    post_form(hr, f"/requests/{ticket_id}/update/",
              {"status": "resolved", "priority": "high", "assignee": me.group(1) if me else ""}, f"/requests/{ticket_id}/")
    check("HR resolved the request", "Resolved" in employee.get(f"/requests/{ticket_id}/")[2])

    print("\n[Documents]")
    general_title, private_title = f"[verify] Leave policy {STAMP}", f"[verify] Salary bands {STAMP}"
    status, url, html = post_multipart(hr, "/documents/manage/upload/", {
        "title": general_title, "description": "General", "category": "policy", "visibility": "all"},
        "file", "Leave policy.pdf", PDF, "application/pdf", "/documents/manage/upload/")
    general = re.search(r"/documents/(\d+)/$", url)
    check("HR uploaded a general PDF", status == 200 and general and general_title in html, url)
    status, url, html = post_multipart(hr, "/documents/manage/upload/", {
        "title": private_title, "description": "HR only", "category": "internal", "visibility": "hr"},
        "file", "Salary bands.docx", docx_bytes(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "/documents/manage/upload/")
    private = re.search(r"/documents/(\d+)/$", url)
    check("HR uploaded an HR-only DOCX", status == 200 and private is not None, url)
    status, url, html = post_multipart(hr, "/documents/manage/upload/", {
        "title": "[verify] bad", "category": "other", "visibility": "all"},
        "file", "tool.exe", b"MZ\x90\x00", "application/octet-stream", "/documents/manage/upload/")
    check("an .exe upload is rejected", "Only PDF and DOCX files can be uploaded" in html and url.endswith("/upload/"))
    g, p = (general.group(1) if general else "0"), (private.group(1) if private else "0")

    listing = employee.get("/documents/")[2]
    check("employee sees the general document only", general_title in listing and private_title not in listing)
    status, body, headers = raw_get(employee, f"/documents/{g}/download/")
    check("employee downloads the general PDF through Django (bytes intact, attachment)",
          status == 200 and body == PDF and "attachment" in headers.get("Content-Disposition", ""))
    check("employee cannot open or download the HR-only document",
          employee.get(f"/documents/{p}/")[0] == 404 and raw_get(employee, f"/documents/{p}/download/")[0] == 404)
    check("HR can download the HR-only document", raw_get(hr, f"/documents/{p}/download/")[0] == 200)

    admin = sign_in("admin.demo", "BLUEPORTAL_DEMO_ADMIN_PASSWORD", "/administration/")
    check("admin (no HR role) is refused tickets and documents",
          all(admin.get(path)[0] == 403 for path in ("/requests/", "/requests/manage/", f"/requests/{ticket_id}/",
                                                      "/documents/", f"/documents/{g}/download/")))

    for doc_id in (g, p):
        post_form(hr, f"/documents/manage/{doc_id}/remove/", {}, f"/documents/manage/{doc_id}/edit/")
    check("removed documents can no longer be downloaded",
          raw_get(employee, f"/documents/{g}/download/")[0] == 404 and raw_get(hr, f"/documents/{p}/download/")[0] == 404)
    check("removed documents are listed for restore", general_title in hr.get("/documents/manage/?state=deleted")[2])

    print("\n[Audit log, seen by the administrator]")
    tickets_log = admin.get("/administration/audit/?category=ticket")[2]
    for action in ("ticket.create", "ticket.assign", "ticket.status_change", "ticket.hr_response",
                   "ticket.internal_note", "ticket.employee_comment"):
        check(f"audit has {action}", action in tickets_log)
    check("audit never contains the internal note text", note not in tickets_log and reply not in tickets_log)
    docs_log = admin.get("/administration/audit/?category=document")[2]
    for action in ("document.upload", "document.download", "document.delete"):
        check(f"audit has {action}", action in docs_log)
    check("audit has the refused upload and the refused HR-only download", "Denied" in docs_log)

    for browser, name in ((employee, "employee.demo"), (hr, "hr.demo"), (admin, "admin.demo")):
        sso.sign_out(browser, name)

    passed = sum(sso.results)
    print(f"\nRESULT: {passed}/{len(sso.results)} checks passed")
    sys.exit(0 if passed == len(sso.results) else 1)


if __name__ == "__main__":
    main()
