from datetime import timedelta
from uuid import uuid4

import jwt
from django.conf import settings
from django.utils import timezone


def create_access_token(user, *, session_id=None):
    now = timezone.now()
    claims = {
        "sub": str(user.pk),
        "token_type": "access",
        "jti": uuid4().hex,
        "iat": now,
        "exp": now + timedelta(minutes=15),
    }
    if session_id is not None:
        claims["sid"] = str(session_id)

    return jwt.encode(claims, settings.JWT_SIGNING_KEY, algorithm="HS256")


def decode_access_token(token):
    claims = jwt.decode(
        token,
        settings.JWT_SIGNING_KEY,
        algorithms=["HS256"],
        options={"require": ["sub", "token_type", "iat", "exp"]},
    )

    if claims["token_type"] != "access":
        raise jwt.InvalidTokenError("Expected an access token.")

    return claims