from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models


class BugStatus(models.TextChoices):
    NEW = "NEW", "New"
    TRIAGED = "TRIAGED", "Triaged"
    IN_PROGRESS = "IN_PROGRESS", "In Progress"
    READY_FOR_QA = "READY_FOR_QA", "Ready for QA"
    CLOSED = "CLOSED", "Closed"


class BugSeverity(models.TextChoices):
    CRITICAL = "CRITICAL", "Critical"
    HIGH = "HIGH", "High"
    MEDIUM = "MEDIUM", "Medium"
    LOW = "LOW", "Low"


class BugPriority(models.TextChoices):
    URGENT = "URGENT", "Urgent"
    HIGH = "HIGH", "High"
    NORMAL = "NORMAL", "Normal"
    LOW = "LOW", "Low"


RELEASE_VERSION_PATTERN = r"\A(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\Z"


class ReleaseStatus(models.TextChoices):
    PLANNED = "PLANNED", "Planned"
    RELEASED = "RELEASED", "Released"


class Release(models.Model):
    project = models.ForeignKey("projects.Project", on_delete=models.PROTECT, related_name="releases")
    version = models.CharField(
        max_length=50,
        validators=[RegexValidator(RELEASE_VERSION_PATTERN, "Use major.minor.patch format, for example 1.1.0.")],
    )
    description = models.TextField(blank=True, default="")
    status = models.CharField(max_length=8, choices=ReleaseStatus.choices, default=ReleaseStatus.PLANNED)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_releases",
    )
    released_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="approved_releases",
    )
    released_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["project", "version"], name="unique_project_release_version"),
            models.CheckConstraint(
                condition=(
                    models.Q(status=ReleaseStatus.PLANNED, released_by__isnull=True, released_at__isnull=True)
                    | models.Q(status=ReleaseStatus.RELEASED, released_by__isnull=False, released_at__isnull=False)
                ),
                name="tracking_release_approval_matches_status",
            ),
        ]


class Bug(models.Model):
    project = models.ForeignKey("projects.Project", on_delete=models.PROTECT, related_name="bugs")
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="reported_bugs",
    )
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assigned_bugs",
    )
    target_release = models.ForeignKey(
        Release,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="bugs",
    )
    regression_of = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="regressions",
    )
    title = models.CharField(max_length=200)
    description = models.TextField()
    steps_to_reproduce = models.TextField()
    expected_result = models.TextField()
    actual_result = models.TextField()
    status = models.CharField(
        max_length=20,
        choices=BugStatus.choices,
        default=BugStatus.NEW,
    )
    # An empty string means "not triaged yet"; the API shows it as null.
    severity = models.CharField(max_length=10, choices=BugSeverity.choices, blank=True)
    priority = models.CharField(max_length=10, choices=BugPriority.choices, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    fix_summary = models.TextField(blank=True, default="")
    verification_instructions = models.TextField(blank=True, default="")
    fix_attempt = models.PositiveIntegerField(default=0)
    fix_submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="submitted_bug_fixes",
    )
    fix_submitted_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="verified_bugs",
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_attempt = models.PositiveIntegerField(null=True, blank=True)
    verification_notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=BugStatus.values),
                name="tracking_bug_valid_status",
            ),
            models.CheckConstraint(
                condition=models.Q(severity__in=[*BugSeverity.values, ""]),
                name="tracking_bug_valid_severity",
            ),
            models.CheckConstraint(
                condition=models.Q(priority__in=[*BugPriority.values, ""]),
                name="tracking_bug_valid_priority",
            ),
            models.CheckConstraint(
                # Only a NEW bug may be missing its triage data.
                condition=(
                    models.Q(status=BugStatus.NEW)
                    | (~models.Q(severity="") & ~models.Q(priority="") & models.Q(assignee__isnull=False))
                ),
                name="tracking_bug_triaged_fields_set",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(status__in=[BugStatus.READY_FOR_QA, BugStatus.CLOSED])
                    | (
                        models.Q(fix_attempt__gt=0, fix_submitted_by__isnull=False, fix_submitted_at__isnull=False)
                        & ~models.Q(fix_summary="")
                        & ~models.Q(verification_instructions="")
                    )
                ),
                name="tracking_bug_reviewable_fix",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(status=BugStatus.CLOSED)
                    | (
                        models.Q(
                            verified_by__isnull=False,
                            verified_at__isnull=False,
                            verified_attempt__isnull=False,
                            verified_attempt=models.F("fix_attempt"),
                        )
                        & ~models.Q(verification_notes="")
                    )
                ),
                name="tracking_bug_closed_verification",
            ),
        ]


class Comment(models.Model):
    bug = models.ForeignKey(Bug, on_delete=models.PROTECT, related_name="comments")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="bug_comments",
    )
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class AuditAction(models.TextChoices):
    BUG_REPORTED = "BUG_REPORTED", "Bug reported"
    BUG_EDITED = "BUG_EDITED", "Bug edited"
    BUG_TRIAGED = "BUG_TRIAGED", "Bug triaged"
    BUG_REASSIGNED = "BUG_REASSIGNED", "Bug reassigned"
    WORK_STARTED = "WORK_STARTED", "Work started"
    FIX_SUBMITTED = "FIX_SUBMITTED", "Fix submitted"
    QA_PASSED = "QA_PASSED", "QA passed"
    QA_FAILED = "QA_FAILED", "QA failed"
    BUG_REOPENED = "BUG_REOPENED", "Bug reopened"
    RELEASE_CREATED = "RELEASE_CREATED", "Release created"
    RELEASE_SCOPE_CHANGED = "RELEASE_SCOPE_CHANGED", "Release scope changed"
    RELEASE_APPROVED = "RELEASE_APPROVED", "Release approved"


class AuditEvent(models.Model):
    project = models.ForeignKey("projects.Project", on_delete=models.PROTECT, related_name="audit_events")
    bug = models.ForeignKey(
        Bug,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="audit_events",
    )
    release = models.ForeignKey(
        Release,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="audit_events",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="audit_events",
    )
    action = models.CharField(max_length=30, choices=AuditAction.choices)
    previous_values = models.JSONField(default=dict, blank=True)
    new_values = models.JSONField(default=dict, blank=True)
    reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["project", "-created_at", "-id"], name="audit_project_recent_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(action__in=AuditAction.values),
                name="tracking_auditevent_valid_action",
            ),
        ]
