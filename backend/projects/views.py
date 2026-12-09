from functools import wraps

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods

from accounts.authentication import require_access_token
from config.api import api_error, read_json_object, validation_error

from .models import Project, ProjectMembership
from .permissions import require_project_lead, require_project_member
from .selectors import active_project_memberships, team_members
from .services import ProjectConflict, add_team_member, create_project, update_team_membership
from .validators import (
    validate_add_member,
    validate_membership_filter,
    validate_membership_update,
    validate_project_data,
)


def _project_errors(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        try:
            return view(*args, **kwargs)
        except (Project.DoesNotExist, ProjectMembership.DoesNotExist):
            return api_error("NOT_FOUND", "Project or membership not found.", status=404)
        except PermissionDenied as error:
            return api_error("FORBIDDEN", str(error), status=403)
        except ValidationError as error:
            return validation_error(error.message_dict)
        except ProjectConflict as error:
            return api_error("CONFLICT", str(error), status=409)

    return wrapped


@csrf_exempt
@require_http_methods(["GET", "POST"])
@never_cache
@require_access_token
@_project_errors
def project_collection(request):
    if request.method == "GET":
        memberships = active_project_memberships(request.user).order_by("project_id")
        projects = [_project_summary(membership) for membership in memberships]
        return JsonResponse({"count": len(projects), "projects": projects})

    data, error = read_json_object(request)
    if error is not None:
        return error
    membership = create_project(creator=request.user, **validate_project_data(data))
    return JsonResponse(_project_data(membership), status=201)


@require_GET
@never_cache
@require_access_token
@_project_errors
def project_detail(request, project_id):
    membership = require_project_member(request.user, project_id)
    return JsonResponse(_project_data(membership))


@csrf_exempt
@require_http_methods(["GET", "POST"])
@never_cache
@require_access_token
@_project_errors
def member_collection(request, project_id):
    if request.method == "GET":
        is_active = validate_membership_filter(request.GET.get("is_active", "true"))
        permission_check = require_project_member if is_active else require_project_lead
        permission_check(request.user, project_id)
        members = team_members(project_id, is_active=is_active)
        return JsonResponse({"members": [_member_data(member) for member in members]})

    require_project_lead(request.user, project_id)
    data, error = read_json_object(request)
    if error is not None:
        return error
    membership, created = add_team_member(
        actor=request.user, project_id=project_id, **validate_add_member(data),
    )
    return JsonResponse(_member_summary(membership), status=201 if created else 200)


@csrf_exempt
@require_http_methods(["PATCH"])
@never_cache
@require_access_token
@_project_errors
def member_detail(request, project_id, member_id):
    require_project_lead(request.user, project_id)
    data, error = read_json_object(request)
    if error is not None:
        return error
    membership = update_team_membership(
        actor=request.user,
        project_id=project_id,
        member_id=member_id,
        changes=validate_membership_update(data),
    )
    return JsonResponse(_member_data(membership))


def _project_summary(membership):
    project = membership.project
    return {
        "id": project.pk,
        "name": project.name,
        "key": project.key,
        "my_role": membership.role,
    }


def _project_data(membership):
    project = membership.project
    return {
        **_project_summary(membership),
        "description": project.description,
        "created_by": project.created_by_id,
    }


def _member_summary(membership):
    return {
        "id": membership.pk,
        "project_id": membership.project_id,
        "user_id": membership.user_id,
        "username": membership.user.username,
        "role": membership.role,
        "is_active": membership.is_active,
    }


def _member_data(membership):
    return {**_member_summary(membership), "joined_at": membership.joined_at}
