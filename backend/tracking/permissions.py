from django.core.exceptions import PermissionDenied

from projects.models import ProjectRole


def require_assigned_developer(membership, bug, actor):
    if membership.role != ProjectRole.DEVELOPER or bug.assignee_id != actor.pk:
        raise PermissionDenied("Only the assigned developer can take this action.")


def require_workflow_role(membership, *roles):
    if membership.role not in roles:
        raise PermissionDenied("This action requires a project role of " + " or ".join(roles) + ".")


def require_independent_verifier(bug, actor):
    if bug.fix_submitted_by_id == actor.pk:
        raise PermissionDenied("You cannot verify your own fix.")
