from django.conf import settings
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
        ]


class AuditAction(models.TextChoices):
    BUG_REPORTED = "BUG_REPORTED", "Bug reported"
    BUG_EDITED = "BUG_EDITED", "Bug edited"
    BUG_TRIAGED = "BUG_TRIAGED", "Bug triaged"
    BUG_REASSIGNED = "BUG_REASSIGNED", "Bug reassigned"


class AuditEvent(models.Model):
    project = models.ForeignKey("projects.Project", on_delete=models.PROTECT, related_name="audit_events")
    bug = models.ForeignKey(
        Bug,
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
        constraints = [
            models.CheckConstraint(
                condition=models.Q(action__in=AuditAction.values),
                name="tracking_auditevent_valid_action",
            ),
        ]
