import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connections
from django.test import Client, TransactionTestCase, skipUnlessDBFeature

from accounts.refresh_tokens import create_token_pair
from projects.models import ProjectMembership, ProjectRole
from projects.services import add_project_member, create_project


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
