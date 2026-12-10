from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.exceptions import ImproperlyConfigured
from django.test import RequestFactory, SimpleTestCase, override_settings

from .deployment import mount_wsgi
from .environment import Environment, TrustedProxyTLSMiddleware, load_environment
from .ratelimit import client_address


class DeploymentEnvironmentTests(SimpleTestCase):
    def test_production_reads_only_explicit_private_settings_file(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "production.env"
            path.write_text(
                "DB_NAME=dedicated_demo\nDB_USER=source\nDB_PASSWORD='literal$token'\n",
                encoding="utf-8",
            )
            path.chmod(0o600)
            environment = load_environment(Path(directory) / ".env", {
                "BUGNOVA_ENV": "production",
                "BUGNOVA_PRODUCTION_ENV_FILE": str(path),
                "DB_USER": "override",
            })
            self.assertEqual(environment.required("DB_NAME"), "dedicated_demo")
            self.assertEqual(environment.required("DB_USER"), "override")
            self.assertEqual(environment.required("DB_PASSWORD"), "literal$token")

    def test_production_refuses_relative_secret_file(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "absolute regular file"):
            load_environment(None, {
                "BUGNOVA_ENV": "production",
                "BUGNOVA_PRODUCTION_ENV_FILE": "production.env",
            })

    def test_prefix_and_database_tls_validation(self):
        self.assertEqual(Environment("production", {"BUGNOVA_URL_PREFIX": "/bugnova/"}).url_prefix(), "/bugnova")
        for prefix in ("bugnova", "//example.com", "/bugnova/..", "/bugnova?q=1", "/bugnova//"):
            with self.subTest(prefix=prefix):
                with self.assertRaises(ImproperlyConfigured):
                    Environment("production", {"BUGNOVA_URL_PREFIX": prefix}).url_prefix()
        self.assertEqual(Environment("development", {}).database_options()["sslmode"], "prefer")
        self.assertEqual(Environment("production", {}).database_options()["sslmode"], "require")
        with self.assertRaises(ImproperlyConfigured):
            Environment("production", {"DB_SSLMODE": "disable"}).database_options()


class WSGIMountTests(SimpleTestCase):
    def test_preserved_trimmed_and_wsgi_mounted_paths_resolve_identically(self):
        calls = []

        def application(environ, start_response):
            calls.append((environ["SCRIPT_NAME"], environ["PATH_INFO"], environ["QUERY_STRING"]))
            return [b"OK"]

        mounted = mount_wsgi(application, "/bugnova")
        for script, path in (
            ("", "/bugnova/api/health/"), ("", "/api/health/"), ("/bugnova", "/api/health/"),
        ):
            self.assertEqual(mounted({"SCRIPT_NAME": script, "PATH_INFO": path, "QUERY_STRING": "a=1"}, None), [b"OK"])
        self.assertEqual(calls, [("/bugnova", "/api/health/", "a=1")] * 3)

    def test_unrelated_wsgi_mount_is_not_routed(self):
        def rejected(environ, start_response):
            self.fail("Wrong mount reached the application")

        statuses = []
        mount_wsgi(rejected, "/bugnova")(
            {"SCRIPT_NAME": "/bookmark"}, lambda status, headers: statuses.append(status),
        )
        self.assertEqual(statuses, ["404 Not Found"])


@override_settings(
    BUGNOVA_ALWAYSDATA_PROXY=True,
    BUGNOVA_TRUST_PROXY_PROTO=False,
    BUGNOVA_TRUSTED_PROXY_NETWORKS=(),
    SECURE_PROXY_SSL_HEADER=("BUGNOVA_VERIFIED_PROXY_PROTO", "https"),
)
class ManagedProxyTests(SimpleTestCase):
    def test_only_managed_entry_point_can_trust_sanitized_edge_headers(self):
        middleware = TrustedProxyTLSMiddleware(lambda request: (request.is_secure(), client_address(request)))
        factory = RequestFactory()
        headers = {"X-Forwarded-Proto": "https", "X-Real-IP": "192.0.2.3", "Bugnova-Alwaysdata-Edge": "true"}
        self.assertEqual(
            middleware(factory.get("/", headers=headers, REMOTE_ADDR="192.0.2.2")),
            (False, "192.0.2.2"),
        )
        self.assertEqual(
            middleware(factory.get("/", headers=headers, REMOTE_ADDR="192.0.2.2", BUGNOVA_ALWAYSDATA_EDGE=True)),
            (True, "192.0.2.3"),
        )
