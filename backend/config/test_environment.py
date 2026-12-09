from pathlib import Path
from tempfile import TemporaryDirectory
from ipaddress import ip_network

from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from .cors import APICorsMiddleware
from .environment import Environment, TrustedProxyTLSMiddleware, load_environment


class EnvironmentTests(SimpleTestCase):
    def test_development_uses_dotenv_but_preserves_process_precedence(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text("DB_NAME=from-file\nDB_USER=local-only\n", encoding="utf-8")

            dev = load_environment(path, {"DB_NAME": "from-process"})
            self.assertFalse(dev.production)
            self.assertEqual(dev.required("DB_NAME"), "from-process")
            self.assertEqual(dev.required("DB_USER"), "local-only")

            prod = load_environment(path, {"BUGNOVA_ENV": "production", "DB_NAME": "from-process"})
            self.assertTrue(prod.production)
            with self.assertRaisesMessage(ImproperlyConfigured, "DB_USER is required"):
                prod.required("DB_USER")

    def test_production_requires_exact_hosts_and_distinct_strong_keys(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "DJANGO_ALLOWED_HOSTS is required"):
            Environment("production", {}).allowed_hosts()
        with self.assertRaisesMessage(ImproperlyConfigured, "without ports or wildcards"):
            Environment("production", {"DJANGO_ALLOWED_HOSTS": "*"}).allowed_hosts()
        self.assertEqual(
            Environment("production", {"DJANGO_ALLOWED_HOSTS": "api.example.com, [::1]"}).allowed_hosts(),
            ["api.example.com", "[::1]"],
        )

        key = "test-key-material-" * 4
        with self.assertRaisesMessage(ImproperlyConfigured, "distinct from DJANGO_SECRET_KEY"):
            Environment("production", {"DJANGO_SECRET_KEY": key, "JWT_SIGNING_KEY": key}).signing_secrets()

    def test_origins_are_exact_and_production_requires_https(self):
        dev = Environment("development", {"ORIGINS": "http://localhost:5173,https://UI.EXAMPLE.COM:443"})
        self.assertEqual(dev.origins("ORIGINS"), {"http://localhost:5173", "https://ui.example.com"})
        for value in ("*", "null", "http://ui.example.com", "https://ui.example.com/path", "https://user@example.com"):
            with self.subTest(value=value):
                with self.assertRaisesMessage(ImproperlyConfigured, "exact HTTP(S) origins"):
                    Environment("production", {"ORIGINS": value}).origins("ORIGINS")

    def test_proxy_network_cannot_match_all_addresses(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "cannot trust all addresses"):
            Environment("production", {"BUGNOVA_TRUSTED_PROXIES": "0.0.0.0/0"}).trusted_proxy_networks()


@override_settings(BUGNOVA_CORS_ALLOWED_ORIGINS=frozenset({"https://ui.example.com"}))
class APICorsTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.middleware = APICorsMiddleware(lambda request: HttpResponse("forwarded"))

    def test_allowed_post_preflight_does_not_forward_to_view(self):
        request = self.factory.options("/api/auth/login/", headers={
            "Origin": "https://ui.example.com",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        })

        response = self.middleware(request)

        self.assertEqual(response.status_code, 204)
        self.assertEqual(response["Access-Control-Allow-Origin"], "https://ui.example.com")
        self.assertIn("Authorization", response["Access-Control-Allow-Headers"])
        self.assertIn("Origin", response["Vary"])
        self.assertNotIn("Access-Control-Allow-Credentials", response)

    def test_different_origin_or_unsupported_request_header_denies_preflight(self):
        for origin, requested_header in (
            ("https://ui.example.com.evil.test", "authorization"),
            ("https://ui.example.com", "x-unexpected-header"),
        ):
            with self.subTest(origin=origin, requested_header=requested_header):
                request = self.factory.options("/api/auth/login/", headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": requested_header,
                })
                response = self.middleware(request)
                self.assertEqual(response.status_code, 403)
                self.assertIn("Origin", response["Vary"])
                self.assertNotIn("Access-Control-Allow-Origin", response)

    def test_actual_api_response_varies_even_without_an_allowed_origin(self):
        for origin in ("https://other.example.com", "https://ui.example.com", None):
            with self.subTest(origin=origin):
                headers = {"Origin": origin} if origin is not None else {}
                response = self.middleware(self.factory.get("/api/auth/me/", headers=headers))

                self.assertIn("Origin", response["Vary"])
                if origin == "https://ui.example.com":
                    self.assertEqual(response["Access-Control-Allow-Origin"], origin)
                    self.assertIn("X-Request-ID", response["Access-Control-Expose-Headers"])
                else:
                    self.assertNotIn("Access-Control-Allow-Origin", response)
                self.assertNotIn("Access-Control-Allow-Credentials", response)

    def test_admin_has_no_cors_headers(self):
        response = self.middleware(self.factory.get("/admin/", headers={"Origin": "https://ui.example.com"}))
        self.assertNotIn("Access-Control-Allow-Origin", response)


@override_settings(
    BUGNOVA_TRUST_PROXY_PROTO=True,
    BUGNOVA_TRUSTED_PROXY_NETWORKS=(ip_network("10.0.0.0/24"),),
    SECURE_PROXY_SSL_HEADER=("BUGNOVA_VERIFIED_PROXY_PROTO", "https"),
)
class TrustedProxyTLSTests(SimpleTestCase):
    def test_only_direct_trusted_proxy_with_single_protocol_can_mark_tls(self):
        factory = RequestFactory()
        middleware = TrustedProxyTLSMiddleware(lambda request: request.is_secure())
        for peer, header, expected in (
            ("10.0.0.1", "https", True),
            ("192.0.2.1", "https", False),
            ("10.0.0.1", "https,http", False),
            ("10.0.0.1", "http", False),
        ):
            with self.subTest(peer=peer, header=header):
                request = factory.get("/", headers={"X-Forwarded-Proto": header}, REMOTE_ADDR=peer)
                self.assertEqual(middleware(request), expected)
