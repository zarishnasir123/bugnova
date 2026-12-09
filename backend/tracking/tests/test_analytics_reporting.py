from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from projects.models import ProjectMembership, ProjectRole
from projects.services import create_project
from tracking.analytics import get_bug_trends, get_release_statistics
from tracking.models import AuditAction, AuditEvent, Bug, BugStatus, Release, ReleaseStatus

from .test_bug_workflow import FIX, PASS, REOPEN, REPORT, headers_for
from .test_release_workflow import seed_bug, seed_team


class AnalyticsTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.lead, cls.developer, cls.qa, cls.outsider = (
            users.create_user(username=username)
            for username in ("report-lead", "report-developer", "report-qa", "report-outsider")
        )
        cls.project = create_project(creator=cls.lead, name="Reports", key="RPTS", description="").project
        cls.other_project = create_project(
            creator=cls.outsider, name="Private reports", key="PRVT", description="",
        ).project
        seed_team(cls.project, cls.developer, cls.qa)

    def get(self, path, actor):
        return self.client.get(f"/api/projects/{self.project.pk}/{path}", headers=headers_for(actor))

    def post(self, path, actor, body=None):
        return self.client.post(
            f"/api/projects/{self.project.pk}/{path}",
            body,
            content_type="application/json",
            headers=headers_for(actor),
        )

    def make_bug(self, status=BugStatus.NEW, *, release=None, verifier=None):
        return seed_bug(self.project, self.qa, self.developer, status, release=release, verifier=verifier)

    def make_event(self, action, at, *, bug):
        event = AuditEvent.objects.create(project=bug.project, bug=bug, actor=bug.reporter, action=action)
        AuditEvent.objects.filter(pk=event.pk).update(created_at=at)
        return event

    def make_release(self, version, *, status=ReleaseStatus.PLANNED):
        fields = {}
        if status == ReleaseStatus.RELEASED:
            fields.update(released_by=self.lead, released_at=timezone.now())
        return Release.objects.create(
            project=self.project, created_by=self.lead, version=version, status=status, **fields,
        )


class ProjectAnalyticsAuthorizationTests(AnalyticsTestCase):
    def test_reads_require_bearer_and_active_project_membership(self):
        for path in ("analytics/trends/", "analytics/releases/", "events/"):
            for actor, expected in (
                (self.lead, 200), (self.developer, 200), (self.qa, 200), (self.outsider, 404), (None, 401),
            ):
                with self.subTest(path=path, actor=actor):
                    response = self.get(path, actor)
                    self.assertEqual(response.status_code, expected, response.content)

        ProjectMembership.objects.filter(project=self.project, user=self.qa).update(is_active=False)
        for path in ("analytics/trends/", "analytics/releases/", "events/"):
            self.assertEqual(self.get(path, self.qa).status_code, 404)


class ProjectBugTrendsTests(AnalyticsTestCase):
    def test_inclusive_calendar_series_uses_opening_balance_and_zero_fills(self):
        first = self.make_bug()
        second = self.make_bug(BugStatus.CLOSED)
        third = self.make_bug()
        private_bug = Bug.objects.create(project=self.other_project, reporter=self.outsider, **REPORT)

        for action, date, bug in (
            (AuditAction.BUG_REPORTED, datetime(2026, 12, 2, 10, tzinfo=UTC), first),
            (AuditAction.BUG_REPORTED, datetime(2026, 12, 2, 11, tzinfo=UTC), second),
            (AuditAction.QA_PASSED, datetime(2026, 12, 3, 12, tzinfo=UTC), second),
            (AuditAction.BUG_REPORTED, datetime(2026, 12, 3, 13, tzinfo=UTC), private_bug),
            (AuditAction.BUG_REPORTED, datetime(2026, 12, 5, 19, tzinfo=UTC), third),
            (AuditAction.QA_FAILED, datetime(2026, 12, 7, 6, tzinfo=UTC), first),
            (AuditAction.QA_PASSED, datetime(2026, 12, 8, 10, tzinfo=UTC), first),
            (AuditAction.BUG_REOPENED, datetime(2026, 12, 9, 6, tzinfo=UTC), first),
        ):
            self.make_event(action, date, bug=bug)

        as_of = datetime(2026, 12, 9, 9, tzinfo=UTC)
        headers = headers_for(self.qa)
        with patch("tracking.analytics.timezone.now", return_value=as_of):
            response = self.client.get(
                f"/api/projects/{self.project.pk}/analytics/trends/?days=4", headers=headers,
            )
        self.assertEqual(response.status_code, 200, response.content)
        result = response.json()
        self.assertEqual(result["project_id"], self.project.pk)
        self.assertEqual((result["days"], result["timezone"]), (4, "Asia/Karachi"))
        self.assertEqual(parse_datetime(result["as_of"]), as_of)
        self.assertEqual(result["opening_open_bugs"], 1)
        self.assertEqual(result["series"], [
            {"date": "2026-12-06", "reported": 1, "reopened": 0, "qa_passes": 0, "open_bugs": 2},
            {"date": "2026-12-07", "reported": 0, "reopened": 0, "qa_passes": 0, "open_bugs": 2},
            {"date": "2026-12-08", "reported": 0, "reopened": 0, "qa_passes": 1, "open_bugs": 1},
            {"date": "2026-12-09", "reported": 0, "reopened": 1, "qa_passes": 0, "open_bugs": 2},
        ])

    def test_karachi_midnight_and_as_of_cutoff(self):
        midnight = datetime(2026, 12, 8, 19, tzinfo=UTC)
        as_of = datetime(2026, 12, 9, 8, tzinfo=UTC)
        for timestamp in (
            midnight - timedelta(seconds=1), midnight, as_of, as_of + timedelta(seconds=1),
        ):
            self.make_event(AuditAction.BUG_REPORTED, timestamp, bug=self.make_bug())

        with self.assertNumQueries(1):
            result = get_bug_trends(self.project.pk, days=2, as_of=as_of)
        self.assertEqual(result["opening_open_bugs"], 0)
        self.assertEqual(result["series"], [
            {"date": "2026-12-08", "reported": 1, "reopened": 0, "qa_passes": 0, "open_bugs": 1},
            {"date": "2026-12-09", "reported": 2, "reopened": 0, "qa_passes": 0, "open_bugs": 3},
        ])

    def test_range_defaults_to_thirty_and_rejects_invalid_parameters(self):
        for supplied, expected_days in (("", 30), ("?days=1", 1), ("?days=90", 90)):
            with self.subTest(supplied=supplied):
                response = self.get(f"analytics/trends/{supplied}", self.qa)
                self.assertEqual(response.status_code, 200, response.content)
                data = response.json()
                self.assertEqual((data["days"], len(data["series"]), data["opening_open_bugs"]), (
                    expected_days, expected_days, 0,
                ))
                self.assertTrue(all(point["open_bugs"] == point["reported"] == 0 for point in data["series"]))
        for query, field in (
            ("days=", "days"), ("days=0", "days"), ("days=91", "days"), ("days=-5", "days"),
            ("days=3.5", "days"), ("days=week", "days"), ("start=2026-12-03", "start"),
        ):
            with self.subTest(query=query):
                response = self.get(f"analytics/trends/?{query}", self.qa)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn(field, response.json()["error"]["details"]["fields"])

    def test_each_successful_qa_pass_is_counted_and_failed_attempts_do_not_inflate_history(self):
        reported = self.post("bugs/", self.qa, REPORT)
        self.assertEqual(reported.status_code, 201, reported.content)
        path = f"bugs/{reported.json()['id']}/"
        for action, actor, payload, expected in (
            ("triage", self.lead, {"severity": "HIGH", "priority": "HIGH", "assignee_id": self.developer.pk}, 200),
            ("start", self.developer, None, 200),
            ("submit-fix", self.developer, FIX, 200),
            ("verify", self.qa, PASS, 200),
            ("reopen", self.qa, REOPEN, 200),
            ("submit-fix", self.developer, FIX, 200),
            ("verify", self.qa, PASS, 409),
            ("verify", self.qa, {**PASS, "fix_attempt": 2}, 200),
        ):
            response = self.post(f"{path}{action}/", actor, payload)
            self.assertEqual(response.status_code, expected, response.content)

        response = self.get("analytics/trends/?days=2", self.lead)
        self.assertEqual(response.status_code, 200, response.content)
        series = response.json()["series"]
        self.assertEqual(
            {name: sum(point[name] for point in series) for name in ("reported", "reopened", "qa_passes")},
            {"reported": 1, "reopened": 1, "qa_passes": 2},
        )
        self.assertEqual(series[-1]["open_bugs"], 0)

    def test_trend_query_budget_stays_one_with_many_events(self):
        as_of = datetime(2026, 12, 9, 10, tzinfo=UTC)
        with self.assertNumQueries(1):
            initial = get_bug_trends(self.project.pk, days=90, as_of=as_of)
        self.assertEqual(initial["series"][-1]["open_bugs"], 0)

        bug = self.make_bug()
        ids = AuditEvent.objects.bulk_create(
            [
                AuditEvent(project=self.project, bug=bug, actor=self.qa, action=AuditAction.BUG_REPORTED)
                for _ in range(1_000)
            ],
            batch_size=250,
        )
        AuditEvent.objects.filter(pk__in=[event.pk for event in ids]).update(
            created_at=as_of - timedelta(hours=1),
        )
        with self.assertNumQueries(1):
            populated = get_bug_trends(self.project.pk, days=90, as_of=as_of)
        self.assertEqual(populated["series"][-1]["reported"], 1_000)
        self.assertEqual(populated["series"][-1]["open_bugs"], 1_000)


class ReleaseStatisticsTests(AnalyticsTestCase):
    def test_groups_releases_and_reuses_independent_verification_with_project_isolation(self):
        planned = self.make_release("1.1.0")
        released = self.make_release("1.0.0", status=ReleaseStatus.RELEASED)
        empty = self.make_release("1.2.0")
        ready = self.make_release("1.3.0")
        Release.objects.create(project=self.other_project, created_by=self.outsider, version="1.0.0")
        self.make_bug(BugStatus.CLOSED, release=released)
        self.make_bug(BugStatus.CLOSED, release=planned)
        self.make_bug(BugStatus.CLOSED, release=planned, verifier=self.developer)
        self.make_bug(BugStatus.IN_PROGRESS, release=planned)
        self.make_bug(BugStatus.CLOSED, release=ready)
        seed_bug(self.other_project, self.outsider, self.developer, BugStatus.NEW, release=planned)

        response = self.get("analytics/releases/", self.qa)
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        self.assertEqual({key: value for key, value in data.items() if key != "results"}, {
            "total_releases": 4, "planned_releases": 3, "released_releases": 1,
        })
        self.assertEqual([item["release_id"] for item in data["results"]], [
            ready.pk, empty.pk, released.pk, planned.pk,
        ])
        releases = {item["release_id"]: item for item in data["results"]}
        for release, expected in (
            (planned, ("BLOCKED", 3, 1, 33.33)),
            (released, ("RELEASED", 1, 1, 100)),
            (empty, ("BLOCKED", 0, 0, 0)),
            (ready, ("READY", 1, 1, 100)),
        ):
            with self.subTest(release=release.pk):
                row = releases[release.pk]
                self.assertEqual((row["version"], row["status"]), (release.version, release.status))
                self.assertEqual(tuple(
                    row[key] for key in ("readiness", "total_bugs", "verified_bugs", "progress_percentage")
                ), expected)

    def test_planned_progress_changes_on_request_after_reopen(self):
        release = self.make_release("1.1.0")
        bug = self.make_bug(BugStatus.CLOSED, release=release)
        row_before = self.get("analytics/releases/", self.lead).json()["results"][0]
        self.assertEqual((row_before["readiness"], row_before["progress_percentage"]), ("READY", 100))

        response = self.post(f"bugs/{bug.pk}/reopen/", self.qa, REOPEN)
        self.assertEqual(response.status_code, 200, response.content)
        row_after = self.get("analytics/releases/", self.lead).json()["results"][0]
        self.assertEqual((row_after["readiness"], row_after["progress_percentage"]), ("BLOCKED", 0))

    def test_release_statistics_query_count_is_constant_as_releases_grow(self):
        with self.assertNumQueries(1):
            empty = get_release_statistics(self.project.pk)
        self.assertEqual(empty, {
            "total_releases": 0, "planned_releases": 0, "released_releases": 0, "results": [],
        })

        Release.objects.bulk_create([
            Release(project=self.project, created_by=self.lead, version=f"1.0.{index}")
            for index in range(50)
        ])
        with self.assertNumQueries(1):
            populated = get_release_statistics(self.project.pk)
        self.assertEqual((populated["total_releases"], len(populated["results"])), (50, 50))


class RecentActivityTests(AnalyticsTestCase):
    def test_activity_is_project_scoped_paginated_and_newest_first(self):
        bug = self.make_bug()
        events = AuditEvent.objects.bulk_create([
            AuditEvent(project=self.project, actor=self.qa, bug=bug, action=AuditAction.BUG_EDITED)
            for _ in range(21)
        ])
        # Deliberately tie the timestamps to exercise the secondary ID ordering.
        AuditEvent.objects.filter(pk__in=[event.pk for event in events]).update(
            created_at=datetime(2026, 12, 9, 8, tzinfo=UTC),
        )
        private_event = AuditEvent.objects.create(
            project=self.other_project, actor=self.outsider, action=AuditAction.RELEASE_CREATED,
        )

        headers = headers_for(self.developer)
        with self.assertNumQueries(5):
            response = self.client.get(f"/api/projects/{self.project.pk}/events/", headers=headers)
        self.assertEqual(response.status_code, 200, response.content)
        first_page = response.json()
        self.assertEqual({key: value for key, value in first_page.items() if key != "results"}, {
            "count": 21, "page": 1, "page_size": 20, "total_pages": 2,
        })
        self.assertEqual([row["id"] for row in first_page["results"]], [event.pk for event in events[:0:-1]])
        self.assertEqual(first_page["results"][0], {
            "id": events[-1].pk,
            "action": "BUG_EDITED",
            "actor_id": self.qa.pk,
            "actor_username": self.qa.username,
            "bug_id": bug.pk,
            "release_id": None,
            "created_at": "2026-12-09T08:00:00Z",
        })

        remaining = self.get("events/?page=2", self.qa)
        self.assertEqual(remaining.status_code, 200, remaining.content)
        self.assertEqual([row["id"] for row in remaining.json()["results"]], [events[0].pk])
        self.assertNotIn(private_event.pk, [row["id"] for row in first_page["results"]])
        for query in ("page=0", "page=3", "page=invalid", "unrecognized=1"):
            with self.subTest(query=query):
                self.assertEqual(self.get(f"events/?{query}", self.lead).status_code, 400)
