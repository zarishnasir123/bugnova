import re
from datetime import timedelta
from hashlib import sha256
from secrets import token_urlsafe

from django.db import transaction
from django.utils import timezone

from .models import RefreshSession, RefreshToken
from .tokens import create_access_token


REFRESH_SESSION_LIFETIME = timedelta(days=7)


@transaction.atomic
def create_token_pair(user):
    session = RefreshSession.objects.create(
        user=user,
        expires_at=timezone.now() + REFRESH_SESSION_LIFETIME,
    )
    return _issue_token_pair(session)


def rotate_refresh_token(raw_token):
    token = _find_refresh_token(raw_token)
    if token is None:
        return None

    with transaction.atomic():
        # Refresh and logout serialize on this session row.
        session = RefreshSession.objects.select_for_update().filter(pk=token.session_id).first()
        now = timezone.now()
        if session is None or session.revoked_at is not None or session.expires_at <= now:
            return None
        if not session.user.is_active:
            return None

        consumed = RefreshToken.objects.filter(pk=token.pk, consumed_at__isnull=True).update(
            consumed_at=now,
        )
        if not consumed:
            session.revoked_at = now
            session.save(update_fields=["revoked_at"])
            return None

        return _issue_token_pair(session)


def revoke_refresh_session(raw_token):
    token = _find_refresh_token(raw_token)
    if token is not None:
        # A rotation may have consumed this token while logout was in flight.
        RefreshSession.objects.filter(
            pk=token.session_id,
            revoked_at__isnull=True,
        ).update(revoked_at=timezone.now())


def _find_refresh_token(raw_token):
    if not isinstance(raw_token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", raw_token):
        return None
    return RefreshToken.objects.filter(digest=_digest(raw_token)).first()


def _issue_token_pair(session):
    raw_token = token_urlsafe(32)
    RefreshToken.objects.create(session=session, digest=_digest(raw_token))
    return {
        "access_token": create_access_token(session.user, session_id=session.pk),
        "refresh_token": raw_token,
        "token_type": "Bearer",
    }


def _digest(raw_token):
    return sha256(raw_token.encode("ascii")).hexdigest()
