from datetime import datetime

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from projects.models import ProjectMembership, ProjectRole
from projects.permissions import require_project_member
from projects.services import lock_project, lock_project_for_lead

from .models import AuditAction, AuditEvent, Bug, BugStatus, Comment, Release, ReleaseStatus
from .permissions import (
    require_assigned_developer,
    require_independent_verifier,
    require_workflow_role,
)
from .selectors import evaluate_release_readiness, get_release_details


class BugConflict(Exception):
    pass


class ReleaseConflict(Exception):
    pass


class ReleaseNotReady(ReleaseConflict):
    def __init__(self, readiness):
        self.blockers = readiness["blockers"]
        message = (
            "Release contains unverified bugs."
            if readiness["total_bugs"]
            else "Release must include at least one bug."
        )
        super().__init__(message)


@transaction.atomic
def create_release(*, actor, project_id, version, description):
    project = lock_project_for_lead(actor, project_id)
    release, created = Release.objects.get_or_create(
        project=project,
        version=version,
        defaults={"description": description, "created_by": actor},
    )
    if not created:
        raise ReleaseConflict("This release version already exists for the project.")

    AuditEvent.objects.create(
        project=project,
        release=release,
        actor=actor,
        action=AuditAction.RELEASE_CREATED,
        new_values={"version": release.version, "status": release.status},
    )
    return release


@transaction.atomic
def change_release_scope(*, actor, project_id, bug_id, target_release_id, reason):
    project = lock_project_for_lead(actor, project_id)
    bug = _lock_bug(project.pk, bug_id)
    previous_release_id = bug.target_release_id
    if previous_release_id == target_release_id:
        return bug
    _require_unreleased_bug(bug)

    if target_release_id is not None:
        target = get_release_details(project.pk, target_release_id)
        if target.status == ReleaseStatus.RELEASED:
            raise ReleaseConflict("Bugs cannot be added to a released version.")

    bug.target_release_id = target_release_id
    bug.save(update_fields=["target_release", "updated_at"])
    AuditEvent.objects.create(
        project=project,
        bug=bug,
        release_id=target_release_id if target_release_id is not None else previous_release_id,
        actor=actor,
        action=AuditAction.RELEASE_SCOPE_CHANGED,
        previous_values={"target_release_id": previous_release_id},
        new_values={"target_release_id": target_release_id},
        reason=reason,
    )
    return bug


@transaction.atomic
def approve_release(*, actor, project_id, release_id):
    project = lock_project_for_lead(actor, project_id)
    release = get_release_details(project.pk, release_id)
    if release.status == ReleaseStatus.RELEASED:
        raise ReleaseConflict("This version has already been released.")

    readiness = evaluate_release_readiness(release)
    if not readiness["can_release"]:
        raise ReleaseNotReady(readiness)

    release.status = ReleaseStatus.RELEASED
    release.released_by = actor
    release.released_at = timezone.now()
    release.save(update_fields=["status", "released_by", "released_at", "updated_at"])
    AuditEvent.objects.create(
        project=project,
        release=release,
        actor=actor,
        action=AuditAction.RELEASE_APPROVED,
        previous_values={"status": ReleaseStatus.PLANNED},
        new_values={
            "status": release.status,
            "released_by_id": release.released_by_id,
            "released_at": release.released_at.isoformat(),
        },
    )
    return release


@transaction.atomic
def report_bug(*, reporter, project, fields):
    _lock_membership(reporter, project.pk)
    regression_of_id = fields.get("regression_of_id")
    if regression_of_id is not None and not Bug.objects.filter(
        pk=regression_of_id,
        project=project,
        target_release__project=project,
        target_release__status=ReleaseStatus.RELEASED,
    ).exists():
        raise ValidationError({"regression_of_id": "Choose a released bug from this project."})

    bug = Bug.objects.create(project=project, reporter=reporter, **fields)
    recorded_fields = {"title": bug.title, "status": bug.status}
    if regression_of_id is not None:
        recorded_fields["regression_of_id"] = regression_of_id
    AuditEvent.objects.create(
        project=project,
        bug=bug,
        actor=reporter,
        action=AuditAction.BUG_REPORTED,
        new_values=recorded_fields,
    )
    return bug


@transaction.atomic
def update_bug_report(*, editor, membership, bug_id, changes):
    membership = _lock_membership(editor, membership.project_id)
    bug = _lock_bug(membership.project_id, bug_id)
    if bug.reporter_id != editor.pk and membership.role != ProjectRole.LEAD:
        raise PermissionDenied("Only the reporter or a project lead can edit this bug report.")
    _require_unreleased_bug(bug)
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
    bug = _lock_bug(project.pk, bug_id)
    _require_unreleased_bug(bug)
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
    bug = _lock_bug(project.pk, bug_id)
    _require_unreleased_bug(bug)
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


@transaction.atomic
def start_bug(*, actor, project_id, bug_id):
    membership = _lock_membership(actor, project_id)
    bug = _lock_bug(project_id, bug_id)
    require_assigned_developer(membership, bug, actor)
    _require_unreleased_bug(bug)
    if bug.status != BugStatus.TRIAGED:
        raise BugConflict("Only a TRIAGED bug can be started.")

    changes = {"status": BugStatus.IN_PROGRESS}
    if bug.started_at is None:
        changes["started_at"] = timezone.now()
    return _record_workflow(bug, actor, AuditAction.WORK_STARTED, changes, context_fields=("assignee_id",))


@transaction.atomic
def submit_fix(*, actor, project_id, bug_id, fix_summary, verification_instructions):
    membership = _lock_membership(actor, project_id)
    bug = _lock_bug(project_id, bug_id)
    require_assigned_developer(membership, bug, actor)
    _require_unreleased_bug(bug)
    if bug.status != BugStatus.IN_PROGRESS:
        raise BugConflict("Only an IN_PROGRESS bug can receive a fix.")

    return _record_workflow(bug, actor, AuditAction.FIX_SUBMITTED, {
        "status": BugStatus.READY_FOR_QA,
        "fix_attempt": bug.fix_attempt + 1,
        "fix_summary": fix_summary,
        "verification_instructions": verification_instructions,
        "fix_submitted_by_id": actor.pk,
        "fix_submitted_at": timezone.now(),
    })


@transaction.atomic
def verify_fix(*, actor, project_id, bug_id, result, fix_attempt, notes):
    membership = _lock_membership(actor, project_id)
    bug = _lock_bug(project_id, bug_id)
    require_workflow_role(membership, ProjectRole.QA)
    require_independent_verifier(bug, actor)
    _require_unreleased_bug(bug)
    if bug.status != BugStatus.READY_FOR_QA:
        raise BugConflict("Only a READY_FOR_QA bug can be verified.")
    if fix_attempt != bug.fix_attempt:
        raise BugConflict("Fix attempt has changed. Retrieve and verify the latest fix.")

    if result == "FAIL":
        return _record_workflow(
            bug, actor, AuditAction.QA_FAILED, {"status": BugStatus.IN_PROGRESS},
            reason=notes, context_fields=("fix_attempt",),
        )
    if result != "PASS":
        raise ValidationError({"result": "Choose PASS or FAIL."})
    return _record_workflow(bug, actor, AuditAction.QA_PASSED, {
        "status": BugStatus.CLOSED,
        "verified_by_id": actor.pk,
        "verified_at": timezone.now(),
        "verified_attempt": fix_attempt,
        "verification_notes": notes,
    }, reason=notes, context_fields=("fix_attempt",))


@transaction.atomic
def reopen_bug(*, actor, project_id, bug_id, reason, assignee_id=None):
    membership = _lock_membership(actor, project_id)
    bug = _lock_bug(project_id, bug_id)
    require_workflow_role(membership, ProjectRole.QA, ProjectRole.LEAD)
    if assignee_id is not None:
        require_workflow_role(membership, ProjectRole.LEAD)
    _require_unreleased_bug(bug)
    if bug.status != BugStatus.CLOSED:
        raise BugConflict("Only a CLOSED bug can be reopened.")

    changes = {
        "status": BugStatus.IN_PROGRESS,
        "verified_by_id": None,
        "verified_at": None,
        "verified_attempt": None,
        "verification_notes": "",
    }
    if assignee_id is not None:
        changes["assignee_id"] = _active_developer(membership.project, assignee_id).pk
    elif not _developer_memberships(membership.project, bug.assignee_id).exists():
        raise BugConflict("A project lead must choose an active developer before reopening this bug.")
    return _record_workflow(
        bug, actor, AuditAction.BUG_REOPENED, changes, reason=reason,
        context_fields=("fix_attempt",),
    )


@transaction.atomic
def add_comment(*, actor, project_id, bug_id, body):
    _lock_membership(actor, project_id)
    bug = _lock_bug(project_id, bug_id)
    return Comment.objects.create(bug=bug, author=actor, body=body)


def _lock_membership(actor, project_id):
    # Membership and assignment changes use the same project row lock.
    lock_project(project_id)
    return require_project_member(actor, project_id)


def _lock_bug(project_id, bug_id):
    return Bug.objects.select_for_update().get(pk=bug_id, project_id=project_id)


def _require_unreleased_bug(bug):
    if bug.target_release_id is not None and bug.target_release.status == ReleaseStatus.RELEASED:
        raise BugConflict("A bug in a released version cannot be changed.")


def _record_workflow(bug, actor, action, changes, *, reason="", context_fields=()):
    fields = (*changes, *context_fields)
    previous = _audit_values(bug, fields)
    for field, value in changes.items():
        setattr(bug, field, value)
    bug.save(update_fields=[*changes, "updated_at"])
    AuditEvent.objects.create(
        project_id=bug.project_id,
        bug=bug,
        actor=actor,
        action=action,
        previous_values=previous,
        new_values=_audit_values(bug, fields),
        reason=reason,
    )
    return bug


def _audit_values(bug, fields):
    values = {}
    for field in fields:
        value = getattr(bug, field)
        values[field] = value.isoformat() if isinstance(value, datetime) else value
    return values


def _developer_memberships(project, user_id):
    return ProjectMembership.objects.filter(
        project=project, user_id=user_id, role=ProjectRole.DEVELOPER, is_active=True, user__is_active=True,
    )


def _active_developer(project, user_id):
    membership = _developer_memberships(project, user_id).select_related("user").first()
    if membership is None:
        raise ValidationError({"assignee_id": "Choose an active developer of this project."})
    return membership.user
