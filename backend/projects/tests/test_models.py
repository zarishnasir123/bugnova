from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from projects.models import Project, ProjectMembership, ProjectRole
from projects.services import add_project_member


class ProjectKeyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.creator = get_user_model().objects.create_user(username="project_key_test_user")

    def test_create_stores_uppercase_key_without_surrounding_spaces(self):
        project = Project.objects.create(
            name="E-commerce Website",
            key=" ecom ",
            created_by=self.creator,
        )
        project.refresh_from_db()
        self.assertEqual(project.key, "ECOM")

    def test_case_variant_is_rejected_during_validation_and_save(self):
        Project.objects.create(name="E-commerce Website", key="ECOM", created_by=self.creator)
        duplicate = Project(name="Another Project", key=" ecom ", created_by=self.creator)
        with self.assertRaises(ValidationError) as error:
            duplicate.full_clean()
        self.assertEqual(error.exception.error_dict["key"][0].code, "unique")

        with self.assertRaises(IntegrityError), transaction.atomic():
            Project.objects.create(name="Another Project", key="ecom", created_by=self.creator)

    def test_database_rejects_noncanonical_keys_in_direct_updates(self):
        project = Project.objects.create(name="Learning Platform", key="LMS", created_by=self.creator)
        for key in ("hms", " HMS ", ""):
            with self.subTest(key=key), self.assertRaises(IntegrityError), transaction.atomic():
                Project.objects.filter(pk=project.pk).update(key=key)
        project.refresh_from_db()
        self.assertEqual(project.key, "LMS")


class ProjectMembershipConstraintTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.lead = get_user_model().objects.create_user(username="membership_lead")
        cls.member = get_user_model().objects.create_user(username="membership_member")
        cls.project = Project.objects.create(name="E-commerce", key="ECOM", created_by=cls.lead)

    def test_user_can_have_different_roles_in_different_projects(self):
        second = Project.objects.create(name="Learning Platform", key="LMS", created_by=self.lead)
        add_project_member(project=self.project, user=self.member, role=ProjectRole.DEVELOPER)
        add_project_member(project=second, user=self.member, role=ProjectRole.LEAD)

        self.assertEqual(self.project.members.get(), self.member)
        self.assertEqual(
            self.member.project_memberships.get(project=self.project).role,
            ProjectRole.DEVELOPER,
        )
        self.assertEqual(self.member.project_memberships.get(project=second).role, ProjectRole.LEAD)

    def test_database_prevents_duplicate_memberships_even_when_inactive(self):
        ProjectMembership.objects.create(
            project=self.project, user=self.member, role=ProjectRole.QA, is_active=False,
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProjectMembership.objects.create(
                project=self.project, user=self.member, role=ProjectRole.DEVELOPER,
            )

    def test_database_rejects_an_unknown_role(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProjectMembership.objects.create(project=self.project, user=self.member, role="OWNER")
