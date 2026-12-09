import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import TestCase

from accounts.test_helpers import issue_access_token
from projects.models import ProjectMembership, ProjectRole
from projects.services import add_project_member, create_project
from tracking.models import AuditAction, AuditEvent, Bug, BugPriority, BugSeverity, BugStatus
from tracking.services import triage_bug

REPORT = {
    "title": "Unable to add product to cart",
    "description": "Shopping cart remains empty",
    "steps_to_reproduce": "Open product page and click Add to Cart",
    "expected_result": "Product appears in cart",
    "actual_result": "Cart remains empty",
}


class TriageBugApiTests(TestCase):
    """ECOM: ahmed (LEAD), bilal and zain (DEVELOPER, zain inactive), sara (QA).
    PRIVATE: hamza (LEAD) and nida (DEVELOPER)."""

    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.ahmed, cls.bilal, cls.zain, cls.sara, cls.hamza, cls.nida = (
            users.create_user(username=name) for name in ("ahmed", "bilal", "zain", "sara", "hamza", "nida")
        )
        cls.project = create_project(creator=cls.ahmed, name="E-commerce", key="ECOM", description="").project
        add_project_member(project=cls.project, user=cls.bilal, role=ProjectRole.DEVELOPER)
        add_project_member(project=cls.project, user=cls.sara, role=ProjectRole.QA)
        ProjectMembership.objects.create(
            project=cls.project, user=cls.zain, role=ProjectRole.DEVELOPER, is_active=False,
        )
        other_project = create_project(creator=cls.hamza, name="Private project", key="PRIVATE", description="").project
        add_project_member(project=other_project, user=cls.nida, role=ProjectRole.DEVELOPER)

        cls.new_bug = Bug.objects.create(project=cls.project, reporter=cls.sara, **REPORT)
        cls.triaged_bug = Bug.objects.create(
            project=cls.project,
            reporter=cls.sara,
            **REPORT,
            status=BugStatus.TRIAGED,
            severity=BugSeverity.LOW,
            priority=BugPriority.LOW,
            assignee=cls.bilal,
        )
        cls.private_bug = Bug.objects.create(project=other_project, reporter=cls.hamza, **REPORT)

    def triage(self, actor, bug, payload, *, project=None):
        headers = {"Authorization": f"Bearer {issue_access_token(actor)}"} if actor else {}
        project_id = project.pk if project else bug.project_id
        return self.client.post(
            f"/api/projects/{project_id}/bugs/{bug.pk}/triage/",
            json.dumps(payload),
            content_type="application/json",
            headers=headers,
        )

    def valid_payload(self, **overrides):
        return {"severity": "CRITICAL", "priority": "URGENT", "assignee_id": self.bilal.pk, **overrides}

    def test_lead_triages_a_new_bug(self):
        response = self.triage(self.ahmed, self.new_bug, self.valid_payload())
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(
            (body["status"], body["severity"], body["priority"], body["assignee_id"], body["assignee_username"]),
            ("TRIAGED", "CRITICAL", "URGENT", self.bilal.pk, "bilal"),
        )

        self.new_bug.refresh_from_db()
        self.assertEqual(self.new_bug.status, BugStatus.TRIAGED)
        self.assertEqual(self.new_bug.assignee, self.bilal)
        event = AuditEvent.objects.get(bug=self.new_bug, action=AuditAction.BUG_TRIAGED)
        self.assertEqual(event.actor, self.ahmed)
        self.assertEqual(event.previous_values, {
            "status": "NEW", "severity": None, "priority": None, "assignee_id": None,
        })
        self.assertEqual(event.new_values, {
            "status": "TRIAGED", "severity": "CRITICAL", "priority": "URGENT", "assignee_id": self.bilal.pk,
        })

    def test_only_an_active_lead_can_triage(self):
        for actor in (self.bilal, self.sara):
            with self.subTest(actor=actor.username):
                response = self.triage(actor, self.new_bug, self.valid_payload())
                self.assertEqual(response.status_code, 403)
                # Role is checked before the body, so an invalid body still gets 403.
                self.assertEqual(self.triage(actor, self.new_bug, {}).status_code, 403)

        self.assertEqual(self.triage(self.hamza, self.new_bug, self.valid_payload()).status_code, 404)
        self.assertEqual(self.triage(None, self.new_bug, self.valid_payload()).status_code, 401)
        self.new_bug.refresh_from_db()
        self.assertEqual(self.new_bug.status, BugStatus.NEW)

    def test_bug_must_belong_to_this_project(self):
        response = self.triage(self.ahmed, self.private_bug, self.valid_payload(), project=self.project)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["message"], "Bug not found.")

    def test_only_a_new_bug_can_be_triaged(self):
        response = self.triage(self.ahmed, self.triaged_bug, self.valid_payload())
        self.assertEqual(response.status_code, 409)
        self.triaged_bug.refresh_from_db()
        self.assertEqual(self.triaged_bug.severity, BugSeverity.LOW)

    def test_severity_priority_and_assignee_id_are_validated(self):
        cases = (
            ({"severity": "EXTREME"}, {"severity"}),
            ({"priority": "SOON"}, {"priority"}),
            ({"assignee_id": str(self.bilal.pk)}, {"assignee_id"}),
            ({"status": "CLOSED"}, {"status"}),
        )
        for overrides, fields in cases:
            with self.subTest(overrides=overrides):
                response = self.triage(self.ahmed, self.new_bug, self.valid_payload(**overrides))
                self.assertEqual(response.status_code, 400)
                self.assertEqual(set(response.json()["error"]["details"]["fields"]), fields)

        missing = self.triage(self.ahmed, self.new_bug, {"severity": "HIGH"})
        self.assertEqual(set(missing.json()["error"]["details"]["fields"]), {"priority", "assignee_id"})

    def test_assignee_must_be_an_active_developer_of_this_project(self):
        for name, user_id in (
            ("QA member", self.sara.pk),
            ("lead", self.ahmed.pk),
            ("inactive developer", self.zain.pk),
            ("developer of another project", self.nida.pk),
            ("unknown user", self.nida.pk + 1000),
        ):
            with self.subTest(name):
                response = self.triage(self.ahmed, self.new_bug, self.valid_payload(assignee_id=user_id))
                self.assertEqual(response.status_code, 400)
                self.assertEqual(set(response.json()["error"]["details"]["fields"]), {"assignee_id"})

        self.new_bug.refresh_from_db()
        self.assertEqual(self.new_bug.status, BugStatus.NEW)

    def test_triage_is_not_saved_without_its_audit_event(self):
        with patch.object(AuditEvent.objects, "create", side_effect=IntegrityError("audit failed")):
            with self.assertRaises(IntegrityError):
                triage_bug(
                    lead=self.ahmed, project_id=self.project.pk, bug_id=self.new_bug.pk,
                    severity="CRITICAL", priority="URGENT", assignee_id=self.bilal.pk,
                )
        self.new_bug.refresh_from_db()
        self.assertEqual(self.new_bug.status, BugStatus.NEW)
