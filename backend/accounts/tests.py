from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

import jwt
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, connections, transaction
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from .forms import RegisterForm
from .models import RefreshSession, RefreshToken
from .refresh_tokens import create_token_pair
from .test_helpers import issue_access_token
from .tokens import create_access_token


class RegistrationTests(TestCase):
    def test_registration_creates_user_with_hashed_password(self):
        password = "RegistrationFixture!91_Amber"
        payload = {
            "username": "test_sara",
            "email": "sara@example.com",
            "password1": password,
            "password2": password,
        }

        response = self.client.post(
            reverse("accounts:register"),
            payload,
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertIn("no-store", response.headers["Cache-Control"])

        user = get_user_model().objects.get(username="test_sara")
        self.assertEqual(response.json(), {"id": user.pk, "username": user.username})
        self.assertTrue(user.check_password(password))
        self.assertNotEqual(user.password, password)


    def test_database_enforces_case_insensitive_username_uniqueness(self):
        get_user_model().objects.create_user(username="SignupFixture")
        with self.assertRaises(IntegrityError), transaction.atomic():
            get_user_model().objects.create_user(username="SIGNUPFIXTURE")

    def test_unrelated_registration_integrity_error_is_not_a_username_conflict(self):
        client = Client(raise_request_exception=False)
        with patch.object(RegisterForm, "save", side_effect=IntegrityError("fixture")):
            response = client.post(
                reverse("accounts:register"),
                {
                    "username": "independent_signup",
                    "password1": "RegistrationFixture!91_Amber",
                    "password2": "RegistrationFixture!91_Amber",
                },
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 500)


class ConcurrentRegistrationTests(TransactionTestCase):
    @skipUnless(connection.vendor == "postgresql", "Requires PostgreSQL constraint diagnostics.")
    def test_case_variant_registration_conflict_returns_a_field_error(self):
        ready = Barrier(2)
        save = RegisterForm.save

        def save_together(form):
            ready.wait(timeout=10)
            return save(form)

        def register(username):
            try:
                return Client().post(
                    reverse("accounts:register"),
                    {
                        "username": username,
                        "password1": "RegistrationFixture!91_Amber",
                        "password2": "RegistrationFixture!91_Amber",
                    },
                    content_type="application/json",
                )
            finally:
                connections.close_all()

        with patch.object(RegisterForm, "save", autospec=True, side_effect=save_together):
            with ThreadPoolExecutor(max_workers=2) as pool:
                attempts = [pool.submit(register, username) for username in ("SignupRace", "SIGNUPRACE")]
                responses = [attempt.result(timeout=15) for attempt in attempts]

        self.assertEqual(sorted(response.status_code for response in responses), [201, 400])
        self.assertEqual(get_user_model().objects.filter(username__iexact="SignupRace").count(), 1)
        failure = next(response for response in responses if response.status_code == 400)
        self.assertIn("username", failure.json()["error"]["details"]["fields"])


class LoginTests(TestCase):
    password = "TestOnly_Orchid73!"

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(
            username="login_test_user",
            password=cls.password,
        )

    def test_login_returns_a_signed_access_token(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(
            reverse("accounts:login"),
            {"username": self.user.username, "password": self.password},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])
        body = response.json()
        self.assertEqual(body["token_type"], "Bearer")
        digest = sha256(body["refresh_token"].encode("ascii")).hexdigest()
        self.assertTrue(RefreshToken.objects.filter(digest=digest, session__user=self.user).exists())

        claims = jwt.decode(
            body["access_token"],
            settings.JWT_SIGNING_KEY,
            algorithms=["HS256"],
            options={"require": ["sub", "token_type", "iat", "exp"]},
        )
        self.assertEqual(claims["sub"], str(self.user.pk))
        self.assertEqual(claims["sid"], str(RefreshToken.objects.get(digest=digest).session_id))
        self.assertEqual(claims["token_type"], "access")
        self.assertEqual(claims["exp"] - claims["iat"], 900)

    def test_wrong_password_returns_a_generic_error(self):
        response = self.client.post(
            reverse("accounts:login"),
            {"username": self.user.username, "password": "incorrect"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "INVALID_CREDENTIALS")
        self.assertEqual(response.json()["error"]["message"], "Invalid username or password.")

    def test_login_rejects_malformed_json(self):
        response = self.client.post(
            reverse("accounts:login"),
            "{",
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["message"], "Invalid JSON.")


class CurrentUserTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(
            username="current_user_test",
            email="sara@example.com",
            first_name="Sara",
        )

    def test_bearer_token_identifies_profile_even_with_another_session_user(self):
        session_user = get_user_model().objects.create_user(username="session_test_user")
        self.client.force_login(session_user)
        token = issue_access_token(self.user)
        response = self.client.get(
            reverse("accounts:me"),
            headers={"Authorization": f"Bearer {token}"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "id": self.user.pk,
            "username": self.user.username,
            "email": "sara@example.com",
            "first_name": "Sara",
            "last_name": "",
            "is_active": True,
        })
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_session_without_bearer_token_requires_authentication(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("accounts:me"))

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")

    def test_expired_access_token_requires_authentication(self):
        previous_time = timezone.now() - timedelta(minutes=16)
        with patch("accounts.tokens.timezone.now", return_value=previous_time):
            token = issue_access_token(self.user)

        response = self.client.get(
            reverse("accounts:me"),
            headers={"Authorization": f"Bearer {token}"},
        )

        self.assertEqual(response.status_code, 401)

    def test_inactive_user_requires_authentication(self):
        token = issue_access_token(self.user)
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])

        response = self.client.get(
            reverse("accounts:me"),
            headers={"Authorization": f"Bearer {token}"},
        )

        self.assertEqual(response.status_code, 401)


    def test_access_token_requires_a_current_session(self):
        token = issue_access_token(self.user)
        RefreshSession.objects.filter(user=self.user).update(expires_at=timezone.now())

        response = self.client.get(reverse("accounts:me"), headers={"Authorization": f"Bearer {token}"})

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"]["code"], "UNAUTHENTICATED")

    def test_session_must_belong_to_the_token_subject(self):
        other = get_user_model().objects.create_user(username="other_session_owner")
        session = RefreshSession.objects.create(user=other, expires_at=timezone.now() + timedelta(hours=1))
        token = create_access_token(self.user, session_id=session.pk)

        response = self.client.get(reverse("accounts:me"), headers={"Authorization": f"Bearer {token}"})

        self.assertEqual(response.status_code, 401)

    def test_signed_token_with_missing_or_invalid_session_claim_is_rejected(self):
        claims = jwt.decode(issue_access_token(self.user), settings.JWT_SIGNING_KEY, algorithms=["HS256"])

        for session_id in (None, "0", str(2**63), 1, "not-a-session"):
            with self.subTest(session_id=session_id):
                invalid_claims = claims.copy()
                if session_id is None:
                    del invalid_claims["sid"]
                else:
                    invalid_claims["sid"] = session_id
                token = jwt.encode(invalid_claims, settings.JWT_SIGNING_KEY, algorithm="HS256")
                response = self.client.get(
                    reverse("accounts:me"), headers={"Authorization": f"Bearer {token}"},
                )

                self.assertEqual(response.status_code, 401)


class RefreshTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(username="refresh_test_user")
        cls.tokens = create_token_pair(cls.user)

    def refresh(self, token):
        return self.client.post(
            reverse("accounts:refresh"),
            {"refresh_token": token},
            content_type="application/json",
        )

    def me(self, token):
        return self.client.get(reverse("accounts:me"), headers={"Authorization": f"Bearer {token}"})

    def test_valid_refresh_still_works_after_access_token_expires(self):
        previous_time = timezone.now() - timedelta(minutes=16)
        with patch("accounts.tokens.timezone.now", return_value=previous_time):
            issued = create_token_pair(self.user)
        original_digest = sha256(issued["refresh_token"].encode("ascii")).hexdigest()
        session = RefreshToken.objects.get(digest=original_digest).session

        self.assertEqual(self.me(issued["access_token"]).status_code, 401)

        response = self.refresh(issued["refresh_token"])
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])
        replacement = response.json()
        self.assertEqual(replacement["token_type"], "Bearer")
        self.assertNotEqual(replacement["access_token"], issued["access_token"])
        self.assertNotEqual(replacement["refresh_token"], issued["refresh_token"])
        profile = self.me(replacement["access_token"])
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.json()["id"], self.user.pk)
        self.assertEqual(self.me(replacement["refresh_token"]).status_code, 401)

        successor_digest = sha256(replacement["refresh_token"].encode("ascii")).hexdigest()
        successor = RefreshToken.objects.get(digest=successor_digest)
        self.assertEqual(successor.session_id, session.pk)
        self.assertEqual(successor.session.expires_at, session.expires_at)

    def test_reuse_revokes_only_its_own_session(self):
        other_login = create_token_pair(self.user)
        original = self.tokens["refresh_token"]
        refreshed = self.refresh(original)
        self.assertEqual(refreshed.status_code, 200)
        replacement = refreshed.json()["refresh_token"]

        self.assertEqual(self.refresh(original).status_code, 400)
        self.assertEqual(self.refresh(replacement).status_code, 400)
        self.assertEqual(self.refresh(other_login["refresh_token"]).status_code, 200)

    def test_expired_refresh_session_is_rejected(self):
        RefreshSession.objects.filter(user=self.user).update(
            expires_at=timezone.now() - timedelta(seconds=1),
        )
        self.assertEqual(self.refresh(self.tokens["refresh_token"]).status_code, 400)

    def test_inactive_account_cannot_refresh(self):
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        self.assertEqual(self.refresh(self.tokens["refresh_token"]).status_code, 400)

    def test_bad_refresh_credentials_get_a_generic_error(self):
        for payload in ({}, {"refresh_token": 1}, {"refresh_token": "x" * 43}):
            with self.subTest(payload=payload):
                response = self.client.post(
                    reverse("accounts:refresh"),
                    payload,
                    content_type="application/json",
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["error"]["code"], "INVALID_REFRESH_TOKEN")
                self.assertEqual(response.json()["error"]["message"], "Invalid or expired refresh token.")


class LogoutTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(username="logout_test_user")
        cls.first_login = create_token_pair(cls.user)
        cls.second_login = create_token_pair(cls.user)

    def post_token(self, endpoint, token):
        return self.client.post(
            reverse(f"accounts:{endpoint}"),
            {"refresh_token": token},
            content_type="application/json",
        )

    def me(self, token):
        return self.client.get(reverse("accounts:me"), headers={"Authorization": f"Bearer {token}"})

    def test_logout_revokes_only_the_selected_session(self):
        first = self.first_login
        second = self.second_login
        self.assertEqual(self.me(first["access_token"]).status_code, 200)

        response = self.post_token("logout", first["refresh_token"])
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.assertEqual(self.me(first["access_token"]).status_code, 401)
        self.assertEqual(self.post_token("refresh", first["refresh_token"]).status_code, 400)
        self.assertEqual(self.me(second["access_token"]).status_code, 200)
        self.assertEqual(self.post_token("refresh", second["refresh_token"]).status_code, 200)

    def test_logout_with_recently_rotated_token_revokes_the_replacement(self):
        original = self.first_login["refresh_token"]
        rotated = self.post_token("refresh", original)
        self.assertEqual(rotated.status_code, 200)
        replacement = rotated.json()

        self.assertEqual(self.post_token("logout", original).status_code, 204)
        self.assertEqual(self.me(replacement["access_token"]).status_code, 401)
        self.assertEqual(self.post_token("refresh", replacement["refresh_token"]).status_code, 400)

    def test_logout_can_be_repeated_and_hides_unknown_credentials(self):
        token = self.first_login["refresh_token"]
        self.assertEqual(self.post_token("logout", token).status_code, 204)
        self.assertEqual(self.post_token("logout", token).status_code, 204)
        self.assertEqual(self.post_token("logout", "x" * 43).status_code, 204)

    def test_logout_requires_a_refresh_token_in_the_body(self):
        response = self.client.post(reverse("accounts:logout"), {}, content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["error"]["details"]["fields"]["refresh_token"],
            ["Refresh token is required."],
        )


class ConcurrentRefreshTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_two_requests_cannot_rotate_the_same_refresh_token(self):
        user = get_user_model().objects.create_user(username="concurrent_refresh_user")
        token = create_token_pair(user)["refresh_token"]
        ready = Barrier(2)

        def send_refresh():
            try:
                ready.wait(timeout=10)
                return Client().post(
                    reverse("accounts:refresh"),
                    {"refresh_token": token},
                    content_type="application/json",
                )
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = [pool.submit(send_refresh) for _ in range(2)]
            responses = [attempt.result(timeout=15) for attempt in attempts]

        self.assertEqual(sorted(response.status_code for response in responses), [200, 400])
        successor = next(response.json()["refresh_token"] for response in responses if response.status_code == 200)
        replayed_session = self.client.post(
            reverse("accounts:refresh"),
            {"refresh_token": successor},
            content_type="application/json",
        )
        self.assertEqual(replayed_session.status_code, 400)
