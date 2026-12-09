from django.core.management.base import BaseCommand
from django.db.models.functions import Now

from ratelimits.models import RateLimitBucket


class Command(BaseCommand):
    help = "Delete expired request throttle buckets in batches."

    def handle(self, *args, **options):
        expired = RateLimitBucket.objects.filter(expires_at__lte=Now())
        total = 0
        while keys := list(expired.order_by("expires_at", "pk").values_list("pk", flat=True)[:1000]):
            deleted, _ = expired.filter(pk__in=keys).delete()
            total += deleted
        self.stdout.write(f"Deleted {total} expired rate-limit buckets.")
