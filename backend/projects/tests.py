import json
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connections, transaction
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature

from accounts.refresh_tokens import create_token_pair
from accounts.tokens import create_access_token

from .models import Project, ProjectMembership, ProjectRole
from .services import add_project_member, create_project


class ProjectKeyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.creator = get_user_model().objects.create_user(username="project_key_test_user")

    def test_create_stores_uppercase_key_without_surrounding_spaces(self):
        project = Project.objects.create(
            name="E-commerce Website",
            key=" ecom ",
            created_by=self.creator,
        )
        project.refresh_from_db()
        self.assertEqual(project.key, "ECOM")

    def test_case_variant_is_rejected_during_validation_and_save(self):
        Project.objects.create(name="E-commerce Website", key="ECOM", created_by=self.creator)
        duplicate = Project(name="Another Project", key=" ecom ", created_by=self.creator)
        with self.assertRaises(ValidationError) as error:
            duplicate.full_clean()
        self.assertEqual(error.exception.error_dict["key"][0].code, "unique")

        with self.assertRaises(IntegrityError), transaction.atomic():
            Project.objects.create(name="Another Project", key="ecom", created_by=self.creator)

    def test_database_rejects_noncanonical_keys_in_direct_updates(self):
        project = Project.objects.create(name="Learning Platform", key="LMS", created_by=self.creator)
        for key in ("hms", " HMS ", ""):
            with self.subTest(key=key), self.assertRaises(IntegrityError), transaction.atomic():
                Project.objects.filter(pk=project.pk).update(key=key)
        project.refresh_from_db()
        self.assertEqual(project.key, "LMS")


class ProjectMembershipTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.lead = get_user_model().objects.create_user(username="membership_lead")
        cls.member = get_user_model().objects.create_user(username="membership_member")
        cls.project = Project.objects.create(name="E-commerce", key="ECOM", created_by=cls.lead)

    def test_user_can_have_different_roles_in_different_projects(self):
        second = Project.objects.create(name="Learning Platform", key="LMS", created_by=self.lead)
        add_project_member(project=self.project, user=self.member, role=ProjectRole.DEVELOPER)
        add_project_member(project=second, user=self.member, role=ProjectRole.LEAD)

        self.assertEqual(self.project.members.get(), self.member)
        self.assertEqual(
            self.member.project_memberships.get(project=self.project).role,
            ProjectRole.DEVELOPER,
        )
        self.assertEqual(self.member.project_memberships.get(project=second).role, ProjectRole.LEAD)

    def test_database_prevents_duplicate_memberships_even_when_inactive(self):
        ProjectMembership.objects.create(
            project=self.project, user=self.member, role=ProjectRole.QA, is_active=False,
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProjectMembership.objects.create(
                project=self.project, user=self.member, role=ProjectRole.DEVELOPER,
            )

    def test_database_rejects_an_unknown_role(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProjectMembership.objects.create(project=self.project, user=self.member, role="OWNER")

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

    def test_adding_an_active_member_does_not_change_their_role(self):
        membership = add_project_member(project=self.project, user=self.member, role=ProjectRole.QA)
        repeated = add_project_member(project=self.project, user=self.member, role=ProjectRole.LEAD)

        self.assertEqual(repeated.pk, membership.pk)
        membership.refresh_from_db()
        self.assertEqual(membership.role, ProjectRole.QA)

    def test_add_rejects_an_invalid_role(self):
        with self.assertRaises(ValidationError) as error:
            add_project_member(project=self.project, user=self.member, role="OWNER")
        self.assertIn("role", error.exception.message_dict)


class ProjectApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.lead = users.create_user(username="api_project_lead")
        cls.qa = users.create_user(username="api_project_qa")
        cls.outsider = users.create_user(username="api_project_outsider")
        cls.inactive_member = users.create_user(username="api_project_inactive")
        cls.lead_membership = create_project(
            creator=cls.lead, name="Existing project", key="EXISTING", description="",
        )
        cls.project = cls.lead_membership.project
        cls.qa_membership = add_project_member(project=cls.project, user=cls.qa, role=ProjectRole.QA)
        cls.other_project = create_project(
            creator=cls.outsider, name="Private project", key="PRIVATE", description="",
        ).project
        ProjectMembership.objects.create(
            project=cls.project, user=cls.inactive_member, role=ProjectRole.LEAD, is_active=False,
        )

    def request(self, method, path, *, actor=None, payload=None):
        headers = {"Authorization": f"Bearer {create_access_token(actor)}"} if actor else {}
        return self.client.generic(
            method, path, data=json.dumps(payload) if payload is not None else "",
            content_type="application/json", headers=headers,
        )

    def test_all_six_operations_require_a_bearer_token(self):
        detail = f"/api/projects/{self.project.pk}/"
        for method, path in (
            ("POST", "/api/projects/"), ("GET", "/api/projects/"), ("GET", detail),
            ("GET", f"{detail}members/"), ("POST", f"{detail}members/"),
            ("PATCH", f"{detail}members/{self.qa_membership.pk}/"),
        ):
            with self.subTest(method=method, path=path):
                self.assertEqual(self.request(method, path).status_code, 401)

    def test_create_uses_authenticated_creator_and_grants_lead(self):
        response = self.request("POST", "/api/projects/", actor=self.qa, payload={
            "name": "E-commerce Application", "key": " ecom ", "description": "Online shopping platform",
        })
        self.assertEqual(response.status_code, 201)
        project = Project.objects.get(key="ECOM")
        self.assertEqual(response.json(), {
            "id": project.pk, "name": "E-commerce Application", "key": "ECOM",
            "description": "Online shopping platform", "created_by": self.qa.pk, "my_role": "LEAD",
        })
        self.assertTrue(project.memberships.filter(user=self.qa, role=ProjectRole.LEAD, is_active=True).exists())

    def test_create_rejects_spoofed_creator_and_role_fields(self):
        response = self.request("POST", "/api/projects/", actor=self.qa, payload={
            "name": "Spoofed", "key": "SPOOFED", "created_by": self.lead.pk, "my_role": "QA",
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()["errors"]), {"created_by", "my_role"})
        self.assertFalse(Project.objects.filter(key="SPOOFED").exists())

    def test_create_validates_name_and_key(self):
        response = self.request("POST", "/api/projects/", actor=self.qa, payload={"name": " ", "key": ""})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()["errors"]), {"name", "key"})

    def test_duplicate_key_returns_conflict_after_normalization(self):
        response = self.request(
            "POST", "/api/projects/", actor=self.outsider, payload={"name": "Duplicate", "key": " existing "},
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Project.objects.filter(key="EXISTING").count(), 1)

    def test_project_creation_rolls_back_if_lead_membership_fails(self):
        with patch("projects.services.add_project_member", side_effect=IntegrityError("membership failed")):
            with self.assertRaises(IntegrityError):
                create_project(creator=self.qa, name="Atomic", key="ATOMIC", description="")
        self.assertFalse(Project.objects.filter(key="ATOMIC").exists())

    def test_list_and_detail_scope_projects_to_active_memberships(self):
        second = create_project(
            creator=self.lead, name="Learning Management System", key="LMS", description="",
        ).project
        add_project_member(project=second, user=self.qa, role=ProjectRole.DEVELOPER)
        ProjectMembership.objects.create(
            project=self.other_project, user=self.qa, role=ProjectRole.QA, is_active=False,
        )

        response = self.request("GET", "/api/projects/", actor=self.qa)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "count": 2,
            "projects": [
                {"id": self.project.pk, "name": self.project.name, "key": self.project.key, "my_role": "QA"},
                {"id": second.pk, "name": second.name, "key": "LMS", "my_role": "DEVELOPER"},
            ],
        })
        detail = f"/api/projects/{self.project.pk}/"
        self.assertEqual(self.request("GET", detail, actor=self.qa).json()["my_role"], "QA")
        self.assertEqual(self.request("GET", detail, actor=self.outsider).status_code, 404)
        self.assertEqual(self.request("GET", detail, actor=self.inactive_member).status_code, 404)
        self.assertEqual(
            self.request("GET", "/api/projects/", actor=self.inactive_member).json(),
            {"count": 0, "projects": []},
        )
        self.assertRedirects(
            self.request("GET", "/api/projects", actor=self.qa),
            "/api/projects/",
            status_code=301,
            fetch_redirect_response=False,
        )

    def test_project_detail_hides_whether_an_inaccessible_project_exists(self):
        private = self.request("GET", f"/api/projects/{self.other_project.pk}/", actor=self.qa)
        missing = self.request("GET", f"/api/projects/{self.other_project.pk + 1}/", actor=self.qa)

        self.assertEqual(private.status_code, 404)
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(private.content, missing.content)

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
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.json()["id"], original.pk)
        self.assertEqual(repeated.json()["role"], "DEVELOPER")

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
                self.assertIn(field, response.json()["errors"])
        self.assertFalse(self.project.memberships.filter(user__in=[inactive, self.outsider]).exists())

    def test_existing_access_token_follows_current_project_role(self):
        collection = f"/api/projects/{self.project.pk}/members/"
        member_detail = f"{collection}{self.qa_membership.pk}/"
        token = create_token_pair(self.qa)["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        def add_with_existing_token():
            return self.client.post(
                collection, {"user_id": self.outsider.pk, "role": "DEVELOPER"},
                content_type="application/json", headers=headers,
            )

        self.assertEqual(add_with_existing_token().status_code, 403)
        promoted = self.request("PATCH", member_detail, actor=self.lead, payload={"role": "LEAD"})
        self.assertEqual(promoted.status_code, 200)
        self.assertEqual(add_with_existing_token().status_code, 201)

        demoted = self.request("PATCH", member_detail, actor=self.lead, payload={"role": "QA"})
        self.assertEqual(demoted.status_code, 200)
        self.assertEqual(add_with_existing_token().status_code, 403)

        detail = self.client.get(f"/api/projects/{self.project.pk}/", headers=headers)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["my_role"], "QA")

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


class ConcurrentLeadRemovalTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_simultaneous_self_deactivation_keeps_one_active_lead(self):
        users = get_user_model().objects
        ahmed = users.create_user(username="ahmed")
        bilal = users.create_user(username="bilal")
        ahmed_membership = create_project(creator=ahmed, name="E-commerce", key="ECOM", description="")
        project = ahmed_membership.project
        bilal_membership = add_project_member(project=project, user=bilal, role=ProjectRole.LEAD)
        deactivations = [
            (create_token_pair(ahmed)["access_token"], ahmed_membership.pk),
            (create_token_pair(bilal)["access_token"], bilal_membership.pk),
        ]
        start_together = Barrier(2)

        def deactivate_self(token, membership_id):
            try:
                start_together.wait(timeout=10)
                return Client().patch(
                    f"/api/projects/{project.pk}/members/{membership_id}/",
                    {"is_active": False},
                    content_type="application/json",
                    headers={"Authorization": f"Bearer {token}"},
                )
            finally:
                connections.close_all()

        original_save = ProjectMembership.save

        def slow_save(membership, *args, **kwargs):
            # Widen the race: without the project lock, both requests would pass
            # the last-lead check during this pause and then both would save.
            time.sleep(0.3)
            return original_save(membership, *args, **kwargs)

        with patch.object(ProjectMembership, "save", slow_save), ThreadPoolExecutor(max_workers=2) as pool:
            attempts = [pool.submit(deactivate_self, *deactivation) for deactivation in deactivations]
            responses = [attempt.result(timeout=15) for attempt in attempts]

        self.assertEqual(sorted(response.status_code for response in responses), [200, 409])
        self.assertEqual(project.memberships.filter(role=ProjectRole.LEAD, is_active=True).count(), 1)
