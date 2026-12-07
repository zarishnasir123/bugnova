from django.conf import settings
from django.db import models
from django.db.models.functions import Trim, Upper


class Project(models.Model):
    name = models.CharField(max_length=200)
    key = models.CharField(max_length=12, unique=True)
    description = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    members = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        through="ProjectMembership",
        related_name="member_projects",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(key=Upper(Trim("key"))) & ~models.Q(key=""),
                name="projects_project_key_normalized",
            ),
        ]

    def clean_fields(self, exclude=None):
        if "key" not in (exclude or ()):
            self._normalize_key()
        super().clean_fields(exclude=exclude)

    def save(self, *, update_fields=None, **kwargs):
        if update_fields is not None:
            update_fields = frozenset(update_fields)
        if update_fields is None or "key" in update_fields:
            self._normalize_key()
        super().save(update_fields=update_fields, **kwargs)

    def _normalize_key(self):
        key = self.__dict__.get("key")
        if isinstance(key, str):
            self.key = key.strip().upper()


class ProjectRole(models.TextChoices):
    LEAD = "LEAD", "Lead"
    DEVELOPER = "DEVELOPER", "Developer"
    QA = "QA", "QA"


class ProjectMembership(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="project_memberships",
    )
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=9, choices=ProjectRole.choices)
    is_active = models.BooleanField(default=True)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["project", "user"],
                name="unique_project_membership",
            ),
            models.CheckConstraint(
                condition=models.Q(role__in=ProjectRole.values),
                name="projects_membership_valid_role",
            ),
        ]
