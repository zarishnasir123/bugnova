from django.conf import settings
from django.http import HttpResponse
from django.utils.cache import patch_vary_headers

from .api import api_error


ALLOWED_METHODS = ("GET", "HEAD", "POST", "PATCH", "OPTIONS")
ALLOWED_HEADERS = ("Authorization", "Content-Type")
NORMALIZED_HEADERS = frozenset(header.lower() for header in ALLOWED_HEADERS)


class APICorsMiddleware:
    """Allow browser reads from explicitly configured origins using Bearer headers."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path_info.startswith("/api/"):
            return self.get_response(request)

        origin = request.headers.get("Origin")
        origin_allowed = origin in settings.BUGNOVA_CORS_ALLOWED_ORIGINS
        requested_method = request.headers.get("Access-Control-Request-Method")
        if request.method == "OPTIONS" and origin and requested_method:
            # Preflight can bypass CommonMiddleware, so validate the Host here.
            request.get_host()
            requested_headers = {
                header.strip().lower()
                for header in request.headers.get("Access-Control-Request-Headers", "").split(",")
                if header.strip()
            }
            if origin_allowed and requested_method in ALLOWED_METHODS and requested_headers <= NORMALIZED_HEADERS:
                response = HttpResponse(status=204)
                response["Access-Control-Allow-Origin"] = origin
                response["Access-Control-Allow-Methods"] = ", ".join(ALLOWED_METHODS)
                response["Access-Control-Allow-Headers"] = ", ".join(ALLOWED_HEADERS)
                response["Access-Control-Max-Age"] = "600"
            else:
                response = api_error("CORS_DENIED", "Cross-origin request is not allowed.", status=403)
            patch_vary_headers(response, ("Origin", "Access-Control-Request-Method", "Access-Control-Request-Headers"))
            return response

        response = self.get_response(request)
        patch_vary_headers(response, ("Origin",))
        if origin_allowed:
            response["Access-Control-Allow-Origin"] = origin
            response["Access-Control-Expose-Headers"] = "X-Request-ID, Retry-After"
        return response
