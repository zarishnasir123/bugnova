import json

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from accounts.test_helpers import issue_access_token
from projects.models import ProjectMembership, ProjectRole
from projects.services import add_project_member, create_project
from tracking.models import AuditAction, AuditEvent, Bug, BugPriority, BugSeverity, BugStatus

REPORT = {
    "title": "Login API returns error",
    "description": "Login fails for valid users",
    "steps_to_reproduce": "Send valid credentials to the login API",
    "expected_result": "200 with tokens",
    "actual_result": "500 error",
}


class ReassignBugApiTests(TestCase):
    """ECOM: ahmed (LEAD), bilal and zain (DEVELOPER), omar (inactive DEVELOPER), sara (QA).
    PRIVATE: hamza (LEAD) and nida (DEVELOPER)."""

    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.ahmed, cls.bilal, cls.zain, cls.omar, cls.sara, cls.hamza, cls.nida = (
            users.create_user(username=name)
            for name in ("ahmed", "bilal", "zain", "omar", "sara", "hamza", "nida")
        )
        cls.project = create_project(creator=cls.ahmed, name="E-commerce", key="ECOM", description="").project
        for user, role in ((cls.bilal, ProjectRole.DEVELOPER), (cls.zain, ProjectRole.DEVELOPER),
                           (cls.sara, ProjectRole.QA)):
            add_project_member(project=cls.project, user=user, role=role)
        ProjectMembership.objects.create(
            project=cls.project, user=cls.omar, role=ProjectRole.DEVELOPER, is_active=False,
        )
        other_project = create_project(creator=cls.hamza, name="Private project", key="PRIVATE", description="").project
        add_project_member(project=other_project, user=cls.nida, role=ProjectRole.DEVELOPER)

        cls.triaged_bug = cls.make_bug(BugStatus.TRIAGED)
        cls.in_progress_bug = cls.make_bug(BugStatus.IN_PROGRESS)
        cls.private_bug = Bug.objects.create(project=other_project, reporter=cls.hamza, **REPORT)

    @classmethod
    def make_bug(cls, status):
        if status == BugStatus.NEW:
            return Bug.objects.create(project=cls.project, reporter=cls.sara, **REPORT)
        workflow = {}
        now = timezone.now()
        if status in (BugStatus.READY_FOR_QA, BugStatus.CLOSED):
            workflow.update(
                started_at=now, fix_attempt=1, fix_submitted_by=cls.bilal, fix_submitted_at=now,
                fix_summary="Fixed the login handler.", verification_instructions="Log in again.",
            )
        if status == BugStatus.CLOSED:
            workflow.update(
                verified_by=cls.sara, verified_at=now, verified_attempt=1,
                verification_notes="Login succeeded.",
            )
        return Bug.objects.create(
            project=cls.project,
            reporter=cls.sara,
            **workflow,
            **REPORT,
            status=status,
            severity=BugSeverity.HIGH,
            priority=BugPriority.HIGH,
            assignee=cls.bilal,
        )

    def reassign(self, actor, bug, payload, *, project=None):
        headers = {"Authorization": f"Bearer {issue_access_token(actor)}"} if actor else {}
        project_id = project.pk if project else bug.project_id
        return self.client.patch(
            f"/api/projects/{project_id}/bugs/{bug.pk}/assignment/",
            json.dumps(payload),
            content_type="application/json",
            headers=headers,
        )

    def test_lead_reassigns_a_triaged_bug(self):
        response = self.reassign(self.ahmed, self.triaged_bug, {
            "assignee_id": self.zain.pk, "reason": "Bilal is unavailable",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            (response.json()["assignee_username"], response.json()["status"]), ("zain", "TRIAGED"),
        )

        self.triaged_bug.refresh_from_db()
        self.assertEqual(self.triaged_bug.assignee, self.zain)
        event = AuditEvent.objects.get(bug=self.triaged_bug, action=AuditAction.BUG_REASSIGNED)
        self.assertEqual(event.actor, self.ahmed)
        self.assertEqual(event.previous_values, {"assignee_id": self.bilal.pk, "status": "TRIAGED"})
        self.assertEqual(event.new_values, {"assignee_id": self.zain.pk, "status": "TRIAGED"})
        self.assertEqual(event.reason, "Bilal is unavailable")

    def test_work_in_progress_goes_back_to_triaged(self):
        response = self.reassign(self.ahmed, self.in_progress_bug, {"assignee_id": self.zain.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "TRIAGED")
        event = AuditEvent.objects.get(bug=self.in_progress_bug, action=AuditAction.BUG_REASSIGNED)
        self.assertEqual(event.previous_values["status"], "IN_PROGRESS")
        self.assertEqual(event.reason, "")

    def test_other_statuses_cannot_be_reassigned(self):
        for status in (BugStatus.NEW, BugStatus.READY_FOR_QA, BugStatus.CLOSED):
            with self.subTest(status=status):
                bug = self.make_bug(status)
                response = self.reassign(self.ahmed, bug, {"assignee_id": self.zain.pk})
                self.assertEqual(response.status_code, 409)
                bug.refresh_from_db()
                self.assertNotEqual(bug.assignee_id, self.zain.pk)

    def test_same_developer_is_a_conflict(self):
        response = self.reassign(self.ahmed, self.triaged_bug, {"assignee_id": self.bilal.pk})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["message"], "The bug is already assigned to this developer.")

    def test_only_an_active_lead_can_reassign(self):
        for actor in (self.bilal, self.sara):
            with self.subTest(actor=actor.username):
                self.assertEqual(self.reassign(actor, self.triaged_bug, {"assignee_id": self.zain.pk}).status_code, 403)
                self.assertEqual(self.reassign(actor, self.triaged_bug, {}).status_code, 403)

        self.assertEqual(self.reassign(self.hamza, self.triaged_bug, {"assignee_id": self.zain.pk}).status_code, 404)
        self.assertEqual(self.reassign(None, self.triaged_bug, {"assignee_id": self.zain.pk}).status_code, 401)
        self.triaged_bug.refresh_from_db()
        self.assertEqual(self.triaged_bug.assignee, self.bilal)

    def test_new_assignee_must_be_an_active_developer_of_this_project(self):
        for name, user_id in (
            ("QA member", self.sara.pk),
            ("inactive developer", self.omar.pk),
            ("developer of another project", self.nida.pk),
            ("unknown user", self.nida.pk + 1000),
        ):
            with self.subTest(name):
                response = self.reassign(self.ahmed, self.triaged_bug, {"assignee_id": user_id})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(set(response.json()["error"]["details"]["fields"]), {"assignee_id"})

    def test_body_is_validated(self):
        for payload, fields in (
            ({}, {"assignee_id"}),
            ({"assignee_id": self.zain.pk, "reason": 5}, {"reason"}),
            ({"assignee_id": self.zain.pk, "status": "NEW"}, {"status"}),
        ):
            with self.subTest(payload=payload):
                response = self.reassign(self.ahmed, self.triaged_bug, payload)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(set(response.json()["error"]["details"]["fields"]), fields)

    def test_bug_of_another_project_is_not_found(self):
        response = self.reassign(self.ahmed, self.private_bug, {"assignee_id": self.zain.pk}, project=self.project)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["message"], "Bug not found.")
