from unittest.mock import patch

from django.db import IntegrityError

from projects.models import Project
from projects.services import create_project

from .base import ProjectApiTestCase


class ProjectTransactionTests(ProjectApiTestCase):
    def test_project_creation_rolls_back_if_lead_membership_fails(self):
        with patch("projects.services.add_project_member", side_effect=IntegrityError("membership failed")):
            with self.assertRaises(IntegrityError):
                create_project(creator=self.qa, name="Atomic", key="ATOMIC", description="")
        self.assertFalse(Project.objects.filter(key="ATOMIC").exists())
