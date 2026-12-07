import json

from django.http import JsonResponse


def read_json_object(request):
    if request.content_type != "application/json":
        return None, JsonResponse({"error": "Send application/json."}, status=415)

    try:
        data = json.loads(request.body)
        # A "\ud800" escape parses to text that can't be stored or hashed.
        json.dumps(data, ensure_ascii=False).encode("utf-8")
    except (ValueError, RecursionError):
        # ValueError covers malformed JSON, bad bytes, lone surrogates and oversized integers.
        return None, JsonResponse({"error": "Invalid JSON."}, status=400)

    if not isinstance(data, dict):
        return None, JsonResponse({"error": "Send a JSON object."}, status=400)

    return data, None
