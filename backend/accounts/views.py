from django.contrib.auth import authenticate
from django.db import IntegrityError, transaction
from django.http import HttpResponse, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from config.api import api_error, read_json_object, validation_error

from .authentication import require_access_token
from .forms import RegisterForm
from .models import USERNAME_CASE_CONSTRAINT, User
from .refresh_tokens import create_token_pair, revoke_refresh_session, rotate_refresh_token


@csrf_exempt
@require_POST
@never_cache
def register(request):
    data, error = read_json_object(request)
    if error is not None:
        return error

    form = RegisterForm(data)
    if not form.is_valid():
        return validation_error(form.errors.get_json_data())

    try:
        with transaction.atomic():
            user = form.save()
    except IntegrityError as exc:
        postgres_error = exc.__cause__
        constraint_name = getattr(getattr(postgres_error, "diag", None), "constraint_name", None)
        if constraint_name not in {USERNAME_CASE_CONSTRAINT, "accounts_user_username_key"}:
            raise
        return validation_error({"username": [User._meta.get_field("username").error_messages["unique"]]})
    return JsonResponse({"id": user.pk, "username": user.username}, status=201)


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
        return validation_error({"username": ["Username is required."]})

    if not isinstance(password, str) or not password:
        return validation_error({"password": ["Password is required."]})

    # Postgres rejects NUL in text, and registration never stores it in a username.
    user = None
    if "\x00" not in username:
        user = authenticate(request, username=username.strip(), password=password)
    if user is None:
        return api_error("INVALID_CREDENTIALS", "Invalid username or password.", status=400)

    return JsonResponse(create_token_pair(user))


@csrf_exempt
@require_POST
@never_cache
def refresh(request):
    data, error = read_json_object(request)
    if error is not None:
        return error

    tokens = rotate_refresh_token(data.get("refresh_token"))
    if tokens is None:
        return api_error("INVALID_REFRESH_TOKEN", "Invalid or expired refresh token.", status=400)

    return JsonResponse(tokens)


@csrf_exempt
@require_POST
@never_cache
def logout(request):
    data, error = read_json_object(request)
    if error is not None:
        return error

    token = data.get("refresh_token")
    if not isinstance(token, str) or not token:
        return validation_error({"refresh_token": ["Refresh token is required."]})

    revoke_refresh_session(token)
    return HttpResponse(status=204)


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
