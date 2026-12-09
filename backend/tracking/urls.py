from django.urls import path

from . import views

app_name = "tracking"

urlpatterns = [
    path(
        "projects/<int:project_id>/analytics/summary/",
        views.project_summary,
        name="analytics-summary",
    ),
    path(
        "projects/<int:project_id>/analytics/trends/",
        views.project_trends,
        name="analytics-trends",
    ),
    path(
        "projects/<int:project_id>/analytics/releases/",
        views.project_release_statistics,
        name="analytics-releases",
    ),
    path("projects/<int:project_id>/events/", views.project_event_collection, name="project-events"),
    path("projects/<int:project_id>/releases/", views.release_collection, name="release-collection"),
    path("projects/<int:project_id>/releases/<int:release_id>/", views.release_detail, name="release-detail"),
    path(
        "projects/<int:project_id>/releases/<int:release_id>/readiness/",
        views.release_readiness,
        name="release-readiness",
    ),
    path(
        "projects/<int:project_id>/releases/<int:release_id>/release/",
        views.release_approval,
        name="release-approval",
    ),
    path("projects/<int:project_id>/bugs/", views.bug_collection, name="bug-collection"),
    path("projects/<int:project_id>/bugs/<int:bug_id>/", views.bug_detail, name="bug-detail"),
    path("projects/<int:project_id>/bugs/<int:bug_id>/triage/", views.bug_triage, name="bug-triage"),
    path("projects/<int:project_id>/bugs/<int:bug_id>/assignment/", views.bug_assignment, name="bug-assignment"),
    path(
        "projects/<int:project_id>/bugs/<int:bug_id>/target-release/",
        views.bug_target_release,
        name="bug-target-release",
    ),
    path("projects/<int:project_id>/bugs/<int:bug_id>/start/", views.bug_start, name="bug-start"),
    path("projects/<int:project_id>/bugs/<int:bug_id>/submit-fix/", views.bug_submit_fix, name="bug-submit-fix"),
    path("projects/<int:project_id>/bugs/<int:bug_id>/verify/", views.bug_verify, name="bug-verify"),
    path("projects/<int:project_id>/bugs/<int:bug_id>/reopen/", views.bug_reopen, name="bug-reopen"),
    path("projects/<int:project_id>/bugs/<int:bug_id>/comments/", views.bug_comments, name="bug-comments"),
]
