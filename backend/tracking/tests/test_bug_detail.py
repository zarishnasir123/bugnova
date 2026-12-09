import json

from django.contrib.auth import get_user_model
from django.core.serializers.json import DjangoJSONEncoder
from django.test import TestCase

from accounts.test_helpers import issue_access_token
from projects.models import ProjectRole
from projects.services import add_project_member, create_project
from tracking.models import AuditAction, AuditEvent, Bug, BugPriority, BugSeverity, BugStatus

REPORT = {
    "title": "Unable to add product to cart",
    "description": "Shopping cart remains empty",
    "steps_to_reproduce": "Open product page and click Add to Cart",
    "expected_result": "Product appears in cart",
    "actual_result": "Cart remains empty",
}


class BugDetailTestCase(TestCase):
    """ECOM: ahmed (LEAD), bilal (DEVELOPER), sara (QA). Sara reported new_bug and triaged_bug.
    hamza leads PRIVATE, which has private_bug."""

    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.ahmed, cls.bilal, cls.sara, cls.hamza = (
            users.create_user(username=name) for name in ("ahmed", "bilal", "sara", "hamza")
        )
        cls.project = create_project(creator=cls.ahmed, name="E-commerce", key="ECOM", description="").project
        add_project_member(project=cls.project, user=cls.bilal, role=ProjectRole.DEVELOPER)
        add_project_member(project=cls.project, user=cls.sara, role=ProjectRole.QA)
        cls.other_project = create_project(
            creator=cls.hamza, name="Private project", key="PRIVATE", description="",
        ).project
        cls.new_bug = Bug.objects.create(project=cls.project, reporter=cls.sara, **REPORT)
        cls.triaged_bug = Bug.objects.create(
            project=cls.project,
            reporter=cls.sara,
            **REPORT,
            status=BugStatus.TRIAGED,
            severity=BugSeverity.HIGH,
            priority=BugPriority.URGENT,
            assignee=cls.bilal,
        )
        cls.private_bug = Bug.objects.create(project=cls.other_project, reporter=cls.hamza, **REPORT)

    def call(self, method, actor, project_id, bug_id, payload=None):
        headers = {"Authorization": f"Bearer {issue_access_token(actor)}"} if actor else {}
        return self.client.generic(
            method,
            f"/api/projects/{project_id}/bugs/{bug_id}/",
            data=json.dumps(payload) if payload is not None else "",
            content_type="application/json",
            headers=headers,
        )


class BugDetailApiTests(BugDetailTestCase):
    def test_member_gets_the_full_bug(self):
        response = self.call("GET", self.bilal, self.project.pk, self.triaged_bug.pk)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "id": self.triaged_bug.pk,
            "project_id": self.project.pk,
            **REPORT,
            "status": "TRIAGED",
            "severity": "HIGH",
            "priority": "URGENT",
            "reporter_id": self.sara.pk,
            "reporter_username": "sara",
            "assignee_id": self.bilal.pk,
            "assignee_username": "bilal",
            "started_at": None,
            "fix_summary": "",
            "verification_instructions": "",
            "fix_attempt": 0,
            "fix_submitted_by": None,
            "fix_submitted_at": None,
            "verified_by": None,
            "verified_at": None,
            "verified_attempt": None,
            "verification_notes": "",
            "target_release_id": None,
            "regression_of_id": None,
            "created_at": DjangoJSONEncoder().default(self.triaged_bug.created_at),
            "updated_at": DjangoJSONEncoder().default(self.triaged_bug.updated_at),
        })

    def test_bug_of_another_project_is_not_found(self):
        # Hamza belongs to PRIVATE, but the ECOM bug is not part of PRIVATE.
        response = self.call("GET", self.hamza, self.other_project.pk, self.new_bug.pk)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["message"], "Bug not found.")

        self.assertEqual(self.call("GET", self.sara, self.project.pk, self.private_bug.pk).status_code, 404)
        self.assertEqual(self.call("GET", self.sara, self.project.pk, self.private_bug.pk + 1000).status_code, 404)

    def test_outsiders_and_guests_cannot_read(self):
        response = self.call("GET", self.hamza, self.project.pk, self.new_bug.pk)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["message"], "Project not found.")
        self.assertEqual(self.call("GET", None, self.project.pk, self.new_bug.pk).status_code, 401)


class EditBugReportApiTests(BugDetailTestCase):
    def test_reporter_edits_a_new_report(self):
        response = self.call("PATCH", self.sara, self.project.pk, self.new_bug.pk, payload={
            "title": "  Cart stays empty after Add to Cart  ",
            "actual_result": "Cart shows 0 items",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["title"], "Cart stays empty after Add to Cart")

        self.new_bug.refresh_from_db()
        self.assertEqual(self.new_bug.actual_result, "Cart shows 0 items")
        event = AuditEvent.objects.get(bug=self.new_bug, action=AuditAction.BUG_EDITED)
        self.assertEqual(event.actor, self.sara)
        self.assertEqual(event.previous_values, {
            "title": REPORT["title"], "actual_result": REPORT["actual_result"],
        })
        self.assertEqual(event.new_values, {
            "title": "Cart stays empty after Add to Cart", "actual_result": "Cart shows 0 items",
        })

    def test_lead_can_edit_any_new_report(self):
        response = self.call("PATCH", self.ahmed, self.project.pk, self.new_bug.pk, payload={
            "description": "Cart is empty for every product",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["description"], "Cart is empty for every product")

    def test_other_members_cannot_edit(self):
        response = self.call("PATCH", self.bilal, self.project.pk, self.new_bug.pk, payload={"title": "Changed"})
        self.assertEqual(response.status_code, 403)
        self.new_bug.refresh_from_db()
        self.assertEqual(self.new_bug.title, REPORT["title"])
        self.assertFalse(AuditEvent.objects.filter(action=AuditAction.BUG_EDITED).exists())

    def test_triaged_report_cannot_be_edited(self):
        response = self.call("PATCH", self.sara, self.project.pk, self.triaged_bug.pk, payload={"title": "Changed"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["message"], "Only a NEW bug report can be edited.")
        self.triaged_bug.refresh_from_db()
        self.assertEqual(self.triaged_bug.title, REPORT["title"])

    def test_only_report_text_fields_can_change(self):
        target = (self.sara, self.project.pk, self.new_bug.pk)
        response = self.call("PATCH", *target, payload={
            "status": "CLOSED", "reporter_id": self.ahmed.pk, "assignee_id": self.bilal.pk, "severity": "HIGH",
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()["error"]["details"]["fields"]), {"status", "reporter_id", "assignee_id", "severity"})
        self.assertEqual(self.call("PATCH", *target, payload={}).status_code, 400)

        blank = self.call("PATCH", *target, payload={"title": "   "})
        self.assertEqual(blank.status_code, 400)
        self.assertEqual(set(blank.json()["error"]["details"]["fields"]), {"title"})

        self.new_bug.refresh_from_db()
        self.assertEqual((self.new_bug.status, self.new_bug.title), (BugStatus.NEW, REPORT["title"]))

    def test_unchanged_values_record_no_event(self):
        response = self.call("PATCH", self.sara, self.project.pk, self.new_bug.pk, payload={"title": REPORT["title"]})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(AuditEvent.objects.filter(action=AuditAction.BUG_EDITED).exists())

    def test_outsiders_and_other_project_bugs_get_not_found(self):
        payload = {"title": "Changed"}
        self.assertEqual(self.call("PATCH", self.hamza, self.project.pk, self.new_bug.pk, payload).status_code, 404)
        self.assertEqual(self.call("PATCH", self.sara, self.project.pk, self.private_bug.pk, payload).status_code, 404)
