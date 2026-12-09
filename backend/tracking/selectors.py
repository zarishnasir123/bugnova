from django.db.models import Q

from .models import Bug, Comment


def project_bugs(project_id, *, search=None, status=None, severity=None, priority=None, assignee_id=None):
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
    # select_related joins the assignee into the same query, so a page never costs extra queries per bug.
    # Newest first; the ID breaks ties between bugs created at the same instant.
    return bugs.select_related("assignee").order_by("-created_at", "-id")


def project_bug(project_id, bug_id):
    # Both IDs in one lookup: a bug of another project is simply "not found".
    return Bug.objects.select_related("reporter", "assignee").get(pk=bug_id, project_id=project_id)


def project_bug_comments(project_id, bug_id):
    return Comment.objects.filter(bug_id=bug_id, bug__project_id=project_id).order_by("created_at", "id")
