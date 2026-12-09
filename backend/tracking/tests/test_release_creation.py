from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connections, transaction
from django.db.models.deletion import ProtectedError
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone

from accounts.test_helpers import issue_access_token
from projects.models import ProjectMembership, ProjectRole
from projects.services import add_project_member, create_project
from tracking.models import AuditAction, AuditEvent, Bug, Release, ReleaseStatus


RELEASE_PAYLOAD = {"version": "1.1.0", "description": "Shopping cart and login fixes"}


def authorization_headers(actor):
    return {"Authorization": f"Bearer {issue_access_token(actor)}"} if actor else {}


class CreateReleaseApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.lead, cls.developer, cls.qa, cls.inactive_lead, cls.outsider = (
            users.create_user(username=name)
            for name in ("lead", "developer", "qa", "inactive_lead", "outsider")
        )
        cls.project = create_project(creator=cls.lead, name="E-commerce", key="ECOM", description="").project
        cls.other_project = create_project(
            creator=cls.outsider, name="Private project", key="PRIVATE", description="",
        ).project
        add_project_member(project=cls.project, user=cls.developer, role=ProjectRole.DEVELOPER)
        add_project_member(project=cls.project, user=cls.qa, role=ProjectRole.QA)
        ProjectMembership.objects.create(
            project=cls.project, user=cls.inactive_lead, role=ProjectRole.LEAD, is_active=False,
        )

    def submit(self, actor, payload=RELEASE_PAYLOAD, *, project=None):
        project = self.project if project is None else project
        return self.client.post(
            f"/api/projects/{project.pk}/releases/",
            payload,
            content_type="application/json",
            headers=authorization_headers(actor),
        )

    def test_lead_creates_a_planned_release_and_audit_event(self):
        response = self.submit(self.lead, {
            **RELEASE_PAYLOAD, "description": f"  {RELEASE_PAYLOAD['description']}  ",
        })
        self.assertEqual(response.status_code, 201, response.content)
        release = Release.objects.get(project=self.project)
        self.assertEqual(response.json(), {
            "id": release.pk,
            "project_id": self.project.pk,
            "version": "1.1.0",
            "status": ReleaseStatus.PLANNED,
            "created_by_id": self.lead.pk,
            "released_at": None,
        })
        self.assertEqual(release.description, RELEASE_PAYLOAD["description"])
        self.assertIsNone(release.released_by_id)
        event = AuditEvent.objects.get(release=release, action=AuditAction.RELEASE_CREATED)
        self.assertEqual((event.project_id, event.actor_id), (self.project.pk, self.lead.pk))
        self.assertIsNone(event.bug_id)
        self.assertEqual(event.new_values["version"], release.version)
        self.assertEqual(event.new_values["status"], ReleaseStatus.PLANNED)

    def test_requires_a_bearer_token_and_an_active_lead(self):
        for actor, expected in (
            (None, 401),
            (self.developer, 403),
            (self.qa, 403),
            (self.inactive_lead, 404),
            (self.outsider, 404),
        ):
            with self.subTest(actor=actor, expected=expected):
                response = self.submit(actor, {})
                self.assertEqual(response.status_code, expected, response.content)
        self.assertFalse(Release.objects.exists())
        self.assertFalse(AuditEvent.objects.filter(action=AuditAction.RELEASE_CREATED).exists())

    def test_duplicate_version_is_rejected_only_in_the_same_project(self):
        self.assertEqual(self.submit(self.lead).status_code, 201)
        duplicate = self.submit(self.lead)
        self.assertEqual(duplicate.status_code, 409, duplicate.content)

        other = self.submit(self.outsider, project=self.other_project)
        self.assertEqual(other.status_code, 201, other.content)
        self.assertEqual(other.json()["project_id"], self.other_project.pk)
        self.assertEqual(Release.objects.filter(version="1.1.0").count(), 2)
        self.assertEqual(AuditEvent.objects.filter(action=AuditAction.RELEASE_CREATED).count(), 2)

    def test_version_uses_three_ascii_components_without_leading_zeroes(self):
        self.assertEqual(self.submit(self.lead, {}).status_code, 400)
        invalid_versions = (
            None, "", "1.0", "1.2.3.4", "01.2.3", "1.02.3", "1.2.03",
            "1.2.3-rc.1", "１.２.３", "1" * 47 + ".0.0",
        )
        for invalid in invalid_versions:
            with self.subTest(version=invalid):
                response = self.submit(self.lead, {**RELEASE_PAYLOAD, "version": invalid})
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn("version", response.json()["error"]["details"]["fields"])
        self.assertFalse(Release.objects.exists())

        response = self.submit(self.lead, {"version": " 0.10.0 "})
        self.assertEqual(response.status_code, 201, response.content)
        release = Release.objects.get()
        self.assertEqual((release.version, release.description), ("0.10.0", ""))

    def test_invalid_description_and_server_controlled_fields_are_rejected(self):
        for invalid in (9, None, "x" * 10_001):
            with self.subTest(description_length=len(invalid) if isinstance(invalid, str) else invalid):
                response = self.submit(self.lead, {**RELEASE_PAYLOAD, "description": invalid})
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn("description", response.json()["error"]["details"]["fields"])
        controlled = {
            "status": ReleaseStatus.RELEASED,
            "created_by_id": self.qa.pk,
            "released_by_id": self.qa.pk,
            "released_at": timezone.now().isoformat(),
        }
        response = self.submit(self.lead, {**RELEASE_PAYLOAD, **controlled})
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(set(response.json()["error"]["details"]["fields"]), set(controlled))
        self.assertFalse(Release.objects.exists())
        self.assertFalse(AuditEvent.objects.filter(action=AuditAction.RELEASE_CREATED).exists())

    def test_audit_failure_rolls_back_release_creation(self):
        with patch.object(AuditEvent.objects, "create", side_effect=IntegrityError("audit failed")):
            with self.assertRaisesMessage(IntegrityError, "audit failed"):
                self.submit(self.lead)
        self.assertFalse(Release.objects.exists())
        self.assertFalse(AuditEvent.objects.filter(action=AuditAction.RELEASE_CREATED).exists())


class ReleaseModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.lead = get_user_model().objects.create_user(username="release_model_lead")
        cls.project = create_project(creator=cls.lead, name="E-commerce", key="ECOM", description="").project
        cls.release = Release.objects.create(project=cls.project, version="1.1.0", created_by=cls.lead)

    def test_database_rejects_duplicate_project_version(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Release.objects.create(project=self.project, created_by=self.lead, version=self.release.version)

    def test_database_requires_status_to_match_approval_metadata(self):
        released_at = timezone.now()
        for status, released_by, timestamp in (
            (ReleaseStatus.PLANNED, self.lead, None),
            (ReleaseStatus.PLANNED, None, released_at),
            (ReleaseStatus.RELEASED, None, None),
            (ReleaseStatus.RELEASED, self.lead, None),
            (ReleaseStatus.RELEASED, None, released_at),
            ("READY", self.lead, released_at),
        ):
            with self.subTest(status=status, released_by=released_by, timestamp=timestamp):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Release.objects.filter(pk=self.release.pk).update(
                        status=status, released_by=released_by, released_at=timestamp,
                    )

        Release.objects.filter(pk=self.release.pk).update(
            status=ReleaseStatus.RELEASED, released_by=self.lead, released_at=released_at,
        )
        self.release.refresh_from_db()
        self.assertEqual(self.release.status, ReleaseStatus.RELEASED)
        self.assertEqual(self.release.released_by, self.lead)
        self.assertEqual(self.release.released_at, released_at)

    def test_existing_bug_can_remain_unscheduled_and_assigned_bug_protects_release(self):
        bug = Bug.objects.create(
            project=self.project,
            reporter=self.lead,
            title="Cart does not update",
            description="New products remain hidden.",
            steps_to_reproduce="Add a new product to the cart.",
            expected_result="Cart shows the product.",
            actual_result="Cart stays unchanged.",
        )
        self.assertIsNone(bug.target_release_id)
        bug.target_release = self.release
        bug.save(update_fields=["target_release"])
        self.assertEqual(self.release.bugs.get(), bug)
        with self.assertRaises(ProtectedError):
            self.release.delete()

    def test_release_referenced_by_audit_history_is_protected(self):
        AuditEvent.objects.create(
            project=self.project, actor=self.lead, action=AuditAction.RELEASE_CREATED, release=self.release,
        )
        with self.assertRaises(ProtectedError):
            self.release.delete()


class ConcurrentReleaseCreationTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_two_leads_creating_the_same_version_create_one_release_and_audit_event(self):
        users = get_user_model().objects
        lead = users.create_user(username="lead")
        other_lead = users.create_user(username="other_lead")
        project = create_project(creator=lead, name="E-commerce", key="ECOM", description="").project
        add_project_member(project=project, user=other_lead, role=ProjectRole.LEAD)
        path = f"/api/projects/{project.pk}/releases/"
        start_together = Barrier(2)

        def submit(headers):
            try:
                start_together.wait(timeout=10)
                return Client().post(path, RELEASE_PAYLOAD, content_type="application/json", headers=headers)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = [pool.submit(submit, authorization_headers(actor)) for actor in (lead, other_lead)]
            responses = [attempt.result(timeout=15) for attempt in attempts]

        self.assertEqual(sorted(response.status_code for response in responses), [201, 409])
        winner = next(response.json() for response in responses if response.status_code == 201)
        release = Release.objects.get(project=project, version=RELEASE_PAYLOAD["version"])
        self.assertEqual(release.created_by_id, winner["created_by_id"])
        self.assertEqual(
            AuditEvent.objects.get(release=release, action=AuditAction.RELEASE_CREATED).actor_id,
            release.created_by_id,
        )
