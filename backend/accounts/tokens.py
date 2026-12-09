from datetime import timedelta
from uuid import uuid4

import jwt
from django.conf import settings
from django.utils import timezone


def create_access_token(user, *, session_id):
    now = timezone.now()
    claims = {
        "sub": str(user.pk),
        "sid": str(session_id),
        "token_type": "access",
        "jti": uuid4().hex,
        "iat": now,
        "exp": now + timedelta(minutes=15),
    }
    return jwt.encode(claims, settings.JWT_SIGNING_KEY, algorithm="HS256")


def decode_access_token(token):
    claims = jwt.decode(
        token,
        settings.JWT_SIGNING_KEY,
        algorithms=["HS256"],
        options={"require": ["sub", "sid", "token_type", "iat", "exp"]},
    )

    if claims["token_type"] != "access":
        raise jwt.InvalidTokenError("Expected an access token.")

    for claim in ("sub", "sid"):
        value = claims[claim]
        if not (
            isinstance(value, str)
            and 1 <= len(value) <= 19
            and value.isascii()
            and value.isdecimal()
            and 0 < int(value) < 2**63
        ):
            raise jwt.InvalidTokenError("Invalid access token claims.")

    return claims
