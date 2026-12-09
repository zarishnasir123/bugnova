import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connections
from django.test import Client, TransactionTestCase, skipUnlessDBFeature

from accounts.refresh_tokens import create_token_pair
from projects.models import ProjectRole
from projects.services import add_project_member, create_project
from tracking.models import AuditAction, AuditEvent, Bug, BugStatus


class ConcurrentTriageTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_two_leads_triaging_the_same_bug_at_once(self):
        users = get_user_model().objects
        ahmed, hamza, bilal, zain, sara = (
            users.create_user(username=name) for name in ("ahmed", "hamza", "bilal", "zain", "sara")
        )
        project = create_project(creator=ahmed, name="E-commerce", key="ECOM", description="").project
        for user, role in (
            (hamza, ProjectRole.LEAD),
            (bilal, ProjectRole.DEVELOPER),
            (zain, ProjectRole.DEVELOPER),
            (sara, ProjectRole.QA),
        ):
            add_project_member(project=project, user=user, role=role)
        bug = Bug.objects.create(
            project=project,
            reporter=sara,
            title="Unable to add product to cart",
            description="Shopping cart remains empty",
            steps_to_reproduce="Open product page and click Add to Cart",
            expected_result="Product appears in cart",
            actual_result="Cart remains empty",
        )
        # Ahmed assigns Bilal while Hamza assigns Zain, at the same moment.
        triage_requests = [
            (create_token_pair(ahmed)["access_token"], bilal.pk),
            (create_token_pair(hamza)["access_token"], zain.pk),
        ]
        start_together = Barrier(2)

        def triage(token, assignee_id):
            try:
                start_together.wait(timeout=10)
                return Client().post(
                    f"/api/projects/{project.pk}/bugs/{bug.pk}/triage/",
                    {"severity": "CRITICAL", "priority": "URGENT", "assignee_id": assignee_id},
                    content_type="application/json",
                    headers={"Authorization": f"Bearer {token}"},
                )
            finally:
                connections.close_all()

        original_save = Bug.save

        def slow_save(instance, *args, **kwargs):
            # Widen the race: without the locks, both requests would read NEW during this pause.
            time.sleep(0.3)
            return original_save(instance, *args, **kwargs)

        with patch.object(Bug, "save", slow_save), ThreadPoolExecutor(max_workers=2) as pool:
            attempts = [pool.submit(triage, *triage_request) for triage_request in triage_requests]
            responses = [attempt.result(timeout=15) for attempt in attempts]

        self.assertEqual(sorted(response.status_code for response in responses), [200, 409])
        winner = next(response.json() for response in responses if response.status_code == 200)
        loser = next(response.json() for response in responses if response.status_code == 409)
        self.assertEqual(loser["error"]["message"], "Only a NEW bug can be triaged.")

        bug.refresh_from_db()
        self.assertEqual(bug.status, BugStatus.TRIAGED)
        self.assertEqual(bug.assignee_id, winner["assignee_id"])
        self.assertEqual(AuditEvent.objects.filter(bug=bug, action=AuditAction.BUG_TRIAGED).count(), 1)
