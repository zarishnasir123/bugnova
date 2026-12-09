from django.contrib.postgres.aggregates import JSONBAgg
from django.db.models import Count, F, Q
from django.db.models.functions import JSONObject

from .models import AuditEvent, Bug, BugStatus, Comment, Release, ReleaseStatus


BLOCKER_BY_STATUS = {
    BugStatus.NEW: ("BUG_NOT_TRIAGED", "Bug has not been triaged."),
    BugStatus.TRIAGED: ("WORK_NOT_STARTED", "Developer has not started work on this bug."),
    BugStatus.IN_PROGRESS: ("BUG_IN_PROGRESS", "Developer is still working on this bug."),
    BugStatus.READY_FOR_QA: ("AWAITING_QA", "Bug is waiting for QA verification."),
    BugStatus.CLOSED: ("INVALID_VERIFICATION", "Closed bug lacks valid verification of its latest fix."),
}


def current_verification_filter(prefix=""):
    conditions = {
        "status": BugStatus.CLOSED,
        "fix_attempt__gt": 0,
        "fix_submitted_by__isnull": False,
        "fix_submitted_at__isnull": False,
        "fix_summary__regex": r"\S",
        "verification_instructions__regex": r"\S",
        "verified_by__isnull": False,
        "verified_at__isnull": False,
        "verified_attempt__isnull": False,
        "verified_attempt": F(f"{prefix}fix_attempt"),
        "verification_notes__regex": r"\S",
    }
    return Q(**{f"{prefix}{field}": value for field, value in conditions.items()}) & ~Q(
        **{f"{prefix}verified_by": F(f"{prefix}fix_submitted_by")}
    )


def release_progress(status, total, verified):
    if status == ReleaseStatus.RELEASED:
        readiness = "RELEASED"
    elif total and total == verified:
        readiness = "READY"
    else:
        readiness = "BLOCKED"
    return {
        "readiness": readiness,
        "total_bugs": total,
        "verified_bugs": verified,
        "progress_percentage": round(100 * verified / total, 2) if total else 0,
    }


def project_bugs(
    project_id, *, search=None, status=None, severity=None, priority=None, assignee_id=None, target_release_id=None,
):
    bugs = Bug.objects.filter(project_id=project_id)
    if search:
        bugs = bugs.filter(Q(title__icontains=search) | Q(description__icontains=search))
    if status:
        bugs = bugs.filter(status=status)
    if severity:
        bugs = bugs.filter(severity=severity)
    if priority:
        bugs = bugs.filter(priority=priority)
    if assignee_id is not None:
        bugs = bugs.filter(assignee_id=assignee_id)
    if target_release_id is not None:
        bugs = bugs.filter(target_release_id=target_release_id)
    # select_related joins the assignee into the same query, so a page never costs extra queries per bug.
    # Newest first; the ID breaks ties between bugs created at the same instant.
    return bugs.select_related("assignee").order_by("-created_at", "-id")


def project_bug(project_id, bug_id):
    # Both IDs in one lookup: a bug of another project is simply "not found".
    return Bug.objects.select_related("reporter", "assignee").get(pk=bug_id, project_id=project_id)


def project_bug_comments(project_id, bug_id):
    return Comment.objects.filter(bug_id=bug_id, bug__project_id=project_id).order_by("created_at", "id")


def project_events(project_id):
    return (
        AuditEvent.objects.filter(project_id=project_id)
        .select_related("actor")
        .only("action", "actor__username", "bug", "release", "created_at")
        .order_by("-created_at", "-id")
    )


def get_project_releases(project_id, *, status=None):
    releases = Release.objects.filter(project_id=project_id)
    if status:
        releases = releases.filter(status=status)
    return releases.order_by("-created_at", "-id")


def get_release_details(project_id, release_id):
    return Release.objects.get(pk=release_id, project_id=project_id)


def evaluate_release_readiness(release):
    # Count and collect blockers in one snapshot, even while another request updates a bug.
    verified_fix = current_verification_filter()
    stats = Bug.objects.filter(
        project_id=release.project_id,
        target_release_id=release.pk,
    ).aggregate(
        total_bugs=Count("pk"),
        verified_bugs=Count("pk", filter=verified_fix),
        unverified=JSONBAgg(
            JSONObject(bug_id=F("pk"), status=F("status")),
            filter=~verified_fix,
            order_by="pk",
        ),
    )
    progress = release_progress(release.status, stats["total_bugs"], stats["verified_bugs"])
    blockers = []
    if progress["readiness"] == "BLOCKED":
        if stats["total_bugs"] == 0:
            blockers.append({"bug_id": None, "code": "EMPTY_RELEASE", "message": "Release has no selected bugs."})
        else:
            for row in stats["unverified"]:
                code, message = BLOCKER_BY_STATUS[row["status"]]
                blockers.append({"bug_id": row["bug_id"], "code": code, "message": message})

    return {
        "release_id": release.pk,
        "version": release.version,
        "status": release.status,
        **progress,
        "can_release": progress["readiness"] == "READY",
        "pending_bugs": stats["total_bugs"] - stats["verified_bugs"],
        "blockers": blockers,
    }
