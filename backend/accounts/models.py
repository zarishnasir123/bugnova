from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Upper


USERNAME_CASE_CONSTRAINT = "accounts_user_username_ci_unique"


class User(AbstractUser):
    class Meta(AbstractUser.Meta):
        constraints = [models.UniqueConstraint(Upper("username"), name=USERNAME_CASE_CONSTRAINT)]


class RefreshSession(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=["expires_at", "id"], name="refresh_session_expiry_idx")]


class RefreshToken(models.Model):
    session = models.ForeignKey(RefreshSession, on_delete=models.CASCADE)
    digest = models.CharField(max_length=64, unique=True)
    consumed_at = models.DateTimeField(null=True)
