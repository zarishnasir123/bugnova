from functools import wraps

from django.utils import timezone
from jwt import InvalidTokenError

from config.api import api_error

from .models import User
from .tokens import decode_access_token


def _unauthorized():
    return api_error(
        "UNAUTHENTICATED",
        "Valid access token required.",
        status=401,
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_access_token(view):
    """Identify an active user with a live refresh session before calling a view."""

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        authorization = request.headers.get("Authorization", "").split()
        if len(authorization) != 2 or authorization[0].lower() != "bearer":
            return _unauthorized()

        try:
            claims = decode_access_token(authorization[1])
        except (InvalidTokenError, TypeError, ValueError, OverflowError):
            return _unauthorized()

        user = User.objects.filter(
            pk=int(claims["sub"]),
            is_active=True,
            refreshsession__pk=int(claims["sid"]),
            refreshsession__revoked_at__isnull=True,
            refreshsession__expires_at__gt=timezone.now(),
        ).first()
        if user is None:
            return _unauthorized()

        request.user = user
        return view(request, *args, **kwargs)

    return wrapped
