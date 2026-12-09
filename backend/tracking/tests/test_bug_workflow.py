import json
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connections, transaction
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone

from accounts.test_helpers import issue_access_token
from projects.models import ProjectMembership, ProjectRole
from projects.services import add_project_member, create_project
from tracking.models import AuditAction, AuditEvent, Bug, BugPriority, BugSeverity, BugStatus, Comment


REPORT = {
    "title": "Cart is empty",
    "description": "Products disappear from the cart.",
    "steps_to_reproduce": "Add a product and refresh.",
    "expected_result": "The product remains in the cart.",
    "actual_result": "The product disappears.",
}
FIX = {
    "fix_summary": "Save the cart before returning the response.",
    "verification_instructions": "Add a product and refresh the cart.",
}
PASS = {"result": "PASS", "fix_attempt": 1, "notes": "Cart stays saved."}
FAIL = {"result": "FAIL", "fix_attempt": 1, "notes": "Cart still clears after a second refresh."}
REOPEN = {"reason": "The cart clears when it contains two products."}


def headers_for(actor):
    return {"Authorization": f"Bearer {issue_access_token(actor)}"} if actor else {}


def make_triaged_bug(project, reporter, assignee):
    return Bug.objects.create(
        project=project, reporter=reporter, assignee=assignee, **REPORT,
        status=BugStatus.TRIAGED, severity=BugSeverity.HIGH, priority=BugPriority.HIGH,
    )


class BugWorkflowApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.lead, cls.developer, cls.other_developer, cls.qa, cls.other_qa, cls.outsider = (
            users.create_user(username=name)
            for name in ("ahmed", "bilal", "zain", "sara", "ayesha", "hamza")
        )
        cls.project = create_project(creator=cls.lead, name="E-commerce", key="ECOM", description="").project
        for actor, role in (
            (cls.developer, ProjectRole.DEVELOPER),
            (cls.other_developer, ProjectRole.DEVELOPER),
            (cls.qa, ProjectRole.QA),
            (cls.other_qa, ProjectRole.QA),
        ):
            add_project_member(project=cls.project, user=actor, role=role)
        cls.bug = make_triaged_bug(cls.project, cls.qa, cls.developer)
        other_project = create_project(
            creator=cls.outsider, name="Private project", key="PRIVATE", description="",
        ).project
        cls.private_bug = Bug.objects.create(project=other_project, reporter=cls.outsider, **REPORT)

    def request(self, method, actor, action="", payload=None, *, bug=None):
        bug = bug if bug is not None else self.bug
        path = f"/api/projects/{self.project.pk}/bugs/{bug.pk}/"
        if action:
            path += f"{action}/"
        if method == "GET":
            return self.client.get(path, headers=headers_for(actor))
        if payload is None:
            return self.client.generic(method, path, headers=headers_for(actor))
        return self.client.generic(
            method, path, data=json.dumps(payload),
            content_type="application/json", headers=headers_for(actor),
        )

    def start(self):
        response = self.request("POST", self.developer, "start")
        self.assertEqual(response.status_code, 200, response.content)
        self.bug.refresh_from_db()
        return response

    def submit(self, fix=FIX):
        response = self.request("POST", self.developer, "submit-fix", fix)
        self.assertEqual(response.status_code, 200, response.content)
        self.bug.refresh_from_db()
        return response

    def close(self):
        self.start()
        self.submit()
        response = self.request("POST", self.qa, "verify", PASS)
        self.assertEqual(response.status_code, 200, response.content)
        self.bug.refresh_from_db()
        return response

    def set_membership(self, actor, **changes):
        ProjectMembership.objects.filter(project=self.project, user=actor).update(**changes)

    def assert_rejected_without_writes(self, status, method, actor, action, payload=None, *, bug=None):
        target = bug if bug is not None else self.bug
        snapshot = Bug.objects.values().get(pk=target.pk)
        audit_count = AuditEvent.objects.count()
        comment_count = Comment.objects.count()
        response = self.request(method, actor, action, payload, bug=target)
        self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(Bug.objects.values().get(pk=target.pk), snapshot)
        self.assertEqual(AuditEvent.objects.count(), audit_count)
        self.assertEqual(Comment.objects.count(), comment_count)
        return response

    def test_assigned_developer_starts_work_only_once_per_triage(self):
        for actor in (self.lead, self.qa, self.other_developer):
            with self.subTest(actor=actor):
                self.assert_rejected_without_writes(403, "POST", actor, "start")
        self.assert_rejected_without_writes(401, "POST", None, "start")
        self.assert_rejected_without_writes(404, "POST", self.outsider, "start")

        response = self.start()
        self.assertEqual(response.json(), {
            "id": self.bug.pk,
            "status": "IN_PROGRESS",
            "assignee_id": self.developer.pk,
            "message": "Work started successfully",
        })
        self.assertIsNotNone(self.bug.started_at)
        self.assertEqual(self.bug.fix_attempt, 0)
        event = AuditEvent.objects.get(bug=self.bug, action=AuditAction.WORK_STARTED)
        self.assertEqual(event.actor, self.developer)
        self.assertEqual(event.previous_values["status"], "TRIAGED")
        self.assertEqual(event.new_values["status"], "IN_PROGRESS")
        self.assert_rejected_without_writes(409, "POST", self.developer, "start")

    def test_first_start_timestamp_survives_reassignment(self):
        self.start()
        started_at = self.bug.started_at
        assignment = self.request(
            "PATCH", self.lead, "assignment", {"assignee_id": self.other_developer.pk},
        )
        self.assertEqual(assignment.status_code, 200, assignment.content)
        self.assertEqual(self.request("POST", self.other_developer, "start").status_code, 200)
        self.bug.refresh_from_db()
        self.assertEqual(self.bug.started_at, started_at)

    def test_submit_requires_active_assignee_valid_body_and_work_in_progress(self):
        self.assert_rejected_without_writes(409, "POST", self.developer, "submit-fix", FIX)
        self.start()
        self.assert_rejected_without_writes(403, "POST", self.other_developer, "submit-fix", FIX)
        self.assert_rejected_without_writes(403, "POST", self.lead, "submit-fix", FIX)
        for invalid, field in (
            ({"verification_instructions": FIX["verification_instructions"]}, "fix_summary"),
            ({**FIX, "fix_summary": "  "}, "fix_summary"),
            ({**FIX, "verification_instructions": " "}, "verification_instructions"),
            ({**FIX, "fix_attempt": 7}, "fix_attempt"),
            ({**FIX, "status": "CLOSED"}, "status"),
        ):
            with self.subTest(field=field):
                response = self.assert_rejected_without_writes(400, "POST", self.developer, "submit-fix", invalid)
                self.assertIn(field, response.json()["error"]["details"]["fields"])
        self.set_membership(self.developer, is_active=False)
        self.assert_rejected_without_writes(404, "POST", self.developer, "submit-fix", FIX)
        self.set_membership(self.developer, is_active=True)

        response = self.submit()
        self.assertEqual(response.json(), {
            "id": self.bug.pk,
            "status": "READY_FOR_QA",
            "fix_attempt": 1,
            "fix_submitted_by": self.developer.pk,
            "message": "Fix submitted for QA verification",
        })
        self.assertEqual(self.bug.fix_summary, FIX["fix_summary"])
        self.assertEqual(self.bug.verification_instructions, FIX["verification_instructions"])
        self.assertEqual(self.bug.fix_submitted_by, self.developer)
        self.assertIsNotNone(self.bug.fix_submitted_at)
        self.assert_rejected_without_writes(409, "POST", self.developer, "submit-fix", FIX)

        pending = self.client.get(
            f"/api/projects/{self.project.pk}/bugs/?status=READY_FOR_QA", headers=headers_for(self.qa),
        ).json()
        self.assertEqual([(row["id"], row["fix_attempt"]) for row in pending["results"]], [(self.bug.pk, 1)])
        detail = self.request("GET", self.qa).json()
        self.assertEqual((detail["fix_attempt"], detail["fix_submitted_by"]), (1, self.developer.pk))
        for field, value in FIX.items():
            self.assertEqual(detail[field], value)

    def test_only_qa_can_verify_and_fix_submitter_cannot_verify_after_role_change(self):
        self.start()
        self.submit()
        for actor in (self.developer, self.lead):
            with self.subTest(actor=actor):
                self.assert_rejected_without_writes(403, "POST", actor, "verify", PASS)
        self.set_membership(self.developer, role=ProjectRole.QA)
        self.assert_rejected_without_writes(403, "POST", self.developer, "verify", PASS)
        self.set_membership(self.qa, is_active=False)
        self.assert_rejected_without_writes(404, "POST", self.qa, "verify", PASS)

    def test_verification_requires_result_positive_integer_attempt_and_notes(self):
        self.assert_rejected_without_writes(409, "POST", self.qa, "verify", PASS)
        self.start()
        self.submit()
        for invalid, field in (
            ({**PASS, "result": "SKIP"}, "result"),
            ({**PASS, "fix_attempt": 0}, "fix_attempt"),
            ({**PASS, "fix_attempt": True}, "fix_attempt"),
            ({**PASS, "fix_attempt": "1"}, "fix_attempt"),
            ({"result": "FAIL", "fix_attempt": 1}, "notes"),
            ({**PASS, "notes": " "}, "notes"),
        ):
            with self.subTest(field=field):
                response = self.assert_rejected_without_writes(400, "POST", self.qa, "verify", invalid)
                self.assertIn(field, response.json()["error"]["details"]["fields"])

    def test_fail_resubmit_stale_request_and_pass_preserve_both_fixes(self):
        self.start()
        self.submit()
        failed = self.request("POST", self.qa, "verify", FAIL)
        self.assertEqual(failed.status_code, 200, failed.content)
        self.assertEqual(failed.json()["status"], "IN_PROGRESS")
        self.bug.refresh_from_db()
        self.assertEqual((self.bug.assignee, self.bug.fix_attempt), (self.developer, 1))
        self.assertEqual(
            (self.bug.verified_by, self.bug.verified_at, self.bug.verified_attempt, self.bug.verification_notes),
            (None, None, None, ""),
        )
        fail_event = AuditEvent.objects.get(bug=self.bug, action=AuditAction.QA_FAILED)
        self.assertEqual(fail_event.actor, self.qa)
        self.assertEqual(fail_event.reason, FAIL["notes"])
        self.assertEqual(fail_event.previous_values["fix_attempt"], 1)
        self.assertEqual(fail_event.new_values["status"], "IN_PROGRESS")

        second_fix = {**FIX, "fix_summary": "Persist the cart before every refresh."}
        self.submit(second_fix)
        self.assert_rejected_without_writes(409, "POST", self.other_qa, "verify", PASS)
        accepted = self.request("POST", self.other_qa, "verify", {**PASS, "fix_attempt": 2})
        self.assertEqual(accepted.status_code, 200, accepted.content)
        self.assertEqual(
            (accepted.json()["status"], accepted.json()["fix_attempt"], accepted.json()["verified_attempt"]),
            ("CLOSED", 2, 2),
        )
        self.bug.refresh_from_db()
        self.assertEqual(self.bug.status, BugStatus.CLOSED)
        self.assertEqual(self.bug.verified_by, self.other_qa)
        self.assertIsNotNone(self.bug.verified_at)
        self.assertEqual(self.bug.verification_notes, PASS["notes"])
        self.assert_rejected_without_writes(409, "POST", self.qa, "verify", {**PASS, "fix_attempt": 2})

        submissions = list(AuditEvent.objects.filter(bug=self.bug, action=AuditAction.FIX_SUBMITTED).order_by("id"))
        self.assertEqual(len(submissions), 2)
        for attempt, event, fix in zip((1, 2), submissions, (FIX, second_fix), strict=True):
            self.assertEqual(event.actor, self.developer)
            self.assertEqual(event.new_values["fix_attempt"], attempt)
            for field, value in fix.items():
                self.assertEqual(event.new_values[field], value)
        passed = AuditEvent.objects.get(bug=self.bug, action=AuditAction.QA_PASSED)
        self.assertEqual(passed.actor, self.other_qa)
        self.assertEqual(passed.new_values["verified_attempt"], 2)

    def test_reopen_clears_current_verification_and_preserves_history(self):
        self.assert_rejected_without_writes(409, "POST", self.qa, "reopen", REOPEN)
        self.close()
        self.assert_rejected_without_writes(400, "POST", self.qa, "reopen", {})
        self.assert_rejected_without_writes(403, "POST", self.developer, "reopen", REOPEN)
        reopened = self.request("POST", self.qa, "reopen", REOPEN)
        self.assertEqual(reopened.status_code, 200, reopened.content)
        self.assertEqual(reopened.json()["status"], "IN_PROGRESS")
        self.bug.refresh_from_db()
        self.assertEqual((self.bug.assignee, self.bug.fix_attempt), (self.developer, 1))
        self.assertEqual(
            (self.bug.verified_by, self.bug.verified_at, self.bug.verified_attempt, self.bug.verification_notes),
            (None, None, None, ""),
        )
        event = AuditEvent.objects.get(bug=self.bug, action=AuditAction.BUG_REOPENED)
        self.assertEqual(event.actor, self.qa)
        self.assertEqual(event.reason, REOPEN["reason"])
        self.assertEqual(event.previous_values["status"], "CLOSED")
        self.assertEqual(event.new_values["status"], "IN_PROGRESS")
        self.assertTrue(AuditEvent.objects.filter(bug=self.bug, action=AuditAction.QA_PASSED).exists())
        self.submit()
        self.assertEqual(self.bug.fix_attempt, 2)

    def test_only_lead_can_replace_invalid_assignee_when_reopening(self):
        self.close()
        self.set_membership(self.developer, is_active=False)
        self.assert_rejected_without_writes(409, "POST", self.qa, "reopen", REOPEN)
        self.assert_rejected_without_writes(409, "POST", self.lead, "reopen", REOPEN)
        self.assert_rejected_without_writes(403, "POST", self.qa, "reopen", {
            **REOPEN, "assignee_id": self.other_developer.pk,
        })
        for invalid_assignee in (self.developer, self.qa, self.outsider):
            with self.subTest(assignee=invalid_assignee):
                self.assert_rejected_without_writes(400, "POST", self.lead, "reopen", {
                    **REOPEN, "assignee_id": invalid_assignee.pk,
                })
        response = self.request("POST", self.lead, "reopen", {
            **REOPEN, "assignee_id": self.other_developer.pk,
        })
        self.assertEqual(response.status_code, 200, response.content)
        self.bug.refresh_from_db()
        self.assertEqual(self.bug.assignee, self.other_developer)
        self.assertEqual(self.bug.status, BugStatus.IN_PROGRESS)

    def test_workflow_and_comment_routes_scope_bugs_to_the_project(self):
        for method, action, actor, data in (
            ("POST", "start", self.developer, None),
            ("POST", "submit-fix", self.developer, FIX),
            ("POST", "verify", self.qa, PASS),
            ("POST", "reopen", self.lead, REOPEN),
            ("GET", "comments", self.qa, None),
            ("POST", "comments", self.qa, {"body": "Private bug comment"}),
        ):
            with self.subTest(action=action, method=method):
                self.assert_rejected_without_writes(404, method, actor, action, data, bug=self.private_bug)

    def test_active_project_members_can_post_and_read_comments(self):
        body = "Reproduced on both Chrome and Firefox."
        created = self.request("POST", self.qa, "comments", {"body": f"  {body}  "})
        self.assertEqual(created.status_code, 201, created.content)
        comment = Comment.objects.get(bug=self.bug)
        self.assertEqual(created.json(), {
            "id": comment.pk, "bug_id": self.bug.pk, "author_id": self.qa.pk, "body": body,
        })
        self.assertEqual((comment.author, comment.body), (self.qa, body))
        self.assertIsNotNone(comment.created_at)
        second = self.request("POST", self.developer, "comments", {"body": "I am checking the cart query."})
        self.assertEqual(second.status_code, 201, second.content)
        listing = self.request("GET", self.lead, "comments")
        self.assertEqual(listing.status_code, 200, listing.content)
        listed = listing.json()
        self.assertEqual(listed["count"], 2)
        self.assertCountEqual([row["author_id"] for row in listed["comments"]], [self.qa.pk, self.developer.pk])
        self.assertFalse(AuditEvent.objects.filter(bug=self.bug).exists())

    def test_comments_require_active_membership_and_use_only_body_from_client(self):
        self.set_membership(self.other_qa, is_active=False)
        for actor, expected in ((None, 401), (self.outsider, 404), (self.other_qa, 404)):
            with self.subTest(actor=actor):
                self.assert_rejected_without_writes(expected, "GET", actor, "comments")
                self.assert_rejected_without_writes(expected, "POST", actor, "comments", {"body": "A question."})
        for invalid in ({}, {"body": " "}, {"body": "Details.", "author_id": self.lead.pk}):
            with self.subTest(payload=invalid):
                self.assert_rejected_without_writes(400, "POST", self.qa, "comments", invalid)

    def test_audit_failure_rolls_back_workflow_changes(self):
        def check_rollback(actor, action, payload=None):
            snapshot = Bug.objects.values().get(pk=self.bug.pk)
            audit_count = AuditEvent.objects.filter(bug=self.bug).count()
            with patch.object(AuditEvent.objects, "create", side_effect=IntegrityError("audit unavailable")):
                with self.assertRaisesMessage(IntegrityError, "audit unavailable"):
                    self.request("POST", actor, action, payload)
            self.assertEqual(Bug.objects.values().get(pk=self.bug.pk), snapshot)
            self.assertEqual(AuditEvent.objects.filter(bug=self.bug).count(), audit_count)

        check_rollback(self.developer, "start")
        self.start()
        check_rollback(self.developer, "submit-fix", FIX)
        self.submit()
        check_rollback(self.qa, "verify", PASS)
        self.assertEqual(self.request("POST", self.qa, "verify", PASS).status_code, 200)
        check_rollback(self.lead, "reopen", REOPEN)

    def test_database_rejects_invalid_workflow_records(self):
        for invalid in (
            {"fix_attempt": -1},
            {"status": BugStatus.READY_FOR_QA},
            {"status": BugStatus.CLOSED},
        ):
            with self.subTest(changes=invalid):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Bug.objects.filter(pk=self.bug.pk).update(**invalid)
        self.close()
        for invalid in (
            {"verified_by": None},
            {"verified_at": None},
            {"verified_attempt": None},
            {"verified_attempt": 2},
        ):
            with self.subTest(changes=invalid):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Bug.objects.filter(pk=self.bug.pk).update(**invalid)


class ConcurrentVerificationTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_conflicting_qa_decisions_cannot_both_succeed(self):
        users = get_user_model().objects
        lead, developer, qa, other_qa = (
            users.create_user(username=name) for name in ("ahmed", "bilal", "sara", "ayesha")
        )
        project = create_project(creator=lead, name="E-commerce", key="ECOM", description="").project
        for actor, role in ((developer, ProjectRole.DEVELOPER), (qa, ProjectRole.QA), (other_qa, ProjectRole.QA)):
            add_project_member(project=project, user=actor, role=role)
        bug = make_triaged_bug(project, qa, developer)
        started_at = timezone.now()
        Bug.objects.filter(pk=bug.pk).update(
            status=BugStatus.READY_FOR_QA, started_at=started_at, fix_attempt=1,
            fix_submitted_at=started_at, fix_submitted_by=developer, **FIX,
        )
        path = f"/api/projects/{project.pk}/bugs/{bug.pk}/verify/"
        start_together = Barrier(2)

        def verify(headers, payload):
            try:
                start_together.wait(timeout=10)
                return Client().post(path, payload, content_type="application/json", headers=headers)
            finally:
                connections.close_all()

        original_save = Bug.save

        def slow_save(instance, *args, **kwargs):
            # Allow a competing request to reach the pending bug before this one commits.
            time.sleep(0.3)
            return original_save(instance, *args, **kwargs)

        with patch.object(Bug, "save", slow_save), ThreadPoolExecutor(max_workers=2) as pool:
            decisions = [(qa, PASS), (other_qa, FAIL)]
            attempts = [pool.submit(verify, headers_for(actor), payload) for actor, payload in decisions]
            responses = [attempt.result(timeout=15) for attempt in attempts]

        self.assertEqual(sorted(response.status_code for response in responses), [200, 409])
        winner_index = next(index for index, response in enumerate(responses) if response.status_code == 200)
        winner = decisions[winner_index][0]
        bug.refresh_from_db()
        event = AuditEvent.objects.get(bug=bug)
        self.assertEqual(event.actor, winner)
        self.assertEqual(bug.fix_attempt, 1)
        if winner == qa:
            self.assertEqual((bug.status, bug.verified_by, bug.verified_attempt), (BugStatus.CLOSED, qa, 1))
            self.assertEqual(event.action, AuditAction.QA_PASSED)
        else:
            self.assertEqual((bug.status, bug.verified_by, bug.verified_attempt), (BugStatus.IN_PROGRESS, None, None))
            self.assertEqual(event.action, AuditAction.QA_FAILED)
