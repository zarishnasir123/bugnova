from django.db.models import Q

from .models import ProjectMembership


def active_project_memberships(user):
    return ProjectMembership.objects.filter(
        user=user, is_active=True, user__is_active=True,
    ).select_related("project")


def team_members(project_id, *, is_active):
    # Every membership is in exactly one list. A membership whose account is
    # deactivated is inactive, so leads can still find and update it.
    if is_active:
        condition = Q(is_active=True, user__is_active=True)
    else:
        condition = Q(is_active=False) | Q(user__is_active=False)
    memberships = ProjectMembership.objects.filter(condition, project_id=project_id)
    return memberships.select_related("user").order_by("id")
