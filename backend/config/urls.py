from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView

from .views import health, openapi_schema

urlpatterns = [
    path('admin/', admin.site.urls),
    path("api/health/", health, name="api-health"),
    path("api/docs/", TemplateView.as_view(template_name="swagger_ui.html"), name="api-docs"),
    path("api/openapi.yaml", openapi_schema, name="api-schema"),
    path("api/auth/", include("accounts.urls")),
    path("api/", include("projects.urls")),
    path("api/", include("tracking.urls")),
]
