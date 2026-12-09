from functools import wraps

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import EmptyPage, Paginator
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from accounts.authentication import require_access_token
from config.api import read_json_object
from projects.models import Project, ProjectMembership, ProjectRole
from projects.permissions import require_project_member

from .models import Bug
from .selectors import project_bug, project_bugs
from .services import BugConflict, reassign_bug, report_bug, triage_bug, update_bug_report
from .validators import (
    validate_assignment,
    validate_bug_filters,
    validate_bug_report,
    validate_bug_update,
    validate_triage,
)

BUG_PAGE_SIZE = 20


def _bug_errors(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        try:
            return view(*args, **kwargs)
        except (Project.DoesNotExist, ProjectMembership.DoesNotExist):
            return JsonResponse({"error": "Project not found."}, status=404)
        except Bug.DoesNotExist:
            return JsonResponse({"error": "Bug not found."}, status=404)
        except PermissionDenied as error:
            return JsonResponse({"error": str(error)}, status=403)
        except ValidationError as error:
            return JsonResponse({"errors": error.message_dict}, status=400)
        except BugConflict as error:
            return JsonResponse({"error": str(error)}, status=409)

    return wrapped


def _require_lead(user, project_id, message):
    # Role before body: a Developer gets 403 even if the body is also invalid.
    membership = require_project_member(user, project_id)
    if membership.role != ProjectRole.LEAD:
        raise PermissionDenied(message)


@csrf_exempt
@require_http_methods(["GET", "POST"])
@never_cache
@require_access_token
@_bug_errors
def bug_collection(request, project_id):
    # Check membership first, so outsiders learn nothing about the bugs or the validation rules.
    membership = require_project_member(request.user, project_id)
    if request.method == "GET":
        filters, page_number = validate_bug_filters(request.GET)
        page = _bug_page(project_bugs(project_id, **filters), page_number)
        return JsonResponse({
            "count": page.paginator.count,
            "page": page.number,
            "page_size": BUG_PAGE_SIZE,
            "total_pages": page.paginator.num_pages,
            "results": [_bug_list_item(bug) for bug in page],
        })

    data, error = read_json_object(request)
    if error is not None:
        return error

    bug = report_bug(reporter=request.user, project=membership.project, fields=validate_bug_report(data))
    return JsonResponse(_bug_data(bug), status=201)


@csrf_exempt
@require_http_methods(["GET", "PATCH"])
@never_cache
@require_access_token
@_bug_errors
def bug_detail(request, project_id, bug_id):
    membership = require_project_member(request.user, project_id)
    if request.method == "GET":
        return JsonResponse(_bug_detail(project_bug(project_id, bug_id)))

    data, error = read_json_object(request)
    if error is not None:
        return error

    bug = update_bug_report(
        editor=request.user, membership=membership, bug_id=bug_id, changes=validate_bug_update(data),
    )
    return JsonResponse(_bug_detail(bug))


@csrf_exempt
@require_POST
@never_cache
@require_access_token
@_bug_errors
def bug_triage(request, project_id, bug_id):
    _require_lead(request.user, project_id, "Only a project lead can triage bugs.")
    data, error = read_json_object(request)
    if error is not None:
        return error

    bug = triage_bug(lead=request.user, project_id=project_id, bug_id=bug_id, **validate_triage(data))
    return JsonResponse(_bug_detail(bug))


@csrf_exempt
@require_http_methods(["PATCH"])
@never_cache
@require_access_token
@_bug_errors
def bug_assignment(request, project_id, bug_id):
    _require_lead(request.user, project_id, "Only a project lead can reassign bugs.")
    data, error = read_json_object(request)
    if error is not None:
        return error

    bug = reassign_bug(lead=request.user, project_id=project_id, bug_id=bug_id, **validate_assignment(data))
    return JsonResponse(_bug_detail(bug))


def _bug_page(bugs, number):
    try:
        return Paginator(bugs, BUG_PAGE_SIZE).page(number)
    except EmptyPage:
        raise ValidationError({"page": "That page contains no results."}) from None


def _bug_data(bug):
    return {
        "id": bug.pk,
        "project_id": bug.project_id,
        "title": bug.title,
        "reporter_id": bug.reporter_id,
        "assignee_id": bug.assignee_id,
        "severity": bug.severity or None,
        "priority": bug.priority or None,
        "status": bug.status,
    }


def _bug_list_item(bug):
    return {
        "id": bug.pk,
        "title": bug.title,
        "status": bug.status,
        "severity": bug.severity or None,
        "priority": bug.priority or None,
        "assignee_id": bug.assignee_id,
        "assignee_username": bug.assignee.username if bug.assignee else None,
        "created_at": bug.created_at,
    }


def _bug_detail(bug):
    return {
        "id": bug.pk,
        "project_id": bug.project_id,
        "title": bug.title,
        "description": bug.description,
        "steps_to_reproduce": bug.steps_to_reproduce,
        "expected_result": bug.expected_result,
        "actual_result": bug.actual_result,
        "status": bug.status,
        "severity": bug.severity or None,
        "priority": bug.priority or None,
        "reporter_id": bug.reporter_id,
        "reporter_username": bug.reporter.username,
        "assignee_id": bug.assignee_id,
        "assignee_username": bug.assignee.username if bug.assignee else None,
        "created_at": bug.created_at,
        "updated_at": bug.updated_at,
    }
