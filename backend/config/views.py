from django.conf import settings
from django.http import FileResponse, Http404, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_safe


@require_GET
def health(request):
    return JsonResponse({"status": "ok"})


@require_safe
def openapi_schema(request):
    schema_path = settings.BASE_DIR / "docs" / "openapi.yaml"
    return FileResponse(schema_path.open("rb"), content_type="application/yaml")


@never_cache
@require_safe
def frontend_index(request):
    try:
        index = (settings.FRONTEND_DIST / "index.html").open("rb")
    except FileNotFoundError:
        raise Http404 from None
    return FileResponse(index, content_type="text/html; charset=utf-8")
