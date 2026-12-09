import json

from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse


def api_error(code, message, *, status, details=None, headers=None):
    response = JsonResponse(
        {"error": {"code": code, "message": message, "details": details or {}}},
        status=status,
        headers=headers,
    )
    response.bugnova_api_error = True
    return response


def validation_error(fields):
    messages = {
        field: [item["message"] if isinstance(item, dict) else str(item) for item in errors]
        for field, errors in fields.items()
    }
    return api_error(
        "VALIDATION_ERROR",
        "One or more fields are invalid.",
        status=400,
        details={"fields": messages},
    )


def read_json_object(request):
    if request.content_type != "application/json":
        return None, api_error("UNSUPPORTED_MEDIA_TYPE", "Send application/json.", status=415)

    try:
        data = json.loads(request.body)
        # A "\ud800" escape parses to text that cannot be stored or hashed.
        json.dumps(data, ensure_ascii=False).encode("utf-8")
    except RequestDataTooBig:
        return None, api_error("PAYLOAD_TOO_LARGE", "Request body is too large.", status=413)
    except (ValueError, RecursionError):
        # ValueError covers malformed JSON, bad bytes, lone surrogates and oversized integers.
        return None, api_error("INVALID_JSON", "Invalid JSON.", status=400)

    if not isinstance(data, dict):
        return None, api_error("INVALID_JSON", "Send a JSON object.", status=400)

    return data, None
