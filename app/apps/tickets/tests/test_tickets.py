"""HR ticketing: submission, ownership, HR management, internal notes, history, audit."""

from django.test import RequestFactory

from apps.accounts.roles import Role
from apps.accounts.services import create_portal_user
from apps.audit.models import AuditEvent
from apps.core.testing import SecureClient
from apps.hr.tests.base import HRTestCase, sign_in
from apps.tickets import services
from apps.tickets.models import Ticket, TicketComment, TicketEvent


class TicketTestCase(HRTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.georgi = create_portal_user("emp.georgi", [Role.EMPLOYEE], emp_no=10001, first_name="Georgi", last_name="Facello")
        cls.bezalel = create_portal_user("emp.bezalel", [Role.EMPLOYEE], emp_no=10002, first_name="Bezalel", last_name="Simmel")
        cls.hr = create_portal_user("hr.sumant", [Role.EMPLOYEE, Role.HR], emp_no=10009, first_name="Sumant", last_name="Peac")
        cls.hr2 = create_portal_user("hr.tzvetan", [Role.EMPLOYEE, Role.HR], emp_no=10007, first_name="Tzvetan", last_name="Zielinski")
        cls.admin = create_portal_user("admin.parto", [Role.ADMIN], emp_no=10003)
        cls.admin_hr = create_portal_user("adminhr.chirstian", [Role.ADMIN, Role.HR], emp_no=10004)

    def client_for(self, user):
        client = SecureClient()
        sign_in(client, user)
        return client

    def make_ticket(self, user, subject="Payslip question", category="payroll"):
        request = RequestFactory().post("/")
        request.user = user
        return services.create_ticket(request, category=category, subject=subject,
                                      description="Please explain the deduction on my payslip.")

    def as_request(self, user):
        request = RequestFactory().post("/")
        request.user = user
        return request


class EmployeeTicketTests(TicketTestCase):
    def test_employee_submits_a_ticket(self):
        client = self.client_for(self.georgi)
        response = client.post("/requests/new/", {"category": "leave", "subject": "Parental leave dates",
                                                  "description": "I would like to plan my leave."})
        ticket = Ticket.objects.get(subject="Parental leave dates")
        self.assertRedirects(response, f"/requests/{ticket.pk}/", fetch_redirect_response=False)
        self.assertEqual(ticket.requester, self.georgi)
        self.assertEqual(ticket.requester_emp_no, 10001)
        self.assertEqual(ticket.status, Ticket.Status.OPEN)
        self.assertEqual(ticket.priority, Ticket.Priority.NORMAL)
        self.assertIsNone(ticket.assignee)
        self.assertEqual(list(ticket.events.values_list("kind", flat=True)), ["created"])
        event = AuditEvent.objects.get(action="ticket.create")
        self.assertEqual((event.actor_username, event.target, event.target_emp_no),
                         ("emp.georgi", ticket.reference, 10001))
        page = client.get(f"/requests/{ticket.pk}/")
        self.assertContains(page, "Parental leave dates")
        self.assertContains(page, "Open")

    def test_invalid_submission_is_rejected(self):
        client = self.client_for(self.georgi)
        response = client.post("/requests/new/", {"category": "bribery", "subject": "", "description": "x"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "form-error")
        self.assertFalse(Ticket.objects.exists())

    def test_employee_sees_only_own_tickets(self):
        own = self.make_ticket(self.georgi, "Georgi's question")
        self.make_ticket(self.bezalel, "Bezalel's private matter")
        response = self.client_for(self.georgi).get("/requests/")
        self.assertContains(response, "Georgi&#x27;s question")
        self.assertNotContains(response, "private matter")
        self.assertContains(response, own.reference)

    def test_employee_cannot_open_another_employees_ticket(self):
        other = self.make_ticket(self.bezalel, "Bezalel's private matter")
        client = self.client_for(self.georgi)
        response = client.get(f"/requests/{other.pk}/")
        self.assertEqual(response.status_code, 404)  # existence not revealed
        self.assertNotContains(response, "private matter", status_code=404)
        denied = AuditEvent.objects.get(action="ticket.view", outcome="denied")
        self.assertEqual((denied.actor_username, denied.target), ("emp.georgi", other.reference))
        self.assertEqual(client.post(f"/requests/{other.pk}/comment/", {"body": "hi"}).status_code, 404)
        self.assertFalse(TicketComment.objects.filter(ticket=other).exists())

    def test_employee_cannot_change_status_or_assign(self):
        ticket = self.make_ticket(self.georgi)
        client = self.client_for(self.georgi)
        response = client.post(f"/requests/{ticket.pk}/update/",
                               {"status": "resolved", "priority": "urgent", "assignee": str(self.georgi.pk)})
        self.assertEqual(response.status_code, 403)
        ticket.refresh_from_db()
        self.assertEqual((ticket.status, ticket.priority, ticket.assignee), ("open", "normal", None))
        self.assertEqual(client.get("/requests/manage/").status_code, 403)
        page = client.get(f"/requests/{ticket.pk}/")
        self.assertNotContains(page, "data-hr-controls")
        with self.assertRaises(Exception):
            services.update_ticket(self.as_request(self.georgi), ticket, status="resolved")

    def test_employee_cannot_add_internal_notes(self):
        ticket = self.make_ticket(self.georgi)
        response = self.client_for(self.georgi).post(f"/requests/{ticket.pk}/comment/",
                                                     {"body": "sneaky", "internal": "on"})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(TicketComment.objects.exists())

    def test_employee_follow_up_comment_and_resolved_lock(self):
        ticket = self.make_ticket(self.georgi)
        client = self.client_for(self.georgi)
        client.post(f"/requests/{ticket.pk}/comment/", {"body": "Any update?"})
        comment = TicketComment.objects.get()
        self.assertFalse(comment.is_internal)
        self.assertTrue(ticket.events.filter(kind="employee_comment").exists())
        self.assertTrue(AuditEvent.objects.filter(action="ticket.employee_comment").exists())
        services.update_ticket(self.as_request(self.hr), ticket, status="resolved")
        client.post(f"/requests/{ticket.pk}/comment/", {"body": "One more thing"})
        self.assertEqual(TicketComment.objects.count(), 1)  # resolved: no more employee comments


class HRTicketTests(TicketTestCase):
    def test_hr_sees_all_tickets_and_filters(self):
        a = self.make_ticket(self.georgi, "Payslip question", "payroll")
        b = self.make_ticket(self.bezalel, "Benefits enrolment", "benefits")
        services.update_ticket(self.as_request(self.hr), b, priority="urgent", assignee=self.hr, change_assignee=True)
        client = self.client_for(self.hr)

        def listed(**params):
            return {t.pk for t in client.get("/requests/manage/", params).context["tickets"]}

        self.assertEqual(listed(), {a.pk, b.pk})
        self.assertEqual(listed(category="benefits"), {b.pk})
        self.assertEqual(listed(priority="urgent"), {b.pk})
        self.assertEqual(listed(assignee="me"), {b.pk})
        self.assertEqual(listed(assignee="none"), {a.pk})
        self.assertEqual(listed(q="Facello"), {a.pk})
        self.assertEqual(listed(q=b.reference), {b.pk})
        services.update_ticket(self.as_request(self.hr), a, status="resolved")
        self.assertEqual(listed(), {b.pk})                      # default: active only
        self.assertEqual(listed(status="resolved"), {a.pk})
        self.assertEqual(listed(status=""), {a.pk, b.pk})       # all statuses
        self.assertEqual(client.get(f"/requests/{a.pk}/").status_code, 200)

    def test_hr_assigns_changes_status_and_priority(self):
        ticket = self.make_ticket(self.georgi)
        client = self.client_for(self.hr)
        response = client.post(f"/requests/{ticket.pk}/update/",
                               {"status": "in_progress", "priority": "high", "assignee": str(self.hr2.pk)})
        self.assertRedirects(response, f"/requests/{ticket.pk}/", fetch_redirect_response=False)
        ticket.refresh_from_db()
        self.assertEqual((ticket.status, ticket.priority, ticket.assignee), ("in_progress", "high", self.hr2))
        for action in ("ticket.status_change", "ticket.priority_change", "ticket.assign"):
            self.assertTrue(AuditEvent.objects.filter(action=action, actor_username="hr.sumant").exists(), action)
        client.post(f"/requests/{ticket.pk}/update/",
                    {"status": "resolved", "priority": "high", "assignee": str(self.hr2.pk)})
        ticket.refresh_from_db()
        self.assertIsNotNone(ticket.resolved_at)

    def test_tickets_can_only_be_assigned_to_hr_staff(self):
        ticket = self.make_ticket(self.georgi)
        self.client_for(self.hr).post(f"/requests/{ticket.pk}/update/",
                                      {"status": "open", "priority": "normal", "assignee": str(self.bezalel.pk)})
        ticket.refresh_from_db()
        self.assertIsNone(ticket.assignee)
        self.assertEqual({u.username for u in services.hr_staff()}, {"hr.sumant", "hr.tzvetan", "adminhr.chirstian"})

    def test_internal_notes_are_hidden_from_the_employee(self):
        ticket = self.make_ticket(self.georgi)
        hr = self.client_for(self.hr)
        hr.post(f"/requests/{ticket.pk}/comment/", {"body": "Checked payroll: deduction is correct."})
        hr.post(f"/requests/{ticket.pk}/comment/", {"body": "CONFIDENTIAL: manager escalation", "internal": "on"})
        self.assertTrue(TicketComment.objects.filter(is_internal=True).exists())
        hr_page = hr.get(f"/requests/{ticket.pk}/")
        self.assertContains(hr_page, "CONFIDENTIAL: manager escalation")
        self.assertContains(hr_page, "data-internal-note")
        employee_page = self.client_for(self.georgi).get(f"/requests/{ticket.pk}/")
        self.assertContains(employee_page, "Checked payroll: deduction is correct.")
        self.assertNotContains(employee_page, "CONFIDENTIAL")
        self.assertNotContains(employee_page, "data-internal-note")
        self.assertNotContains(employee_page, "Internal note added")  # not in the employee's history either

    def test_priority_is_hr_triage_information(self):
        ticket = self.make_ticket(self.georgi)
        services.update_ticket(self.as_request(self.hr), ticket, priority="urgent")
        self.assertContains(self.client_for(self.hr).get(f"/requests/{ticket.pk}/"), "Urgent")
        employee_page = self.client_for(self.georgi).get(f"/requests/{ticket.pk}/")
        self.assertNotContains(employee_page, "Urgent")
        self.assertNotContains(employee_page, "Priority changed")

    def test_ticket_history_is_recorded_in_order(self):
        ticket = self.make_ticket(self.georgi)
        request = self.as_request(self.hr)
        services.update_ticket(request, ticket, assignee=self.hr, change_assignee=True)
        services.update_ticket(request, ticket, status="waiting")
        services.add_comment(request, ticket, "Please send your contract number.")
        services.add_comment(self.as_request(self.georgi), ticket, "It is 12345.")
        services.add_comment(request, ticket, "note to self", internal=True)
        services.update_ticket(request, ticket, status="resolved")
        kinds = list(ticket.events.values_list("kind", flat=True))
        self.assertEqual(kinds, ["created", "assigned", "status", "hr_response", "employee_comment",
                                 "internal_note", "status"])
        status_event = ticket.events.filter(kind="status").first()
        self.assertEqual((status_event.from_value, status_event.to_value), ("Open", "Waiting for employee"))
        self.assertEqual(status_event.actor_name, "Sumant Peac")
        self.assertNotIn("internal_note", [e.kind for e in services.history(ticket, self.georgi)])
        with self.assertRaises(RuntimeError):
            status_event.save()

    def test_audit_never_contains_message_text(self):
        ticket = self.make_ticket(self.georgi)
        services.add_comment(self.as_request(self.hr), ticket, "SECRET-TEXT-123", internal=True)
        event = AuditEvent.objects.get(action="ticket.internal_note")
        self.assertNotIn("SECRET-TEXT-123", str(event.detail))
        self.assertEqual(event.detail["length"], len("SECRET-TEXT-123"))


class RoleBoundaryTests(TicketTestCase):
    def test_admin_without_hr_has_no_ticket_access(self):
        ticket = self.make_ticket(self.georgi)
        client = self.client_for(self.admin)
        for url in ("/requests/", "/requests/new/", "/requests/manage/", f"/requests/{ticket.pk}/"):
            self.assertEqual(client.get(url).status_code, 403, url)
        self.assertEqual(client.post(f"/requests/{ticket.pk}/update/", {"status": "resolved", "priority": "low"}).status_code, 403)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, "open")

    def test_admin_with_hr_role_can_manage(self):
        ticket = self.make_ticket(self.georgi)
        client = self.client_for(self.admin_hr)
        self.assertEqual(client.get("/requests/manage/").status_code, 200)
        client.post(f"/requests/{ticket.pk}/update/", {"status": "in_progress", "priority": "normal", "assignee": ""})
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, "in_progress")

    def test_navigation_per_role(self):
        employee = self.client_for(self.georgi).get("/employees/")
        self.assertContains(employee, "My HR requests")
        self.assertContains(employee, "Document repository")
        self.assertNotContains(employee, "Ticket management")
        self.assertNotContains(employee, "Document management")
        hr = self.client_for(self.hr).get("/employees/")
        self.assertContains(hr, "Ticket management")
        self.assertContains(hr, "Document management")
        admin = self.client_for(self.admin).get("/employees/")
        for text in ("My HR requests", "Ticket management", "Document repository", "Document management"):
            self.assertNotContains(admin, text)
