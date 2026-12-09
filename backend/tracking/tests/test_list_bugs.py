from django.contrib.auth import get_user_model
from django.core.serializers.json import DjangoJSONEncoder
from django.test import TestCase
from django.utils import timezone

from accounts.test_helpers import issue_access_token
from projects.models import ProjectMembership, ProjectRole
from projects.services import add_project_member, create_project
from tracking.models import Bug, BugPriority, BugSeverity, BugStatus


def bug_fields(title, description="Details"):
    return {
        "title": title,
        "description": description,
        "steps_to_reproduce": "Steps",
        "expected_result": "Expected",
        "actual_result": "Actual",
    }


class ListBugsApiTests(TestCase):
    """ECOM: ahmed (LEAD), bilal (DEVELOPER), sara (QA) and two bugs. hamza leads PRIVATE with one bug."""

    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.ahmed = users.create_user(username="ahmed")
        cls.bilal = users.create_user(username="bilal")
        cls.sara = users.create_user(username="sara")
        cls.hamza = users.create_user(username="hamza")
        cls.project = create_project(creator=cls.ahmed, name="E-commerce", key="ECOM", description="").project
        add_project_member(project=cls.project, user=cls.bilal, role=ProjectRole.DEVELOPER)
        add_project_member(project=cls.project, user=cls.sara, role=ProjectRole.QA)
        other_project = create_project(creator=cls.hamza, name="Private project", key="PRIVATE", description="").project

        cls.new_bug = Bug.objects.create(
            project=cls.project, reporter=cls.sara, **bug_fields("Unable to add product to cart"),
        )
        cls.triaged_bug = Bug.objects.create(
            project=cls.project,
            reporter=cls.ahmed,
            **bug_fields("Login API returns error"),
            status=BugStatus.TRIAGED,
            severity=BugSeverity.HIGH,
            priority=BugPriority.URGENT,
            assignee=cls.bilal,
        )
        Bug.objects.create(project=other_project, reporter=cls.hamza, **bug_fields("Private login bug"))

    def list_bugs(self, actor, query="", project=None):
        headers = {"Authorization": f"Bearer {issue_access_token(actor)}"} if actor else {}
        return self.client.get(f"/api/projects/{(project or self.project).pk}/bugs/{query}", headers=headers)

    def ids(self, response):
        return [bug["id"] for bug in response.json()["results"]]

    def test_returns_this_project_bugs_newest_first(self):
        response = self.list_bugs(self.sara)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "count": 2,
            "page": 1,
            "page_size": 20,
            "total_pages": 1,
            "results": [
                {
                    "id": self.triaged_bug.pk,
                    "title": "Login API returns error",
                    "status": "TRIAGED",
                    "severity": "HIGH",
                    "priority": "URGENT",
                    "assignee_id": self.bilal.pk,
                    "assignee_username": "bilal",
                    "fix_attempt": 0,
                    "created_at": DjangoJSONEncoder().default(self.triaged_bug.created_at),
                },
                {
                    "id": self.new_bug.pk,
                    "title": "Unable to add product to cart",
                    "status": "NEW",
                    "severity": None,
                    "priority": None,
                    "assignee_id": None,
                    "assignee_username": None,
                    "fix_attempt": 0,
                    "created_at": DjangoJSONEncoder().default(self.new_bug.created_at),
                },
            ],
        })

    def test_every_member_role_can_list(self):
        for actor in (self.ahmed, self.bilal, self.sara):
            with self.subTest(actor=actor.username):
                response = self.list_bugs(actor)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["count"], 2)

    def test_project_without_bugs_returns_an_empty_page(self):
        empty = create_project(creator=self.ahmed, name="Learning Platform", key="LMS", description="").project
        response = self.list_bugs(self.ahmed, project=empty)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"count": 0, "page": 1, "page_size": 20, "total_pages": 1, "results": []})

    def test_outsiders_inactive_members_and_guests_cannot_list(self):
        ProjectMembership.objects.filter(project=self.project, user=self.sara).update(is_active=False)
        self.assertEqual(self.list_bugs(self.hamza).status_code, 404)
        self.assertEqual(self.list_bugs(self.sara).status_code, 404)
        self.assertEqual(self.list_bugs(None).status_code, 401)

    def test_filters_combine_with_and(self):
        for query, expected in (
            ("?status=TRIAGED", [self.triaged_bug.pk]),
            ("?severity=HIGH", [self.triaged_bug.pk]),
            ("?priority=URGENT", [self.triaged_bug.pk]),
            (f"?assignee_id={self.bilal.pk}", [self.triaged_bug.pk]),
            ("?status=NEW", [self.new_bug.pk]),
            (f"?status=NEW&assignee_id={self.bilal.pk}", []),
            ("?status=&severity=", [self.triaged_bug.pk, self.new_bug.pk]),  # empty value = no filter
        ):
            with self.subTest(query=query):
                response = self.list_bugs(self.sara, query)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.ids(response), expected)
                self.assertEqual(response.json()["count"], len(expected))

    def test_search_matches_title_or_description_ignoring_case(self):
        checkout = Bug.objects.create(
            project=self.project, reporter=self.sara, **bug_fields("Payment fails", "Checkout page crashes"),
        )
        # PRIVATE also has a "login" bug, but the search never leaves the requested project.
        self.assertEqual(self.ids(self.list_bugs(self.sara, "?search=LOGIN")), [self.triaged_bug.pk])
        self.assertEqual(self.ids(self.list_bugs(self.sara, "?search=checkout")), [checkout.pk])

    def test_pages_hold_20_bugs_and_ties_break_by_id(self):
        Bug.objects.bulk_create(
            Bug(project=self.project, reporter=self.sara, **bug_fields(f"Bug {number}")) for number in range(23)
        )
        # Give every bug the same created_at, so only the ID tie-breaker decides the order.
        Bug.objects.filter(project=self.project).update(created_at=timezone.now())
        newest_first = list(Bug.objects.filter(project=self.project).order_by("-id").values_list("id", flat=True))

        first = self.list_bugs(self.sara, "?page=1").json()
        second = self.list_bugs(self.sara, "?page=2").json()
        self.assertEqual((first["count"], first["total_pages"], len(first["results"])), (25, 2, 20))
        self.assertEqual((second["page"], len(second["results"])), (2, 5))
        self.assertEqual([bug["id"] for bug in first["results"] + second["results"]], newest_first)

    def test_invalid_query_parameters_return_400(self):
        for query, field in (
            ("?status=DONE", "status"),
            ("?severity=EXTREME", "severity"),
            ("?priority=SOON", "priority"),
            ("?assignee_id=abc", "assignee_id"),
            ("?page=0", "page"),
            ("?page=two", "page"),
            ("?page=2", "page"),  # only one page exists
            ("?search=%00", "search"),
            ("?sort=title", "sort"),
        ):
            with self.subTest(query=query):
                response = self.list_bugs(self.sara, query)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(set(response.json()["error"]["details"]["fields"]), {field})

    def test_query_count_does_not_grow_with_bugs(self):
        headers = {"Authorization": f"Bearer {issue_access_token(self.sara)}"}
        # Throttle, token session, membership, count and one joined page query.
        with self.assertNumQueries(5):
            self.client.get(f"/api/projects/{self.project.pk}/bugs/", headers=headers)
