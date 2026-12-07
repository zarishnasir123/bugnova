from django.core.exceptions import PermissionDenied

from .models import ProjectMembership, ProjectRole
from .selectors import active_project_memberships


def get_active_membership(user, project_id):
    """Find the user's current active membership for this project."""
    return active_project_memberships(user).filter(project_id=project_id).first()


def require_project_member(user, project_id):
    membership = get_active_membership(user, project_id)
    if membership is None:
        raise ProjectMembership.DoesNotExist
    return membership


def require_project_lead(user, project_id):
    membership = require_project_member(user, project_id)
    if membership.role != ProjectRole.LEAD:
        raise PermissionDenied("Only a project lead can manage memberships.")
    return membership
