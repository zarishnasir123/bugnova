from django.urls import path

from . import views

app_name = "projects"

urlpatterns = [
    path("projects/", views.project_collection, name="project-collection"),
    path("projects/<int:project_id>/", views.project_detail, name="project-detail"),
    path("projects/<int:project_id>/members/", views.member_collection, name="member-collection"),
    path("projects/<int:project_id>/members/<int:member_id>/", views.member_detail, name="member-detail"),
]
