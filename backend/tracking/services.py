from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from projects.models import ProjectMembership, ProjectRole
from projects.services import lock_project_for_lead

from .models import AuditAction, AuditEvent, Bug, BugStatus


class BugConflict(Exception):
    pass


@transaction.atomic
def report_bug(*, reporter, project, fields):
    bug = Bug.objects.create(project=project, reporter=reporter, **fields)
    AuditEvent.objects.create(
        project=project,
        bug=bug,
        actor=reporter,
        action=AuditAction.BUG_REPORTED,
        new_values={"title": bug.title, "status": bug.status},
    )
    return bug


@transaction.atomic
def update_bug_report(*, editor, membership, bug_id, changes):
    # Lock the bug row, so two edits of one report (and, later, a triage) run one after another.
    bug = Bug.objects.select_for_update().get(pk=bug_id, project_id=membership.project_id)
    if bug.reporter_id != editor.pk and membership.role != ProjectRole.LEAD:
        raise PermissionDenied("Only the reporter or a project lead can edit this bug report.")
    if bug.status != BugStatus.NEW:
        raise BugConflict("Only a NEW bug report can be edited.")

    previous = {field: getattr(bug, field) for field, value in changes.items() if getattr(bug, field) != value}
    if not previous:
        return bug  # Nothing changed: no write and no audit event.

    for field in previous:
        setattr(bug, field, changes[field])
    bug.save(update_fields=[*previous, "updated_at"])
    AuditEvent.objects.create(
        project_id=bug.project_id,
        bug=bug,
        actor=editor,
        action=AuditAction.BUG_EDITED,
        previous_values=previous,
        new_values={field: changes[field] for field in previous},
    )
    return bug


@transaction.atomic
def triage_bug(*, lead, project_id, bug_id, severity, priority, assignee_id):
    # Part E convention: lock the project row, then re-check the lead. Membership changes take the
    # same lock, so Bilal cannot be deactivated halfway through being assigned.
    project = lock_project_for_lead(lead, project_id)
    bug = Bug.objects.select_for_update().get(pk=bug_id, project=project)
    if bug.status != BugStatus.NEW:
        raise BugConflict("Only a NEW bug can be triaged.")
    assignee = _active_developer(project, assignee_id)

    previous = {
        "status": bug.status,
        "severity": bug.severity or None,
        "priority": bug.priority or None,
        "assignee_id": bug.assignee_id,
    }
    bug.severity = severity
    bug.priority = priority
    bug.assignee = assignee
    bug.status = BugStatus.TRIAGED
    bug.save(update_fields=["severity", "priority", "assignee", "status", "updated_at"])
    AuditEvent.objects.create(
        project=project,
        bug=bug,
        actor=lead,
        action=AuditAction.BUG_TRIAGED,
        previous_values=previous,
        new_values={"status": bug.status, "severity": severity, "priority": priority, "assignee_id": assignee.pk},
    )
    return bug


@transaction.atomic
def reassign_bug(*, lead, project_id, bug_id, assignee_id, reason):
    project = lock_project_for_lead(lead, project_id)
    bug = Bug.objects.select_for_update().get(pk=bug_id, project=project)
    if bug.status not in (BugStatus.TRIAGED, BugStatus.IN_PROGRESS):
        raise BugConflict("Only a TRIAGED or IN_PROGRESS bug can be reassigned.")
    if bug.assignee_id == assignee_id:
        raise BugConflict("The bug is already assigned to this developer.")
    assignee = _active_developer(project, assignee_id)

    previous = {"assignee_id": bug.assignee_id, "status": bug.status}
    bug.assignee = assignee
    # The new developer starts the work again, so an IN_PROGRESS bug goes back to TRIAGED.
    bug.status = BugStatus.TRIAGED
    bug.save(update_fields=["assignee", "status", "updated_at"])
    AuditEvent.objects.create(
        project=project,
        bug=bug,
        actor=lead,
        action=AuditAction.BUG_REASSIGNED,
        previous_values=previous,
        new_values={"assignee_id": assignee.pk, "status": bug.status},
        reason=reason,
    )
    return bug


def _active_developer(project, user_id):
    membership = ProjectMembership.objects.select_related("user").filter(
        project=project, user_id=user_id, role=ProjectRole.DEVELOPER, is_active=True, user__is_active=True,
    ).first()
    if membership is None:
        raise ValidationError({"assignee_id": "Choose an active developer of this project."})
    return membership.user
