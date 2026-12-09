import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import TestCase

from accounts.test_helpers import issue_access_token
from projects.models import ProjectMembership, ProjectRole
from projects.services import add_project_member, create_project
from tracking.models import AuditAction, AuditEvent, Bug, BugStatus
from tracking.services import report_bug

REPORT = {
    "title": "Unable to add product to cart",
    "description": "Shopping cart remains empty",
    "steps_to_reproduce": "Open product page and click Add to Cart",
    "expected_result": "Product appears in cart",
    "actual_result": "Cart remains empty",
}


class ReportBugApiTests(TestCase):
    """ECOM team: ahmed (LEAD), bilal (DEVELOPER), sara (QA). hamza leads another project."""

    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.ahmed = users.create_user(username="ahmed")
        cls.bilal = users.create_user(username="bilal")
        cls.sara = users.create_user(username="sara")
        cls.hamza = users.create_user(username="hamza")
        cls.project = create_project(creator=cls.ahmed, name="E-commerce", key="ECOM", description="").project
        add_project_member(project=cls.project, user=cls.bilal, role=ProjectRole.DEVELOPER)
        add_project_member(project=cls.project, user=cls.sara, role=ProjectRole.QA)
        create_project(creator=cls.hamza, name="Private project", key="PRIVATE", description="")
        cls.url = f"/api/projects/{cls.project.pk}/bugs/"

    def report(self, actor, payload):
        headers = {"Authorization": f"Bearer {issue_access_token(actor)}"} if actor else {}
        return self.client.post(self.url, json.dumps(payload), content_type="application/json", headers=headers)

    def test_lead_developer_and_qa_can_report(self):
        for actor in (self.ahmed, self.bilal, self.sara):
            with self.subTest(actor=actor.username):
                response = self.report(actor, REPORT)
                self.assertEqual(response.status_code, 201)
                bug = Bug.objects.get(pk=response.json()["id"])
                self.assertEqual(response.json(), {
                    "id": bug.pk,
                    "project_id": self.project.pk,
                    "title": REPORT["title"],
                    "reporter_id": actor.pk,
                    "assignee_id": None,
                    "severity": None,
                    "priority": None,
                    "status": "NEW",
                })
                self.assertEqual(bug.reporter, actor)
                self.assertEqual(bug.status, BugStatus.NEW)
                self.assertTrue(AuditEvent.objects.filter(
                    project=self.project, bug=bug, actor=actor, action=AuditAction.BUG_REPORTED,
                ).exists())

    def test_all_five_text_fields_are_required_and_cannot_be_blank(self):
        response = self.report(self.sara, {})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()["error"]["details"]["fields"]), set(REPORT))

        for field in REPORT:
            with self.subTest(field=field):
                response = self.report(self.sara, {**REPORT, field: "   "})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(set(response.json()["error"]["details"]["fields"]), {field})

        too_long = self.report(self.sara, {**REPORT, "title": "x" * 201})
        self.assertEqual(too_long.status_code, 400)
        self.assertEqual(set(too_long.json()["error"]["details"]["fields"]), {"title"})
        self.assertFalse(Bug.objects.exists())

    def test_client_cannot_set_server_controlled_fields(self):
        response = self.report(self.sara, {
            **REPORT,
            "reporter_id": self.ahmed.pk,
            "assignee_id": self.bilal.pk,
            "severity": "HIGH",
            "priority": "URGENT",
            "status": "CLOSED",
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            set(response.json()["error"]["details"]["fields"]), {"reporter_id", "assignee_id", "severity", "priority", "status"},
        )
        self.assertFalse(Bug.objects.exists())

    def test_outsiders_and_inactive_members_cannot_report(self):
        ProjectMembership.objects.filter(project=self.project, user=self.sara).update(is_active=False)
        for actor in (self.hamza, self.sara):
            with self.subTest(actor=actor.username):
                self.assertEqual(self.report(actor, REPORT).status_code, 404)
                # Membership is checked before the body, so an invalid body still gets 404.
                self.assertEqual(self.report(actor, {}).status_code, 404)

        self.assertEqual(self.report(None, REPORT).status_code, 401)
        self.assertFalse(Bug.objects.exists())

    def test_bug_is_not_saved_without_its_audit_event(self):
        with patch.object(AuditEvent.objects, "create", side_effect=IntegrityError("audit failed")):
            with self.assertRaises(IntegrityError):
                report_bug(reporter=self.sara, project=self.project, fields=dict(REPORT))
        self.assertFalse(Bug.objects.exists())
