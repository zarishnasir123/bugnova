import json

from django.contrib.auth import get_user_model
from django.test import TestCase

from accounts.test_helpers import issue_access_token
from projects.models import ProjectMembership, ProjectRole
from projects.services import add_project_member, create_project


class ProjectApiTestCase(TestCase):
    """Shared team for the API tests.

    EXISTING project: lead (LEAD), qa (QA) and inactive_member (inactive LEAD).
    PRIVATE project: outsider (LEAD).
    """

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
        headers = {"Authorization": f"Bearer {issue_access_token(actor)}"} if actor else {}
        return self.client.generic(
            method, path, data=json.dumps(payload) if payload is not None else "",
            content_type="application/json", headers=headers,
        )
