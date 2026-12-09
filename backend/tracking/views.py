from functools import wraps

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import EmptyPage, Paginator
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.authentication import require_access_token
from config.api import read_json_object
from projects.models import Project, ProjectMembership, ProjectRole
from projects.permissions import require_project_member

from .analytics import get_bug_trends, get_project_summary, get_release_statistics
from .models import Bug, Release
from .permissions import require_assigned_developer, require_independent_verifier, require_workflow_role
from .selectors import (
    evaluate_release_readiness,
    get_project_releases,
    get_release_details,
    project_bug,
    project_bug_comments,
    project_bugs,
    project_events,
)
from .services import (
    BugConflict,
    ReleaseConflict,
    ReleaseNotReady,
    add_comment,
    approve_release,
    change_release_scope,
    create_release,
    reassign_bug,
    reopen_bug,
    report_bug,
    start_bug,
    submit_fix,
    triage_bug,
    update_bug_report,
    verify_fix,
)
from .validators import (
    validate_assignment,
    validate_bug_filters,
    validate_bug_report,
    validate_bug_update,
    validate_comment,
    validate_event_page,
    validate_fix_submission,
    validate_fix_verification,
    validate_release_creation,
    validate_release_filters,
    validate_reopen,
    validate_target_release,
    validate_trend_days,
    validate_triage,
)

PAGE_SIZE = 20


def _tracking_errors(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        try:
            return view(*args, **kwargs)
        except (Project.DoesNotExist, ProjectMembership.DoesNotExist):
            return JsonResponse({"error": "Project not found."}, status=404)
        except Bug.DoesNotExist:
            return JsonResponse({"error": "Bug not found."}, status=404)
        except Release.DoesNotExist:
            return JsonResponse({"error": "Release not found."}, status=404)
        except PermissionDenied as error:
            return JsonResponse({"error": str(error)}, status=403)
        except ValidationError as error:
            return JsonResponse({"errors": error.message_dict}, status=400)
        except ReleaseNotReady as error:
            return JsonResponse({
                "error": {
                    "code": "RELEASE_NOT_READY",
                    "message": str(error),
                    "blockers": error.blockers,
                },
            }, status=409)
        except (BugConflict, ReleaseConflict) as error:
            return JsonResponse({"error": str(error)}, status=409)

    return wrapped


def _require_lead(user, project_id, message):
    # Role before body: a Developer gets 403 even if the body is also invalid.
    membership = require_project_member(user, project_id)
    if membership.role != ProjectRole.LEAD:
        raise PermissionDenied(message)


@require_GET
@never_cache
@require_access_token
@_tracking_errors
def project_summary(request, project_id):
    require_project_member(request.user, project_id)
    return JsonResponse(get_project_summary(project_id))


@require_GET
@never_cache
@require_access_token
@_tracking_errors
def project_trends(request, project_id):
    require_project_member(request.user, project_id)
    days = validate_trend_days(request.GET)
    return JsonResponse(get_bug_trends(project_id, days=days))


@require_GET
@never_cache
@require_access_token
@_tracking_errors
def project_release_statistics(request, project_id):
    require_project_member(request.user, project_id)
    return JsonResponse(get_release_statistics(project_id))


@require_GET
@never_cache
@require_access_token
@_tracking_errors
def project_event_collection(request, project_id):
    require_project_member(request.user, project_id)
    page = validate_event_page(request.GET)
    return JsonResponse(_page_data(project_events(project_id), page, _audit_event_data))


@csrf_exempt
@require_http_methods(["GET", "POST"])
@never_cache
@require_access_token
@_tracking_errors
def release_collection(request, project_id):
    if request.method == "GET":
        require_project_member(request.user, project_id)
        status, page_number = validate_release_filters(request.GET)
        return JsonResponse(_page_data(
            get_project_releases(project_id, status=status), page_number, _release_list_item,
        ))

    _require_lead(request.user, project_id, "Only a project lead can create releases.")
    data, error = read_json_object(request)
    if error is not None:
        return error

    release = create_release(actor=request.user, project_id=project_id, **validate_release_creation(data))
    return JsonResponse({
        "id": release.pk,
        "project_id": release.project_id,
        "version": release.version,
        "status": release.status,
        "created_by_id": release.created_by_id,
        "released_at": release.released_at,
    }, status=201)


@require_GET
@never_cache
@require_access_token
@_tracking_errors
def release_detail(request, project_id, release_id):
    require_project_member(request.user, project_id)
    release = get_release_details(project_id, release_id)
    return JsonResponse({
        **_release_list_item(release),
        "project_id": release.project_id,
        "description": release.description,
        "created_by_id": release.created_by_id,
        "created_at": release.created_at,
        "updated_at": release.updated_at,
        "released_by_id": release.released_by_id,
        "released_at": release.released_at,
    })


@require_GET
@never_cache
@require_access_token
@_tracking_errors
def release_readiness(request, project_id, release_id):
    require_project_member(request.user, project_id)
    return JsonResponse(evaluate_release_readiness(get_release_details(project_id, release_id)))


@csrf_exempt
@require_POST
@never_cache
@require_access_token
@_tracking_errors
def release_approval(request, project_id, release_id):
    _require_lead(request.user, project_id, "Only a project lead can approve releases.")
    release = approve_release(actor=request.user, project_id=project_id, release_id=release_id)
    return JsonResponse({
        **_release_list_item(release),
        "released_by_id": release.released_by_id,
        "released_at": release.released_at,
        "message": "Release approved successfully",
    })


@csrf_exempt
@require_http_methods(["GET", "POST"])
@never_cache
@require_access_token
@_tracking_errors
def bug_collection(request, project_id):
    # Check membership first, so outsiders learn nothing about the bugs or the validation rules.
    membership = require_project_member(request.user, project_id)
    if request.method == "GET":
        filters, page_number = validate_bug_filters(request.GET)
        return JsonResponse(_page_data(project_bugs(project_id, **filters), page_number, _bug_list_item))

    data, error = read_json_object(request)
    if error is not None:
        return error

    bug = report_bug(reporter=request.user, project=membership.project, fields=validate_bug_report(data))
    payload = _bug_data(bug)
    if bug.regression_of_id is not None:
        payload["regression_of_id"] = bug.regression_of_id
    return JsonResponse(payload, status=201)


@csrf_exempt
@require_http_methods(["GET", "PATCH"])
@never_cache
@require_access_token
@_tracking_errors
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
@_tracking_errors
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
@_tracking_errors
def bug_assignment(request, project_id, bug_id):
    _require_lead(request.user, project_id, "Only a project lead can reassign bugs.")
    data, error = read_json_object(request)
    if error is not None:
        return error

    bug = reassign_bug(lead=request.user, project_id=project_id, bug_id=bug_id, **validate_assignment(data))
    return JsonResponse(_bug_detail(bug))


@csrf_exempt
@require_http_methods(["PATCH"])
@never_cache
@require_access_token
@_tracking_errors
def bug_target_release(request, project_id, bug_id):
    _require_lead(request.user, project_id, "Only a project lead can change release scope.")
    data, error = read_json_object(request)
    if error is not None:
        return error

    bug = change_release_scope(
        actor=request.user, project_id=project_id, bug_id=bug_id, **validate_target_release(data),
    )
    return JsonResponse({"id": bug.pk, "project_id": bug.project_id, "target_release_id": bug.target_release_id})


@csrf_exempt
@require_POST
@never_cache
@require_access_token
@_tracking_errors
def bug_start(request, project_id, bug_id):
    bug = start_bug(actor=request.user, project_id=project_id, bug_id=bug_id)
    return JsonResponse({
        "id": bug.pk,
        "status": bug.status,
        "assignee_id": bug.assignee_id,
        "message": "Work started successfully",
    })


@csrf_exempt
@require_POST
@never_cache
@require_access_token
@_tracking_errors
def bug_submit_fix(request, project_id, bug_id):
    membership, bug = _workflow_bug(request.user, project_id, bug_id)
    require_assigned_developer(membership, bug, request.user)
    data, error = read_json_object(request)
    if error is not None:
        return error

    bug = submit_fix(actor=request.user, project_id=project_id, bug_id=bug_id, **validate_fix_submission(data))
    return JsonResponse({
        "id": bug.pk,
        "status": bug.status,
        "fix_attempt": bug.fix_attempt,
        "fix_submitted_by": bug.fix_submitted_by_id,
        "message": "Fix submitted for QA verification",
    })


@csrf_exempt
@require_POST
@never_cache
@require_access_token
@_tracking_errors
def bug_verify(request, project_id, bug_id):
    membership, bug = _workflow_bug(request.user, project_id, bug_id)
    require_workflow_role(membership, ProjectRole.QA)
    require_independent_verifier(bug, request.user)
    data, error = read_json_object(request)
    if error is not None:
        return error

    bug = verify_fix(actor=request.user, project_id=project_id, bug_id=bug_id, **validate_fix_verification(data))
    return JsonResponse({
        "id": bug.pk,
        "status": bug.status,
        "fix_attempt": bug.fix_attempt,
        "verified_by": bug.verified_by_id,
        "verified_attempt": bug.verified_attempt,
        "verification_notes": bug.verification_notes,
    })


@csrf_exempt
@require_POST
@never_cache
@require_access_token
@_tracking_errors
def bug_reopen(request, project_id, bug_id):
    membership, _ = _workflow_bug(request.user, project_id, bug_id)
    require_workflow_role(membership, ProjectRole.QA, ProjectRole.LEAD)
    data, error = read_json_object(request)
    if error is not None:
        return error

    bug = reopen_bug(actor=request.user, project_id=project_id, bug_id=bug_id, **validate_reopen(data))
    return JsonResponse({
        "id": bug.pk,
        "status": bug.status,
        "assignee_id": bug.assignee_id,
        "fix_attempt": bug.fix_attempt,
    })


@csrf_exempt
@require_http_methods(["GET", "POST"])
@never_cache
@require_access_token
@_tracking_errors
def bug_comments(request, project_id, bug_id):
    _workflow_bug(request.user, project_id, bug_id)
    if request.method == "GET":
        comments = [
            {**_comment_data(comment), "created_at": comment.created_at}
            for comment in project_bug_comments(project_id, bug_id)
        ]
        return JsonResponse({"count": len(comments), "comments": comments})

    data, error = read_json_object(request)
    if error is not None:
        return error

    comment = add_comment(actor=request.user, project_id=project_id, bug_id=bug_id, **validate_comment(data))
    return JsonResponse(_comment_data(comment), status=201)


def _workflow_bug(actor, project_id, bug_id):
    # Only members can see the scoped bug. Mutating services repeat the checks under the project lock.
    membership = require_project_member(actor, project_id)
    bug = Bug.objects.only("assignee", "fix_submitted_by").get(pk=bug_id, project_id=project_id)
    return membership, bug


def _comment_data(comment):
    return {"id": comment.pk, "bug_id": comment.bug_id, "author_id": comment.author_id, "body": comment.body}


def _page_data(records, number, serialize):
    try:
        page = Paginator(records, PAGE_SIZE).page(number)
    except EmptyPage:
        raise ValidationError({"page": "That page contains no results."}) from None
    return {
        "count": page.paginator.count,
        "page": page.number,
        "page_size": PAGE_SIZE,
        "total_pages": page.paginator.num_pages,
        "results": [serialize(record) for record in page],
    }


def _audit_event_data(event):
    return {
        "id": event.pk,
        "action": event.action,
        "actor_id": event.actor_id,
        "actor_username": event.actor.username,
        "bug_id": event.bug_id,
        "release_id": event.release_id,
        "created_at": event.created_at,
    }


def _release_list_item(release):
    return {"id": release.pk, "version": release.version, "status": release.status}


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
        "fix_attempt": bug.fix_attempt,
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
        "target_release_id": bug.target_release_id,
        "regression_of_id": bug.regression_of_id,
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
        "started_at": bug.started_at,
        "fix_summary": bug.fix_summary,
        "verification_instructions": bug.verification_instructions,
        "fix_attempt": bug.fix_attempt,
        "fix_submitted_by": bug.fix_submitted_by_id,
        "fix_submitted_at": bug.fix_submitted_at,
        "verified_by": bug.verified_by_id,
        "verified_at": bug.verified_at,
        "verified_attempt": bug.verified_attempt,
        "verification_notes": bug.verification_notes,
    }
