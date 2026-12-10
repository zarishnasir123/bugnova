from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import StringIO
from threading import Event
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone

from .models import RefreshSession, RefreshToken
from .refresh_tokens import create_token_pair, rotate_refresh_token


def run_cleanup(**options):
    stdout = StringIO()
    call_command("cleanup_expired_tokens", stdout=stdout, **options)
    return stdout.getvalue().strip()


class CleanupExpiredTokensTests(TestCase):
    def test_dry_run_and_batched_cleanup_preserve_unexpired_sessions(self):
        now = timezone.now()
        user = get_user_model().objects.create_user(username="cleanup-test-user")
        expired_parent = RefreshSession.objects.create(
            user=user, expires_at=now - timedelta(days=1), revoked_at=now - timedelta(days=2),
        )
        at_cutoff = RefreshSession.objects.create(user=user, expires_at=now)
        active = RefreshSession.objects.create(user=user, expires_at=now + timedelta(days=1))
        revoked = RefreshSession.objects.create(user=user, expires_at=now + timedelta(days=1), revoked_at=now)
        RefreshToken.objects.bulk_create([
            RefreshToken(session=expired_parent, digest="a" * 64, consumed_at=now - timedelta(days=3)),
            RefreshToken(session=expired_parent, digest="b" * 64),
            RefreshToken(session=active, digest="c" * 64, consumed_at=now),
            RefreshToken(session=active, digest="d" * 64),
            RefreshToken(session=revoked, digest="e" * 64, consumed_at=now),
        ])

        with patch("accounts.management.commands.cleanup_expired_tokens.timezone.now", return_value=now):
            self.assertEqual(
                run_cleanup(dry_run=True, batch_size=1),
                "Dry run: 2 expired refresh sessions and 2 refresh tokens eligible.",
            )
            self.assertEqual(RefreshSession.objects.count(), 4)
            self.assertEqual(RefreshToken.objects.count(), 5)
            self.assertEqual(run_cleanup(batch_size=1), "Deleted 2 expired refresh sessions and 2 refresh tokens.")
            self.assertEqual(run_cleanup(batch_size=1), "Deleted 0 expired refresh sessions and 0 refresh tokens.")

        self.assertFalse(RefreshSession.objects.filter(pk__in=[expired_parent.pk, at_cutoff.pk]).exists())
        self.assertTrue(RefreshSession.objects.filter(pk=active.pk, revoked_at__isnull=True).exists())
        self.assertTrue(RefreshSession.objects.filter(pk=revoked.pk, revoked_at=now).exists())
        self.assertEqual(set(RefreshToken.objects.values_list("digest", flat=True)), {"c" * 64, "d" * 64, "e" * 64})

    def test_consumed_token_still_detects_reuse_after_cleanup(self):
        user = get_user_model().objects.create_user(username="cleanup-replay-user")
        original = create_token_pair(user)
        current = rotate_refresh_token(original["refresh_token"])
        self.assertIsNotNone(current)
        self.assertEqual(run_cleanup(), "Deleted 0 expired refresh sessions and 0 refresh tokens.")
        self.assertIsNone(rotate_refresh_token(original["refresh_token"]))
        self.assertIsNone(rotate_refresh_token(current["refresh_token"]))
        self.assertIsNotNone(RefreshSession.objects.get(user=user).revoked_at)

    def test_rejects_unbounded_batch_sizes(self):
        for batch_size in (0, 10_001):
            with self.subTest(batch_size=batch_size):
                with self.assertRaisesMessage(CommandError, "--batch-size must be between 1 and 10000"):
                    run_cleanup(batch_size=batch_size)


@skipUnlessDBFeature("has_select_for_update_skip_locked")
class ConcurrentTokenCleanupTests(TransactionTestCase):
    def test_locked_row_is_left_for_the_next_run(self):
        user = get_user_model().objects.create_user(username="cleanup-lock-user")
        expired = timezone.now() - timedelta(days=1)
        locked_session = RefreshSession.objects.create(user=user, expires_at=expired)
        deletable_session = RefreshSession.objects.create(user=user, expires_at=expired)
        lock_acquired = Event()
        release_lock = Event()

        def hold_lock():
            close_old_connections()
            try:
                with transaction.atomic():
                    RefreshSession.objects.select_for_update().get(pk=locked_session.pk)
                    lock_acquired.set()
                    if not release_lock.wait(timeout=10):
                        raise TimeoutError("The cleanup did not release the test lock.")
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as executor:
            holder = executor.submit(hold_lock)
            try:
                self.assertTrue(lock_acquired.wait(timeout=10), "Could not lock the expired session.")
                self.assertEqual(run_cleanup(batch_size=1), "Deleted 1 expired refresh sessions and 0 refresh tokens.")
                self.assertTrue(RefreshSession.objects.filter(pk=locked_session.pk).exists())
                self.assertFalse(RefreshSession.objects.filter(pk=deletable_session.pk).exists())
            finally:
                release_lock.set()
            holder.result(timeout=10)

        self.assertEqual(run_cleanup(), "Deleted 1 expired refresh sessions and 0 refresh tokens.")
