from projects.models import Project, ProjectMembership, ProjectRole
from projects.services import add_project_member, create_project

from .base import ProjectApiTestCase


class ProjectApiTests(ProjectApiTestCase):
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
        self.assertEqual(set(response.json()["error"]["details"]["fields"]), {"created_by", "my_role"})
        self.assertFalse(Project.objects.filter(key="SPOOFED").exists())

    def test_create_validates_name_and_key(self):
        response = self.request("POST", "/api/projects/", actor=self.qa, payload={"name": " ", "key": ""})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()["error"]["details"]["fields"]), {"name", "key"})

    def test_duplicate_key_returns_conflict_after_normalization(self):
        response = self.request(
            "POST", "/api/projects/", actor=self.outsider, payload={"name": "Duplicate", "key": " existing "},
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Project.objects.filter(key="EXISTING").count(), 1)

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
        self.assertEqual(private.json()["error"], missing.json()["error"])
        self.assertNotEqual(private.json()["request_id"], missing.json()["request_id"])
        self.assertEqual(private.json()["request_id"], private.headers["X-Request-ID"])
        self.assertEqual(missing.json()["request_id"], missing.headers["X-Request-ID"])
