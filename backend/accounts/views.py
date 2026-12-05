import json

from django.contrib.auth import authenticate
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .authentication import require_access_token
from .forms import RegisterForm
from .tokens import create_access_token


@csrf_exempt
@require_POST
def register(request):
    data, error = read_json_object(request)
    if error is not None:
        return error

    form = RegisterForm(data)
    if not form.is_valid():
        return JsonResponse({"errors": form.errors.get_json_data()}, status=400)

    user = form.save()
    return JsonResponse({"id": user.pk, "username": user.username}, status=201)


def read_json_object(request):
    if request.content_type != "application/json":
        return None, JsonResponse({"error": "Send application/json."}, status=415)

    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None, JsonResponse({"error": "Invalid JSON."}, status=400)

    if not isinstance(data, dict):
        return None, JsonResponse({"error": "Send a JSON object."}, status=400)

    return data, None


@csrf_exempt
@require_POST
@never_cache
def login(request):
    data, error = read_json_object(request)
    if error is not None:
        return error

    username = data.get("username")
    password = data.get("password")

    if not isinstance(username, str) or not username.strip():
        return JsonResponse({"error": "Username is required."}, status=400)

    if not isinstance(password, str) or not password:
        return JsonResponse({"error": "Password is required."}, status=400)

    user = authenticate(request, username=username.strip(), password=password)
    if user is None:
        return JsonResponse({"error": "Invalid username or password."}, status=400)

    return JsonResponse({
        "access_token": create_access_token(user),
        "token_type": "Bearer",
    })


@require_GET
@never_cache
@require_access_token
def me(request):
    user = request.user
    return JsonResponse({
        "id": user.pk,
        "username": user.username,
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "is_active": user.is_active,
    })
