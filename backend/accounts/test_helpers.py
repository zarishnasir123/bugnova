"""Issue server-backed credentials for API tests without posting a login request."""

from django.utils import timezone

from .models import RefreshSession
from .refresh_tokens import REFRESH_SESSION_LIFETIME
from .tokens import create_access_token


def issue_access_token(user):
    session = RefreshSession.objects.create(
        user=user,
        expires_at=timezone.now() + REFRESH_SESSION_LIFETIME,
    )
    return create_access_token(user, session_id=session.pk)
