import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connections
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone

from projects.models import ProjectRole
from projects.services import add_project_member, create_project
from tracking.models import AuditAction, AuditEvent, Bug, BugPriority, BugSeverity, BugStatus, Release, ReleaseStatus

from .test_bug_workflow import FIX, PASS, REOPEN, REPORT, headers_for


def seed_team(project, developer, qa):
    for user, role in ((developer, ProjectRole.DEVELOPER), (qa, ProjectRole.QA)):
        add_project_member(project=project, user=user, role=role)


def seed_bug(project, reporter, developer, status, *, release=None, verifier=None, title=None):
    fields = {**REPORT, "title": title or REPORT["title"]}
    if status != BugStatus.NEW:
        fields.update(assignee=developer, severity=BugSeverity.HIGH, priority=BugPriority.HIGH)
    if status in (BugStatus.IN_PROGRESS, BugStatus.READY_FOR_QA, BugStatus.CLOSED):
        fields["started_at"] = timezone.now()
    if status in (BugStatus.READY_FOR_QA, BugStatus.CLOSED):
        fields.update(FIX, fix_attempt=1, fix_submitted_by=developer, fix_submitted_at=timezone.now())
    if status == BugStatus.CLOSED:
        fields.update(
            verified_by=verifier or reporter,
            verified_at=timezone.now(),
            verified_attempt=1,
            verification_notes=PASS["notes"],
        )
    return Bug.objects.create(project=project, reporter=reporter, status=status, target_release=release, **fields)


class ReleaseWorkflowApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.lead, cls.developer, cls.qa, cls.outsider = (
            users.create_user(username=name) for name in ("ahmed", "bilal", "sara", "hamza")
        )
        cls.project = create_project(creator=cls.lead, name="Store", key="STORE", description="").project
        cls.other_project = create_project(
            creator=cls.outsider, name="Private", key="PRIVATE", description="",
        ).project
        seed_team(cls.project, cls.developer, cls.qa)

        cls.release = Release.objects.create(
            project=cls.project, created_by=cls.lead, version="1.1.0", description="Cart fixes",
        )
        cls.next_release = Release.objects.create(project=cls.project, created_by=cls.lead, version="1.2.0")
        cls.released = Release.objects.create(
            project=cls.project, created_by=cls.lead, version="1.0.0",
            status=ReleaseStatus.RELEASED, released_by=cls.lead, released_at=timezone.now(),
        )
        cls.private_release = Release.objects.create(
            project=cls.other_project, created_by=cls.outsider, version="1.1.0",
        )
        cls.bug = seed_bug(cls.project, cls.qa, cls.developer, BugStatus.NEW)
        cls.released_bug = seed_bug(
            cls.project, cls.qa, cls.developer, BugStatus.CLOSED, release=cls.released,
        )

    def request(self, method, suffix, actor, payload=None, *, project=None):
        project = project or self.project
        client_method = getattr(self.client, method)
        options = {"headers": headers_for(actor)}
        if payload is not None:
            options.update(data=payload, content_type="application/json")
        return client_method(f"/api/projects/{project.pk}/{suffix}", **options)

    def scope(self, actor, bug, target, *, reason="Release planning"):
        return self.request("patch", f"bugs/{bug.pk}/target-release/", actor, {
            "target_release_id": target.pk if target is not None else None, "reason": reason,
        })

    def readiness(self, release):
        response = self.request("get", f"releases/{release.pk}/readiness/", self.qa)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def approve(self, actor, release):
        return self.request("post", f"releases/{release.pk}/release/", actor)

    def approval_events(self, release):
        return AuditEvent.objects.filter(release=release, action=AuditAction.RELEASE_APPROVED)

    def test_members_can_read_releases_and_outsiders_cannot_infer_them(self):
        list_path = "releases/"
        detail_path = f"releases/{self.released.pk}/"
        readiness_path = f"{detail_path}readiness/"
        for path in (list_path, detail_path, readiness_path):
            for actor, status in (
                (self.lead, 200), (self.developer, 200), (self.qa, 200),
                (self.outsider, 404), (None, 401),
            ):
                with self.subTest(path=path, actor=actor):
                    response = self.request("get", path, actor)
                    self.assertEqual(response.status_code, status, response.content)
        for suffix in ("", "readiness/"):
            path = f"releases/{self.private_release.pk}/{suffix}"
            self.assertEqual(self.request("get", path, self.qa).status_code, 404)

        detail = self.request("get", detail_path, self.qa).json()
        self.assertEqual(set(detail), {
            "id", "project_id", "version", "description", "status", "created_by_id", "released_by_id",
            "created_at", "updated_at", "released_at",
        })
        self.assertEqual(detail["project_id"], self.project.pk)
        self.assertEqual(detail["created_by_id"], self.lead.pk)
        self.assertEqual(detail["released_by_id"], self.lead.pk)
        self.assertIsNotNone(detail["released_at"])

    def test_list_filters_and_paginates_the_projects_releases(self):
        items = Release.objects.bulk_create([
            Release(project=self.project, created_by=self.lead, version=f"2.0.{part}")
            for part in range(20)
        ])
        response = self.request("get", "releases/?status=PLANNED", self.qa)
        self.assertEqual(response.status_code, 200, response.content)
        page = response.json()
        self.assertEqual({key: value for key, value in page.items() if key != "results"}, {
            "count": 22, "page": 1, "page_size": 20, "total_pages": 2,
        })
        self.assertEqual([row["id"] for row in page["results"]], [release.pk for release in reversed(items)])
        self.assertEqual(set(page["results"][0]), {"id", "version", "status"})

        page_two = self.request("get", "releases/?status=PLANNED&page=2", self.qa).json()
        self.assertEqual([row["id"] for row in page_two["results"]], [self.next_release.pk, self.release.pk])
        released = self.request("get", "releases/?status=RELEASED", self.developer).json()
        self.assertEqual(released["results"], [{
            "id": self.released.pk, "version": "1.0.0", "status": ReleaseStatus.RELEASED,
        }])
        for query in ("status=READY", "page=0", "page=99", "unrecognized=1"):
            with self.subTest(query=query):
                response = self.request("get", f"releases/?{query}", self.lead)
                self.assertEqual(response.status_code, 400, response.content)

    def test_scope_assigns_moves_removes_and_audits_once_per_change(self):
        for target in (self.release, self.next_release, None, None):
            with self.subTest(target=target):
                response = self.scope(self.lead, self.bug, target, reason="  Release planning  ")
                self.assertEqual(response.status_code, 200, response.content)
                expected_id = target.pk if target is not None else None
                self.assertEqual(response.json(), {
                    "id": self.bug.pk, "project_id": self.project.pk, "target_release_id": expected_id,
                })
                self.bug.refresh_from_db()
                self.assertEqual(self.bug.target_release_id, expected_id)
                self.assertEqual(self.bug.status, BugStatus.NEW)

        events = AuditEvent.objects.filter(bug=self.bug, action=AuditAction.RELEASE_SCOPE_CHANGED).order_by("pk")
        self.assertEqual(events.count(), 3)
        for event, old, new, release in zip(
            events,
            (None, self.release.pk, self.next_release.pk),
            (self.release.pk, self.next_release.pk, None),
            (self.release, self.next_release, self.next_release),
            strict=True,
        ):
            self.assertEqual((event.project_id, event.actor_id), (self.project.pk, self.lead.pk))
            self.assertEqual(event.release_id, release.pk)
            self.assertEqual(event.previous_values, {"target_release_id": old})
            self.assertEqual(event.new_values, {"target_release_id": new})
            self.assertEqual(event.reason, "Release planning")

    def test_scope_checks_role_project_and_input_before_writing(self):
        private_bug = seed_bug(self.other_project, self.outsider, None, BugStatus.NEW)
        for actor, bug, target, status in (
            (self.qa, self.bug, self.release, 403),
            (self.developer, self.bug, self.release, 403),
            (self.outsider, self.bug, self.release, 404),
            (self.lead, self.bug, self.private_release, 404),
            (self.lead, private_bug, self.release, 404),
        ):
            with self.subTest(actor=actor, bug=bug, target=target):
                response = self.scope(actor, bug, target)
                self.assertEqual(response.status_code, status, response.content)

        for payload in (
            {"target_release_id": self.release.pk},
            {"reason": "Planning"},
            {"target_release_id": True, "reason": "Planning"},
            {"target_release_id": self.release.pk, "reason": "  "},
            {"target_release_id": self.release.pk, "reason": "Planning", "status": "CLOSED"},
        ):
            with self.subTest(payload=payload):
                response = self.request("patch", f"bugs/{self.bug.pk}/target-release/", self.lead, payload)
                self.assertEqual(response.status_code, 400, response.content)
        self.bug.refresh_from_db()
        self.assertIsNone(self.bug.target_release_id)
        self.assertFalse(AuditEvent.objects.filter(action=AuditAction.RELEASE_SCOPE_CHANGED).exists())

    def test_scope_change_and_audit_roll_back_together(self):
        with patch.object(AuditEvent.objects, "create", side_effect=IntegrityError("audit failed")):
            with self.assertRaisesMessage(IntegrityError, "audit failed"):
                self.scope(self.lead, self.bug, self.release)
        self.bug.refresh_from_db()
        self.assertIsNone(self.bug.target_release_id)
        self.assertFalse(AuditEvent.objects.filter(action=AuditAction.RELEASE_SCOPE_CHANGED).exists())

    def test_bug_target_release_filter_combines_with_existing_filters(self):
        selected = seed_bug(
            self.project, self.qa, self.developer, BugStatus.NEW, release=self.release, title="Selected cart bug",
        )
        seed_bug(self.project, self.qa, self.developer, BugStatus.TRIAGED, release=self.release)
        seed_bug(self.project, self.qa, self.developer, BugStatus.NEW, release=self.next_release)
        response = self.request(
            "get", f"bugs/?target_release_id={self.release.pk}&status=NEW&search=selected", self.qa,
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual([bug["id"] for bug in response.json()["results"]], [selected.pk])
        foreign = self.request("get", f"bugs/?target_release_id={self.private_release.pk}", self.qa)
        self.assertEqual(foreign.status_code, 200, foreign.content)
        self.assertEqual(foreign.json()["results"], [])
        invalid = self.request("get", "bugs/?target_release_id=none", self.qa)
        self.assertEqual(invalid.status_code, 400, invalid.content)
        self.assertIn("target_release_id", invalid.json()["error"]["details"]["fields"])

    def test_released_scope_and_bug_stay_frozen_while_comments_remain_available(self):
        for bug, target in (
            (self.bug, self.released),
            (self.released_bug, None),
            (self.released_bug, self.release),
        ):
            with self.subTest(bug=bug, target=target):
                self.assertEqual(self.scope(self.lead, bug, target).status_code, 409)

        self.assertEqual(self.scope(self.lead, self.released_bug, self.released).status_code, 200)
        path = f"bugs/{self.released_bug.pk}/"
        response = self.request("post", f"{path}reopen/", self.qa, REOPEN)
        self.assertEqual(response.status_code, 409, response.content)
        comment = self.request("post", f"{path}comments/", self.qa, {"body": "Tracking a recurrence."})
        self.assertEqual(comment.status_code, 201, comment.content)

        self.bug.refresh_from_db()
        self.released_bug.refresh_from_db()
        self.assertIsNone(self.bug.target_release_id)
        self.assertEqual(
            (self.released_bug.target_release_id, self.released_bug.status, self.released_bug.verified_attempt),
            (self.released.pk, BugStatus.CLOSED, 1),
        )
        self.assertFalse(AuditEvent.objects.filter(
            action__in=[AuditAction.RELEASE_SCOPE_CHANGED, AuditAction.BUG_REOPENED],
        ).exists())

    def test_regression_report_links_only_a_released_bug_in_the_same_project(self):
        path = "bugs/"
        payload = {**REPORT, "title": "Cart issue returns"}
        valid = self.request("post", path, self.qa, {**payload, "regression_of_id": self.released_bug.pk})
        self.assertEqual(valid.status_code, 201, valid.content)
        regression = Bug.objects.get(pk=valid.json()["id"])
        self.assertEqual(valid.json()["regression_of_id"], self.released_bug.pk)
        self.assertEqual(regression.regression_of_id, self.released_bug.pk)
        self.assertEqual(regression.status, BugStatus.NEW)
        self.assertIsNone(regression.target_release_id)
        detail = self.request("get", f"{path}{regression.pk}/", self.qa).json()
        self.assertEqual(detail["regression_of_id"], self.released_bug.pk)
        self.assertIsNone(detail["target_release_id"])

        Release.objects.filter(pk=self.private_release.pk).update(
            status=ReleaseStatus.RELEASED, released_by=self.outsider, released_at=timezone.now(),
        )
        foreign = seed_bug(
            self.other_project, self.outsider, self.outsider, BugStatus.CLOSED, release=self.private_release,
        )
        count = Bug.objects.count()
        for reference in (self.bug.pk, foreign.pk, foreign.pk + 1000, True):
            with self.subTest(reference=reference):
                invalid = self.request("post", path, self.qa, {**payload, "regression_of_id": reference})
                self.assertEqual(invalid.status_code, 400, invalid.content)
                self.assertIn("regression_of_id", invalid.json()["error"]["details"]["fields"])
        self.assertEqual(Bug.objects.count(), count)

    def test_readiness_counts_only_selected_current_independently_verified_fixes(self):
        expected_blockers = []
        for status, code in (
            (BugStatus.NEW, "BUG_NOT_TRIAGED"),
            (BugStatus.TRIAGED, "WORK_NOT_STARTED"),
            (BugStatus.IN_PROGRESS, "BUG_IN_PROGRESS"),
            (BugStatus.READY_FOR_QA, "AWAITING_QA"),
            (BugStatus.CLOSED, "INVALID_VERIFICATION"),
        ):
            bug = seed_bug(self.project, self.qa, self.developer, status, release=self.release, verifier=self.developer)
            expected_blockers.append((bug.pk, code))
        seed_bug(self.project, self.qa, self.developer, BugStatus.CLOSED, release=self.release)
        seed_bug(self.project, self.qa, self.developer, BugStatus.NEW, release=self.next_release)

        result = self.readiness(self.release)
        self.assertEqual({key: value for key, value in result.items() if key != "blockers"}, {
            "release_id": self.release.pk, "version": self.release.version, "status": ReleaseStatus.PLANNED,
            "readiness": "BLOCKED", "can_release": False, "total_bugs": 6, "verified_bugs": 1,
            "pending_bugs": 5, "progress_percentage": 16.67,
        })
        self.assertEqual([(item["bug_id"], item["code"]) for item in result["blockers"]], expected_blockers)
        self.assertTrue(all(item["message"] for item in result["blockers"]))
        self.assertFalse(self.approval_events(self.release).exists())

    def test_approval_rejects_empty_releases_and_non_leads(self):
        for actor, status in ((None, 401), (self.qa, 403), (self.developer, 403), (self.outsider, 404)):
            with self.subTest(actor=actor):
                self.assertEqual(self.approve(actor, self.release).status_code, status)
        self.assertEqual(self.approve(self.lead, self.private_release).status_code, 404)
        empty = self.readiness(self.release)
        self.assertEqual((empty["readiness"], empty["can_release"], empty["progress_percentage"]), (
            "BLOCKED", False, 0,
        ))
        self.assertEqual((empty["blockers"][0]["bug_id"], empty["blockers"][0]["code"]), (None, "EMPTY_RELEASE"))
        blocked = self.approve(self.lead, self.release)
        self.assertEqual(blocked.status_code, 409, blocked.content)
        self.assertEqual(blocked.json()["error"]["code"], "RELEASE_NOT_READY")
        self.assertEqual(blocked.json()["error"]["details"]["blockers"], empty["blockers"])
        self.release.refresh_from_db()
        self.assertEqual(self.release.status, ReleaseStatus.PLANNED)
        self.assertFalse(self.approval_events(self.release).exists())

    def test_reopening_after_readiness_blocks_approval_until_latest_fix_passes(self):
        bug = seed_bug(self.project, self.qa, self.developer, BugStatus.CLOSED, release=self.release)
        self.assertTrue(self.readiness(self.release)["can_release"])
        path = f"bugs/{bug.pk}/"
        response = self.request("post", f"{path}reopen/", self.qa, REOPEN)
        self.assertEqual(response.status_code, 200, response.content)
        blocked = self.approve(self.lead, self.release)
        self.assertEqual(blocked.status_code, 409, blocked.content)
        self.assertEqual(blocked.json()["error"]["details"]["blockers"][0]["code"], "BUG_IN_PROGRESS")

        submission = self.request("post", f"{path}submit-fix/", self.developer, FIX)
        self.assertEqual(submission.status_code, 200, submission.content)
        self.assertEqual(submission.json()["fix_attempt"], 2)
        stale = self.request("post", f"{path}verify/", self.qa, PASS)
        self.assertEqual(stale.status_code, 409, stale.content)
        pending = self.readiness(self.release)
        self.assertEqual(pending["verified_bugs"], 0)
        self.assertEqual(pending["blockers"][0]["code"], "AWAITING_QA")
        self.assertEqual(self.approve(self.lead, self.release).status_code, 409)
        self.assertFalse(self.approval_events(self.release).exists())

        current = self.request("post", f"{path}verify/", self.qa, {**PASS, "fix_attempt": 2})
        self.assertEqual(current.status_code, 200, current.content)
        result = self.readiness(self.release)
        self.assertEqual((result["readiness"], result["can_release"], result["verified_bugs"]), ("READY", True, 1))

    def test_lead_approves_a_ready_release_once_and_records_approval(self):
        bug = seed_bug(self.project, self.qa, self.developer, BugStatus.CLOSED, release=self.release)
        ready = self.readiness(self.release)
        self.assertEqual((ready["readiness"], ready["total_bugs"], ready["progress_percentage"]), ("READY", 1, 100))
        self.assertEqual(ready["blockers"], [])

        response = self.approve(self.lead, self.release)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        self.assertEqual(set(data), {"id", "version", "status", "released_by_id", "released_at", "message"})
        self.assertEqual(data["status"], ReleaseStatus.RELEASED)
        self.assertEqual(data["released_by_id"], self.lead.pk)
        self.assertTrue(data["released_at"])

        self.release.refresh_from_db()
        self.assertEqual(self.release.released_by_id, self.lead.pk)
        self.assertIsNotNone(self.release.released_at)
        event = self.approval_events(self.release).get()
        self.assertEqual((event.project_id, event.actor_id), (self.project.pk, self.lead.pk))
        self.assertEqual(event.previous_values["status"], ReleaseStatus.PLANNED)
        self.assertEqual(event.new_values["status"], ReleaseStatus.RELEASED)
        result = self.readiness(self.release)
        self.assertEqual((result["readiness"], result["can_release"], result["blockers"]), ("RELEASED", False, []))
        self.assertEqual(self.approve(self.lead, self.release).status_code, 409)
        self.assertEqual(self.approval_events(self.release).count(), 1)
        bug.refresh_from_db()
        self.assertEqual(bug.status, BugStatus.CLOSED)

    def test_approval_and_audit_roll_back_together(self):
        bug = seed_bug(self.project, self.qa, self.developer, BugStatus.CLOSED, release=self.release)
        before = Release.objects.values().get(pk=self.release.pk)
        with patch.object(AuditEvent.objects, "create", side_effect=IntegrityError("audit failed")):
            with self.assertRaisesMessage(IntegrityError, "audit failed"):
                self.approve(self.lead, self.release)
        self.assertEqual(Release.objects.values().get(pk=self.release.pk), before)
        self.assertFalse(self.approval_events(self.release).exists())
        bug.refresh_from_db()
        self.assertEqual(bug.status, BugStatus.CLOSED)


class ConcurrentReleaseApprovalTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_approval_and_reopen_cannot_both_succeed(self):
        users = get_user_model().objects
        lead, developer, qa = (users.create_user(username=name) for name in ("ahmed", "bilal", "sara"))
        project = create_project(creator=lead, name="Store", key="STORE", description="").project
        seed_team(project, developer, qa)
        release = Release.objects.create(project=project, created_by=lead, version="1.1.0")
        bug = seed_bug(project, qa, developer, BugStatus.CLOSED, release=release)
        barrier = Barrier(2)

        def send(path, headers, payload):
            try:
                barrier.wait(timeout=10)
                if payload is None:
                    return Client().post(path, headers=headers)
                return Client().post(path, payload, content_type="application/json", headers=headers)
            finally:
                connections.close_all()

        original_bug_save = Bug.save
        original_release_save = Release.save

        def slow_bug_save(instance, *args, **kwargs):
            time.sleep(0.3)
            return original_bug_save(instance, *args, **kwargs)

        def slow_release_save(instance, *args, **kwargs):
            time.sleep(0.3)
            return original_release_save(instance, *args, **kwargs)

        # Widen the window between checking state and committing on either connection.
        with (
            patch.object(Bug, "save", slow_bug_save),
            patch.object(Release, "save", slow_release_save),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            approval = pool.submit(
                send, f"/api/projects/{project.pk}/releases/{release.pk}/release/", headers_for(lead), None,
            )
            reopen = pool.submit(send, f"/api/projects/{project.pk}/bugs/{bug.pk}/reopen/", headers_for(qa), REOPEN)
            approval_response = approval.result(timeout=15)
            reopen_response = reopen.result(timeout=15)

        self.assertEqual(sorted([approval_response.status_code, reopen_response.status_code]), [200, 409])
        release.refresh_from_db()
        bug.refresh_from_db()
        approvals = AuditEvent.objects.filter(release=release, action=AuditAction.RELEASE_APPROVED).count()
        reopenings = AuditEvent.objects.filter(bug=bug, action=AuditAction.BUG_REOPENED).count()
        if approval_response.status_code == 200:
            self.assertEqual((release.status, bug.status), (ReleaseStatus.RELEASED, BugStatus.CLOSED))
            self.assertEqual((release.released_by_id, bug.verified_by_id), (lead.pk, qa.pk))
            self.assertEqual((approvals, reopenings), (1, 0))
        else:
            self.assertEqual((release.status, bug.status), (ReleaseStatus.PLANNED, BugStatus.IN_PROGRESS))
            self.assertEqual((release.released_by_id, bug.verified_by_id), (None, None))
            self.assertEqual(approval_response.json()["error"]["code"], "RELEASE_NOT_READY")
            self.assertEqual((approvals, reopenings), (0, 1))
