from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.generic import TemplateView

from .views import frontend_index, health, openapi_schema

urlpatterns = [
    path('admin/', admin.site.urls),
    path("api/health/", health, name="api-health"),
    path("api/docs/", TemplateView.as_view(template_name="swagger_ui.html"), name="api-docs"),
    path("api/openapi.yaml", openapi_schema, name="api-schema"),
    path("api/auth/", include("accounts.urls")),
    path("api/", include("projects.urls")),
    path("api/", include("tracking.urls")),
]

if settings.BUGNOVA_SERVE_FRONTEND:
    urlpatterns += [
        path("", frontend_index, name="frontend-index"),
        re_path(r"^(?:login|register|settings|403)/?$", frontend_index),
        re_path(r"^projects(?:/[0-9]+(?:/[^./]+)*)?/?$", frontend_index),
    ]
