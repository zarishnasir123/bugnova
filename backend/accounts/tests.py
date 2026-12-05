from datetime import timedelta
from unittest.mock import patch

import jwt
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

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

        user = get_user_model().objects.get(username="test_sara")
        self.assertEqual(response.json(), {"id": user.pk, "username": user.username})
        self.assertTrue(user.check_password(password))
        self.assertNotEqual(user.password, password)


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

        claims = jwt.decode(
            body["access_token"],
            settings.JWT_SIGNING_KEY,
            algorithms=["HS256"],
            options={"require": ["sub", "token_type", "iat", "exp"]},
        )
        self.assertEqual(claims["sub"], str(self.user.pk))
        self.assertEqual(claims["token_type"], "access")
        self.assertEqual(claims["exp"] - claims["iat"], 900)

    def test_wrong_password_returns_a_generic_error(self):
        response = self.client.post(
            reverse("accounts:login"),
            {"username": self.user.username, "password": "incorrect"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"error": "Invalid username or password."})

    def test_login_rejects_malformed_json(self):
        response = self.client.post(
            reverse("accounts:login"),
            "{",
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"error": "Invalid JSON."})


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
        token = create_access_token(self.user)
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
            token = create_access_token(self.user)

        response = self.client.get(
            reverse("accounts:me"),
            headers={"Authorization": f"Bearer {token}"},
        )

        self.assertEqual(response.status_code, 401)

    def test_inactive_user_requires_authentication(self):
        token = create_access_token(self.user)
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])

        response = self.client.get(
            reverse("accounts:me"),
            headers={"Authorization": f"Bearer {token}"},
        )

        self.assertEqual(response.status_code, 401)
