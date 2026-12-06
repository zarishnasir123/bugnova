from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    pass


class RefreshSession(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True)


class RefreshToken(models.Model):
    session = models.ForeignKey(RefreshSession, on_delete=models.CASCADE)
    digest = models.CharField(max_length=64, unique=True)
    consumed_at = models.DateTimeField(null=True)
