from functools import wraps

from django.http import JsonResponse
from jwt import InvalidTokenError

from .models import User
from .tokens import decode_access_token


def _unauthorized():
    return JsonResponse(
        {"error": "Valid access token required."},
        status=401,
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_access_token(view):
    """Identify an active user from a Bearer token before calling a sync view."""

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        authorization = request.headers.get("Authorization", "").split()
        if len(authorization) != 2 or authorization[0].lower() != "bearer":
            return _unauthorized()

        try:
            claims = decode_access_token(authorization[1])
            user_id = int(claims["sub"])
        except (InvalidTokenError, ValueError):
            return _unauthorized()

        user = User.objects.filter(pk=user_id, is_active=True).first()
        if user is None:
            return _unauthorized()

        request.user = user
        return view(request, *args, **kwargs)

    return wrapped
