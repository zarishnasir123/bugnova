from django.contrib.auth import get_user_model

from accounts.refresh_tokens import create_token_pair
from projects.models import ProjectRole
from projects.services import add_project_member

from .base import ProjectApiTestCase


class ProjectPermissionTests(ProjectApiTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.developer = get_user_model().objects.create_user(username="api_project_developer")
        add_project_member(project=cls.project, user=cls.developer, role=ProjectRole.DEVELOPER)

    def test_all_six_operations_require_a_bearer_token(self):
        detail = f"/api/projects/{self.project.pk}/"
        for method, path in (
            ("POST", "/api/projects/"), ("GET", "/api/projects/"), ("GET", detail),
            ("GET", f"{detail}members/"), ("POST", f"{detail}members/"),
            ("PATCH", f"{detail}members/{self.qa_membership.pk}/"),
        ):
            with self.subTest(method=method, path=path):
                self.assertEqual(self.request(method, path).status_code, 401)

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

    def test_developer_can_view_the_project_and_its_team(self):
        detail = self.request("GET", f"/api/projects/{self.project.pk}/", actor=self.developer)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["my_role"], "DEVELOPER")

        team = self.request("GET", f"/api/projects/{self.project.pk}/members/", actor=self.developer)
        self.assertEqual(team.status_code, 200)
        self.assertIn(self.developer.pk, {member["user_id"] for member in team.json()["members"]})

    def test_non_leads_cannot_change_the_team(self):
        members = f"/api/projects/{self.project.pk}/members/"
        lead_detail = f"{members}{self.lead_membership.pk}/"
        for actor in (self.developer, self.qa):
            with self.subTest(actor=actor.username):
                added = self.request("POST", members, actor=actor, payload={"user_id": self.outsider.pk, "role": "QA"})
                self.assertEqual(added.status_code, 403)
                changed = self.request("PATCH", lead_detail, actor=actor, payload={"role": "DEVELOPER"})
                self.assertEqual(changed.status_code, 403)

        self.assertFalse(self.project.memberships.filter(user=self.outsider).exists())
        self.lead_membership.refresh_from_db()
        self.assertEqual(self.lead_membership.role, ProjectRole.LEAD)
