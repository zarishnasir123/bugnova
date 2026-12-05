from django.conf import settings
from django.http import FileResponse, JsonResponse
from django.views.decorators.http import require_GET, require_safe


@require_GET
def health(request):
    return JsonResponse({"status": "ok"})


@require_safe
def openapi_schema(request):
    schema_path = settings.BASE_DIR / "docs" / "openapi.yaml"
    return FileResponse(schema_path.open("rb"), content_type="application/yaml")
