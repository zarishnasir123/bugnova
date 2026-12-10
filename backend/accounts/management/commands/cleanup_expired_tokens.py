from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from accounts.models import RefreshSession, RefreshToken


class Command(BaseCommand):
    help = "Delete expired refresh sessions and their tokens in bounded batches."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run", action="store_true", help="Count eligible sessions and tokens without deleting them.",
        )
        parser.add_argument(
            "--batch-size", type=int, default=1000, help="Maximum number of sessions to lock per batch.",
        )

    def handle(self, *args, **options):
        batch_size = options["batch_size"]
        if not 1 <= batch_size <= 10_000:
            raise CommandError("--batch-size must be between 1 and 10000.")

        # A token's lifetime is bounded by its session. Keep the entire rotation chain
        # of every unexpired session, including revoked sessions and consumed tokens.
        expired = RefreshSession.objects.filter(expires_at__lte=timezone.now())
        if options["dry_run"]:
            counts = expired.aggregate(
                sessions=Count("pk", distinct=True),
                tokens=Count("refreshtoken"),
            )
            self.stdout.write(
                f'Dry run: {counts["sessions"]} expired refresh sessions and {counts["tokens"]} refresh tokens eligible.'
            )
            return

        sessions_deleted = tokens_deleted = 0
        while True:
            # Rotation and logout also use the session row as their lock. Skip busy
            # rows rather than waiting behind an in-flight request or another run.
            with transaction.atomic():
                session_ids = list(
                    expired.select_for_update(skip_locked=True)
                    .order_by("expires_at", "pk")
                    .values_list("pk", flat=True)[:batch_size]
                )
                if not session_ids:
                    break
                _, deleted = expired.filter(pk__in=session_ids).delete()
            sessions_deleted += deleted.get(RefreshSession._meta.label, 0)
            tokens_deleted += deleted.get(RefreshToken._meta.label, 0)

        self.stdout.write(f"Deleted {sessions_deleted} expired refresh sessions and {tokens_deleted} refresh tokens.")
