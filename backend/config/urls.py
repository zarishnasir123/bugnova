from django.contrib import admin
from django.urls import path, include
from .views import health

urlpatterns = [
    path('admin/', admin.site.urls),
    path("api/health/", health, name="api-health"),
    path("api/auth/", include("accounts.urls")),
]
