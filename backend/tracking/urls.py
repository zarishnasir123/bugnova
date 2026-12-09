from django.urls import path

from . import views

app_name = "tracking"

urlpatterns = [
    path("projects/<int:project_id>/bugs/", views.bug_collection, name="bug-collection"),
    path("projects/<int:project_id>/bugs/<int:bug_id>/", views.bug_detail, name="bug-detail"),
    path("projects/<int:project_id>/bugs/<int:bug_id>/triage/", views.bug_triage, name="bug-triage"),
    path("projects/<int:project_id>/bugs/<int:bug_id>/assignment/", views.bug_assignment, name="bug-assignment"),
]
