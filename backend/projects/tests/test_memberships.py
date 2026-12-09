from django.contrib.auth import get_user_model
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.test import TestCase

from projects.models import Project, ProjectMembership, ProjectRole
from projects.services import ProjectConflict, add_project_member
from tracking.models import Bug, BugPriority, BugSeverity, BugStatus

from .base import ProjectApiTestCase


class AddProjectMemberServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.lead = get_user_model().objects.create_user(username="membership_lead")
        cls.member = get_user_model().objects.create_user(username="membership_member")
        cls.project = Project.objects.create(name="E-commerce", key="ECOM", created_by=cls.lead)

    def test_add_reactivates_existing_membership_in_place(self):
        membership = ProjectMembership.objects.create(
            project=self.project, user=self.member, role=ProjectRole.DEVELOPER, is_active=False,
        )
        original_joined_at = membership.joined_at
        reactivated = add_project_member(project=self.project, user=self.member, role=ProjectRole.QA)

        membership.refresh_from_db()
        self.assertEqual(reactivated.pk, membership.pk)
        self.assertEqual(membership.joined_at, original_joined_at)
        self.assertTrue(membership.is_active)
        self.assertEqual(membership.role, ProjectRole.QA)
        self.assertEqual(ProjectMembership.objects.filter(project=self.project, user=self.member).count(), 1)

    def test_adding_an_active_member_is_rejected(self):
        membership = add_project_member(project=self.project, user=self.member, role=ProjectRole.QA)
        with self.assertRaises(ProjectConflict):
            add_project_member(project=self.project, user=self.member, role=ProjectRole.LEAD)

        membership.refresh_from_db()
        self.assertEqual(membership.role, ProjectRole.QA)

    def test_add_rejects_an_invalid_role(self):
        with self.assertRaises(ValidationError) as error:
            add_project_member(project=self.project, user=self.member, role="OWNER")
        self.assertIn("role", error.exception.message_dict)


class MembershipApiTests(ProjectApiTestCase):
    def test_members_list_is_scoped_and_excludes_inactive_members(self):
        path = f"/api/projects/{self.project.pk}/members/"
        members = self.request("GET", path, actor=self.qa).json()["members"]
        self.assertEqual({member["user_id"] for member in members}, {self.lead.pk, self.qa.pk})
        self.assertNotIn("email", members[0])
        self.assertEqual(self.request("GET", path, actor=self.outsider).status_code, 404)

    def test_only_an_active_lead_can_list_inactive_memberships(self):
        path = f"/api/projects/{self.project.pk}/members/?is_active=false"
        response = self.request("GET", path, actor=self.lead)
        self.assertEqual(response.status_code, 200)
        members = response.json()["members"]
        self.assertEqual(
            [(member["user_id"], member["is_active"]) for member in members],
            [(self.inactive_member.pk, False)],
        )
        self.assertEqual(self.request("GET", path, actor=self.qa).status_code, 403)
        self.assertEqual(self.request("GET", path, actor=self.outsider).status_code, 404)
        invalid_filter = f"/api/projects/{self.project.pk}/members/?is_active=all"
        self.assertEqual(self.request("GET", invalid_filter, actor=self.lead).status_code, 400)

    def test_add_team_member_requires_lead_and_reuses_inactive_row(self):
        path = f"/api/projects/{self.project.pk}/members/"
        original = self.project.memberships.get(user=self.inactive_member)
        payload = {"user_id": self.inactive_member.pk, "role": "DEVELOPER"}
        self.assertEqual(self.request("POST", path, actor=self.qa, payload=payload).status_code, 403)
        self.assertEqual(self.request("POST", path, actor=self.outsider, payload=payload).status_code, 404)

        response = self.request("POST", path, actor=self.lead, payload=payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], original.pk)
        self.assertTrue(response.json()["is_active"])
        self.assertEqual(response.json()["role"], "DEVELOPER")
        repeated = self.request("POST", path, actor=self.lead, payload={**payload, "role": "LEAD"})
        self.assertEqual(repeated.status_code, 409)
        self.assertEqual(repeated.json()["error"]["message"], "User is already an active member of this project.")
        original.refresh_from_db()
        self.assertEqual(original.role, ProjectRole.DEVELOPER)

    def test_add_team_member_returns_created_with_project_id_and_safe_fields(self):
        path = f"/api/projects/{self.project.pk}/members/"
        added = self.request("POST", path, actor=self.lead, payload={
            "user_id": self.outsider.pk, "role": "DEVELOPER",
        })
        self.assertEqual(added.status_code, 201)
        membership = self.project.memberships.get(user=self.outsider)
        self.assertEqual(added.json(), {
            "id": membership.pk,
            "project_id": self.project.pk,
            "user_id": self.outsider.pk,
            "username": self.outsider.username,
            "role": "DEVELOPER",
            "is_active": True,
        })

    def test_add_team_member_rejects_inactive_accounts_and_invalid_roles(self):
        path = f"/api/projects/{self.project.pk}/members/"
        inactive = get_user_model().objects.create_user(username="api_inactive_target", is_active=False)
        for user_id, role, field in (
            (inactive.pk, "QA", "user_id"),
            (inactive.pk + 1, "QA", "user_id"),
            (self.outsider.pk, "OWNER", "role"),
        ):
            with self.subTest(field=field, user_id=user_id, role=role):
                response = self.request("POST", path, actor=self.lead, payload={
                    "user_id": user_id, "role": role,
                })
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.json()["error"]["details"]["fields"])
        self.assertFalse(self.project.memberships.filter(user__in=[inactive, self.outsider]).exists())

    def test_patch_is_scoped_and_protects_last_active_lead(self):
        base = f"/api/projects/{self.project.pk}/members/"
        lead_detail = f"{base}{self.lead_membership.pk}/"
        qa_detail = f"{base}{self.qa_membership.pk}/"
        self.assertEqual(self.request("PATCH", qa_detail, actor=self.qa, payload={"role": "LEAD"}).status_code, 403)
        other = self.other_project.memberships.get(user=self.outsider)
        self.assertEqual(
            self.request("PATCH", f"{base}{other.pk}/", actor=self.lead, payload={"role": "LEAD"}).status_code, 404,
        )
        self.assertEqual(
            self.request("PATCH", lead_detail, actor=self.lead, payload={"is_active": False}).status_code, 409,
        )
        self.assertEqual(
            self.request("PATCH", lead_detail, actor=self.lead, payload={"role": "DEVELOPER"}).status_code, 409,
        )
        promotion = self.request("PATCH", qa_detail, actor=self.lead, payload={"role": "LEAD"})
        self.assertEqual(promotion.status_code, 200)
        self.assertEqual(promotion.json()["role"], "LEAD")
        deactivation = self.request("PATCH", lead_detail, actor=self.lead, payload={"is_active": False})
        self.assertEqual(deactivation.status_code, 200)
        self.assertFalse(deactivation.json()["is_active"])
        self.assertEqual(self.request("GET", f"/api/projects/{self.project.pk}/", actor=self.lead).status_code, 404)

    def test_lead_can_deactivate_a_developer(self):
        developer = get_user_model().objects.create_user(username="api_project_developer")
        membership = add_project_member(project=self.project, user=developer, role=ProjectRole.DEVELOPER)

        response = self.request(
            "PATCH", f"/api/projects/{self.project.pk}/members/{membership.pk}/",
            actor=self.lead, payload={"is_active": False},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["is_active"])
        membership.refresh_from_db()
        self.assertFalse(membership.is_active)
        self.assertEqual(membership.role, ProjectRole.DEVELOPER)

    def test_developer_with_unfinished_bugs_cannot_leave_or_change_role(self):
        developer = get_user_model().objects.create_user(username="api_project_developer")
        membership = add_project_member(project=self.project, user=developer, role=ProjectRole.DEVELOPER)
        bug = Bug.objects.create(
            project=self.project,
            reporter=self.qa,
            title="Cart is empty",
            description="Details",
            steps_to_reproduce="Steps",
            expected_result="Expected",
            actual_result="Actual",
            status=BugStatus.IN_PROGRESS,
            severity=BugSeverity.HIGH,
            priority=BugPriority.HIGH,
            assignee=developer,
        )
        path = f"/api/projects/{self.project.pk}/members/{membership.pk}/"
        for payload in ({"is_active": False}, {"role": "QA"}):
            with self.subTest(payload=payload):
                response = self.request("PATCH", path, actor=self.lead, payload=payload)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()["error"]["message"], "Reassign this developer's unfinished bugs first.")

        # A CLOSED bug is finished work, so it no longer blocks the change.
        now = timezone.now()
        Bug.objects.filter(pk=bug.pk).update(
            status=BugStatus.CLOSED, started_at=now, fix_attempt=1,
            fix_submitted_by=developer, fix_submitted_at=now, fix_summary="Fixed the cart.",
            verification_instructions="Add a product to the cart.",
            verified_by=self.qa, verified_at=now, verified_attempt=1, verification_notes="Cart works.",
        )
        self.assertEqual(self.request("PATCH", path, actor=self.lead, payload={"is_active": False}).status_code, 200)
