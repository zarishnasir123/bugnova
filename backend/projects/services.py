from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from tracking.models import Bug, BugStatus

from .models import Project, ProjectMembership, ProjectRole
from .permissions import require_project_lead


def add_project_member(*, project, user, role):
    membership, _ = _get_or_add_project_member(project=project, user=user, role=role)
    return membership


@transaction.atomic
def _get_or_add_project_member(*, project, user, role):
    if role not in ProjectRole.values:
        raise ValidationError({"role": "Choose a valid project role."})

    membership, created = ProjectMembership.objects.select_for_update().get_or_create(
        project=project,
        user=user,
        defaults={"role": role},
    )
    if not created and membership.is_active:
        raise ProjectConflict("User is already an active member of this project.")
    if not membership.is_active:
        membership.is_active = True
        membership.role = role
        membership.save(update_fields=["is_active", "role"])

    return membership, created


class ProjectConflict(Exception):
    pass


@transaction.atomic
def create_project(*, creator, name, key, description):
    candidate = Project(name=name, key=key, description=description, created_by=creator)
    candidate.clean_fields(exclude={"created_by"})
    project, created = Project.objects.get_or_create(
        key=candidate.key,
        defaults={
            "name": candidate.name,
            "description": candidate.description,
            "created_by": creator,
        },
    )
    if not created:
        raise ProjectConflict("Project key already exists.")

    return add_project_member(project=project, user=creator, role=ProjectRole.LEAD)


@transaction.atomic
def add_team_member(*, actor, project_id, user_id, role):
    project = lock_project_for_lead(actor, project_id)
    user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        raise ValidationError({"user_id": "Active user not found."})
    return _get_or_add_project_member(project=project, user=user, role=role)


@transaction.atomic
def update_team_membership(*, actor, project_id, member_id, changes):
    project = lock_project_for_lead(actor, project_id)
    membership = ProjectMembership.objects.select_related("user").get(project=project, pk=member_id)
    role = changes.get("role", membership.role)
    is_active = changes.get("is_active", membership.is_active)
    if changes.get("is_active") is True and not membership.user.is_active:
        raise ValidationError({"is_active": "The user account is inactive."})

    is_lead = membership.is_active and membership.user.is_active and membership.role == ProjectRole.LEAD
    will_be_lead = is_active and role == ProjectRole.LEAD
    if is_lead and not will_be_lead:
        other_leads = ProjectMembership.objects.filter(
            project=project, role=ProjectRole.LEAD, is_active=True, user__is_active=True,
        ).exclude(pk=membership.pk)
        if not other_leads.exists():
            raise ProjectConflict("A project must keep an active lead.")

    is_developer = membership.is_active and membership.role == ProjectRole.DEVELOPER
    stays_developer = is_active and role == ProjectRole.DEVELOPER
    if is_developer and not stays_developer and _has_unfinished_bugs(project, membership.user_id):
        raise ProjectConflict("Reassign this developer's unfinished bugs first.")

    membership.role = role
    membership.is_active = is_active
    membership.save(update_fields=changes.keys())
    return membership


def lock_project_for_lead(actor, project_id):
    # Serialize changes for this project before checking the actor and its last lead.
    project = lock_project(project_id)
    require_project_lead(actor, project_id)
    return project


def lock_project(project_id):
    return Project.objects.select_for_update().get(pk=project_id)


def _has_unfinished_bugs(project, user_id):
    # Runs under the project lock, like triage and reassignment, so no new bug can be assigned meanwhile.
    return Bug.objects.filter(project=project, assignee_id=user_id).exclude(status=BugStatus.CLOSED).exists()
