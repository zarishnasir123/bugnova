import json
import logging
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from django.http import JsonResponse
from django.utils.cache import add_never_cache_headers


logger = logging.getLogger("bugnova.http")
ERRORS_BY_STATUS = {
    400: ("BAD_REQUEST", "The request could not be processed."),
    401: ("UNAUTHENTICATED", "Valid authentication is required."),
    403: ("FORBIDDEN", "You cannot perform this action."),
    404: ("NOT_FOUND", "The requested resource was not found."),
    405: ("METHOD_NOT_ALLOWED", "This HTTP method is not supported."),
    409: ("CONFLICT", "The request conflicts with the current state."),
    413: ("PAYLOAD_TOO_LARGE", "Request body is too large."),
    415: ("UNSUPPORTED_MEDIA_TYPE", "Send application/json."),
    429: ("RATE_LIMITED", "Too many requests."),
    503: ("SERVICE_UNAVAILABLE", "Service temporarily unavailable."),
}


class APIResponseMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path_info.startswith("/api/"):
            return self.get_response(request)

        request.api_request_id = uuid4().hex
        started = perf_counter()
        response = self.get_response(request)
        if response.status_code >= 400:
            response = self._error_response(response, request.api_request_id)
            add_never_cache_headers(response)

        response["X-Request-ID"] = request.api_request_id
        match = request.resolver_match
        log = logger.error if response.status_code >= 500 else logger.info
        log("API request", extra={
            "request_id": request.api_request_id,
            "http_method": request.method,
            "route_name": match.view_name if match else None,
            "http_status": response.status_code,
            "duration_ms": round((perf_counter() - started) * 1000, 2),
            "exception_type": getattr(request, "api_exception_type", None),
        })
        return response

    def process_exception(self, request, exception):
        if hasattr(request, "api_request_id"):
            request.api_exception_type = type(exception).__name__

    @staticmethod
    def _error_response(response, request_id):
        if getattr(response, "bugnova_api_error", False) and response.status_code < 500:
            payload = json.loads(response.content)
        elif getattr(response, "bugnova_api_error", False) and response.status_code == 503:
            payload = json.loads(response.content)
        else:
            code, message = ERRORS_BY_STATUS.get(
                response.status_code,
                ("INTERNAL_ERROR", "An unexpected error occurred.")
                if response.status_code >= 500 else ("REQUEST_ERROR", "The request could not be processed."),
            )
            payload = {"error": {"code": code, "message": message, "details": {}}}

        payload["request_id"] = request_id
        headers = {
            key: value for key, value in response.headers.items()
            if key.lower() not in {"content-length", "content-type"}
        }
        normalized = JsonResponse(payload, status=response.status_code, headers=headers)
        normalized.cookies = response.cookies
        return normalized


class RequestJSONFormatter(logging.Formatter):
    def format(self, record):
        fields = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "event": "api_request",
        }
        for name in ("request_id", "http_method", "route_name", "http_status", "duration_ms", "exception_type"):
            fields[name] = getattr(record, name, None)
        return json.dumps(fields, separators=(",", ":"))
