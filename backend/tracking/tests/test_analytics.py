from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from projects.models import ProjectMembership, ProjectRole
from projects.services import add_project_member, create_project
from tracking.analytics import get_project_summary
from tracking.models import Bug, BugPriority, BugSeverity, BugStatus

from .test_bug_workflow import FAIL, FIX, PASS, REOPEN, REPORT, headers_for


class ProjectSummaryApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.lead, cls.developer, cls.qa, cls.outsider = (
            users.create_user(username=name) for name in ("ahmed", "bilal", "sara", "hamza")
        )
        cls.project = create_project(creator=cls.lead, name="Store", key="STORE", description="").project
        cls.other_project = create_project(
            creator=cls.outsider, name="Private", key="PRIVATE", description="",
        ).project
        add_project_member(project=cls.project, user=cls.developer, role=ProjectRole.DEVELOPER)
        add_project_member(project=cls.project, user=cls.qa, role=ProjectRole.QA)
        Bug.objects.create(project=cls.other_project, reporter=cls.outsider, **REPORT)

    def summary(self, actor, *, project_id=None):
        project_id = self.project.pk if project_id is None else project_id
        return self.client.get(f"/api/projects/{project_id}/analytics/summary/", headers=headers_for(actor))

    def test_empty_project_reports_zero_for_every_category(self):
        response = self.summary(self.lead)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {
            "project_id": self.project.pk,
            "summary": {"total_bugs": 0, "open_bugs": 0, "closed_bugs": 0, "awaiting_qa": 0},
            "status_counts": {"NEW": 0, "TRIAGED": 0, "IN_PROGRESS": 0, "READY_FOR_QA": 0, "CLOSED": 0},
            "open_severity_counts": {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0, "UNTRIAGED": 0},
        })

    def test_summary_counts_open_severity_and_excludes_other_project(self):
        groups = (
            (BugStatus.NEW, "", 4),
            (BugStatus.TRIAGED, BugSeverity.CRITICAL, 3),
            (BugStatus.IN_PROGRESS, BugSeverity.HIGH, 4),
            (BugStatus.IN_PROGRESS, BugSeverity.LOW, 2),
            (BugStatus.READY_FOR_QA, BugSeverity.MEDIUM, 5),
            (BugStatus.CLOSED, BugSeverity.CRITICAL, 30),
        )
        now = timezone.now()
        bugs = []
        for status, severity, size in groups:
            fields = {**REPORT, "status": status, "severity": severity}
            if status != BugStatus.NEW:
                fields.update(assignee=self.developer, priority=BugPriority.HIGH)
            if status in (BugStatus.READY_FOR_QA, BugStatus.CLOSED):
                fields.update(FIX, fix_attempt=1, fix_submitted_by=self.developer, fix_submitted_at=now)
            if status == BugStatus.CLOSED:
                fields.update(verified_by=self.qa, verified_at=now, verified_attempt=1, verification_notes=PASS["notes"])
            bugs.extend(Bug(project=self.project, reporter=self.qa, **fields) for _ in range(size))
        Bug.objects.bulk_create(bugs)

        response = self.summary(self.qa)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {
            "project_id": self.project.pk,
            "summary": {"total_bugs": 48, "open_bugs": 18, "closed_bugs": 30, "awaiting_qa": 5},
            "status_counts": {"NEW": 4, "TRIAGED": 3, "IN_PROGRESS": 6, "READY_FOR_QA": 5, "CLOSED": 30},
            "open_severity_counts": {"CRITICAL": 3, "HIGH": 4, "MEDIUM": 5, "LOW": 2, "UNTRIAGED": 4},
        })

    def test_requires_an_active_project_membership_and_bearer_token(self):
        for actor in (self.lead, self.developer, self.qa):
            with self.subTest(role=actor.username):
                self.assertEqual(self.summary(actor).status_code, 200)

        self.assertEqual(self.summary(None).status_code, 401)
        self.assertEqual(self.summary(self.outsider).status_code, 404)
        self.assertEqual(self.summary(self.lead, project_id=self.other_project.pk).status_code, 404)
        self.assertEqual(self.summary(self.lead, project_id=0).status_code, 404)

        ProjectMembership.objects.filter(project=self.project, user=self.qa).update(is_active=False)
        self.assertEqual(self.summary(self.qa).status_code, 404)

    def test_aggregation_uses_one_query_at_both_dataset_sizes(self):
        with self.assertNumQueries(1):
            empty = get_project_summary(self.project.pk)
        self.assertEqual(empty["summary"]["total_bugs"], 0)

        Bug.objects.bulk_create(
            (Bug(project=self.project, reporter=self.qa, **REPORT) for _ in range(1_500)),
            batch_size=500,
        )

        with self.assertNumQueries(1):
            full = get_project_summary(self.project.pk)

        self.assertEqual(full["summary"], {
            "total_bugs": 1_500, "open_bugs": 1_500, "closed_bugs": 0, "awaiting_qa": 0,
        })
        self.assertEqual(full["status_counts"]["NEW"], 1_500)
        self.assertEqual(full["open_severity_counts"]["UNTRIAGED"], 1_500)

    def test_summary_reflects_workflow_changes_on_the_next_request(self):
        project_path = f"/api/projects/{self.project.pk}/"
        reported = self.client.post(
            f"{project_path}bugs/", REPORT, content_type="application/json", headers=headers_for(self.qa),
        )
        self.assertEqual(reported.status_code, 201, reported.content)
        bug_path = f"{project_path}bugs/{reported.json()['id']}/"
        self.assertEqual(self.summary(self.lead).json()["summary"], {
            "total_bugs": 1, "open_bugs": 1, "closed_bugs": 0, "awaiting_qa": 0,
        })

        workflow = (
            ("triage", self.lead, {"severity": "HIGH", "priority": "HIGH", "assignee_id": self.developer.pk}, 1, 0, 0),
            ("start", self.developer, None, 1, 0, 0),
            ("submit-fix", self.developer, FIX, 1, 0, 1),
            ("verify", self.qa, FAIL, 1, 0, 0),
            ("submit-fix", self.developer, FIX, 1, 0, 1),
            ("verify", self.qa, {**PASS, "fix_attempt": 2}, 0, 1, 0),
            ("reopen", self.qa, REOPEN, 1, 0, 0),
        )
        for action, actor, payload, open_bugs, closed_bugs, awaiting_qa in workflow:
            with self.subTest(action=action, payload=payload):
                response = self.client.post(
                    f"{bug_path}{action}/", payload, content_type="application/json", headers=headers_for(actor),
                )
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(self.summary(self.lead).json()["summary"], {
                    "total_bugs": 1, "open_bugs": open_bugs, "closed_bugs": closed_bugs, "awaiting_qa": awaiting_qa,
                })
