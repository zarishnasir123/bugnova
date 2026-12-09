from datetime import datetime, timedelta
from io import StringIO
from unittest import skipUnless
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase, override_settings

from projects.models import Project, ProjectMembership
from projects.services import create_project
from tracking.analytics import get_bug_trends, get_project_summary, get_release_statistics
from tracking.models import AuditAction, AuditEvent, Bug, BugStatus, Comment, Release, ReleaseStatus
from tracking.services import report_bug


@skipUnless(connection.vendor == "postgresql", "Seed command requires PostgreSQL.")
@override_settings(BUGNOVA_ENV="development")
class SeedDemoDataTests(TestCase):
    today = datetime(2026, 12, 9, 18, 45, tzinfo=ZoneInfo("Asia/Karachi"))
    options = {"days": 30, "projects": 2, "bugs": 24, "seed": 42}

    def seed(self, **options):
        stdout = StringIO()
        with patch.dict("os.environ", {"BUGNOVA_DEMO_PASSWORD": ""}), patch(
            "tracking.management.commands.seed_demo_data.timezone.now", return_value=self.today,
        ):
            call_command("seed_demo_data", stdout=stdout, **(self.options | options))
        return stdout.getvalue()

    def test_seed_replays_chronological_history_and_is_idempotent(self):
        owner = get_user_model().objects.create_user(username="existing-owner")
        original = create_project(creator=owner, name="My Project", key="ORIGINAL", description="Keep me").project
        original_bug = report_bug(reporter=owner, project=original, fields={"title": "Original issue"})
        self.seed()

        demo_projects = list(Project.objects.filter(name__startswith="[DEMO]").order_by("key"))
        self.assertEqual([project.key for project in demo_projects], ["DEMO1", "DEMO2"])
        self.assertEqual(get_user_model().objects.filter(email__endswith="@bugnova-demo.example").count(), 20)
        self.assertTrue(ProjectMembership.objects.filter(project__in=demo_projects, is_active=False).exists())
        bugs = Bug.objects.filter(project__in=demo_projects)
        self.assertEqual(bugs.count(), 24)
        self.assertEqual(set(bugs.values_list("status", flat=True)), set(BugStatus.values))
        self.assertTrue(bugs.filter(fix_attempt__gt=1).exists())
        self.assertTrue(Comment.objects.filter(bug__project__in=demo_projects).exists())

        for project in demo_projects:
            summary = get_project_summary(project.pk)["summary"]
            for days in (7, 30, 90):
                trend = get_bug_trends(project.pk, days=days, as_of=self.today)
                self.assertEqual(len(trend["series"]), days)
                self.assertEqual(trend["series"][-1]["open_bugs"], summary["open_bugs"])
            stats = get_release_statistics(project.pk)
            self.assertEqual({row["readiness"] for row in stats["results"]}, {"READY", "BLOCKED", "RELEASED"})

        for bug in bugs.select_related("reporter"):
            events = list(bug.audit_events.select_related("actor").order_by("created_at", "pk"))
            self.assertEqual(events[0].action, AuditAction.BUG_REPORTED)
            self.assertEqual(events[0].created_at, bug.created_at)
            self.assertGreaterEqual(bug.created_at, bug.reporter.date_joined)
            self.assertGreaterEqual(bug.created_at, self.today - timedelta(days=30))
            self.assertLessEqual(events[-1].created_at, self.today)
            self.assertLessEqual(events[-1].created_at, bug.updated_at)
            self.assertEqual(
                bug.fix_attempt,
                sum(event.action == AuditAction.FIX_SUBMITTED for event in events),
            )
        demo_events = AuditEvent.objects.filter(project__in=demo_projects)
        self.assertTrue(demo_events.filter(action=AuditAction.QA_PASSED).exists())
        self.assertTrue(demo_events.filter(action=AuditAction.QA_FAILED).exists())
        self.assertTrue(demo_events.filter(action=AuditAction.BUG_REOPENED).exists())
        for release in Release.objects.filter(project__in=demo_projects, status=ReleaseStatus.RELEASED):
            self.assertTrue(release.bugs.exists())
            self.assertTrue(all(
                bug.status == BugStatus.CLOSED and bug.verified_at < release.released_at
                for bug in release.bugs.all()
            ))

        event_count = demo_events.count()
        self.assertIn("already exists", self.seed())
        with self.assertRaisesMessage(CommandError, "different demo batch"):
            self.seed(bugs=28)
        self.assertEqual(demo_events.count(), event_count)
        self.assertEqual(bugs.count(), 24)
        original_bug.refresh_from_db()
        self.assertEqual(original_bug.title, "Original issue")
        self.assertEqual(original_bug.project_id, original.pk)

    def test_existing_demo_key_is_not_reused(self):
        owner = get_user_model().objects.create_user(username="different-owner")
        create_project(creator=owner, name="Their Project", key="DEMO1", description="Keep me")
        with self.assertRaisesMessage(CommandError, "already in use"):
            self.seed()
        self.assertEqual(Project.objects.count(), 1)
        self.assertEqual(get_user_model().objects.count(), 1)

    @override_settings(BUGNOVA_ENV="production")
    def test_production_is_denied_without_explicit_demo_database(self):
        with patch.dict("os.environ", {"BUGNOVA_AUTHORIZED_DEMO_DB": ""}):
            with self.assertRaisesMessage(CommandError, "local development database"):
                self.seed()
        self.assertEqual(Project.objects.count(), 0)
