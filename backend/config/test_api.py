import json

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import include, path

from accounts.test_helpers import issue_access_token
from config.middleware import RequestJSONFormatter
from projects.services import create_project


def unexpected_error(request):
    raise RuntimeError("private-test-database-diagnostic")


urlpatterns = [
    path("api/test-failure/", unexpected_error, name="test-api-failure"),
    path("", include("config.urls")),
]


class APIErrorTests(TestCase):
    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status)
        payload = response.json()
        self.assertEqual(set(payload), {"error", "request_id"})
        self.assertEqual(set(payload["error"]), {"code", "message", "details"})
        self.assertEqual(payload["error"]["code"], code)
        self.assertEqual(payload["request_id"], response.headers["X-Request-ID"])
        self.assertRegex(payload["request_id"], r"^[0-9a-f]{32}$")
        self.assertIn("no-store", response.headers["Cache-Control"])
        return payload["error"]

    def test_framework_errors_use_the_same_envelope_and_keep_headers(self):
        absent = self.client.get("/api/no-such-endpoint/")
        self.assert_error(absent, 404, "NOT_FOUND")
        method = self.client.get("/api/auth/login/")
        self.assert_error(method, 405, "METHOD_NOT_ALLOWED")
        self.assertEqual(method.headers["Allow"], "POST")
        denied = self.client.get("/api/auth/me/")
        self.assert_error(denied, 401, "UNAUTHENTICATED")
        self.assertEqual(denied.headers["WWW-Authenticate"], "Bearer")

    @override_settings(DATA_UPLOAD_MAX_MEMORY_SIZE=32)
    def test_oversized_json_uses_413(self):
        response = self.client.post(
            "/api/auth/login/",
            {"username": "u" * 64, "password": "sample"},
            content_type="application/json",
        )
        self.assert_error(response, 413, "PAYLOAD_TOO_LARGE")

    @override_settings(ROOT_URLCONF=__name__, DEBUG=True)
    def test_unexpected_error_is_generic_and_log_has_correlation_only(self):
        client = Client(raise_request_exception=False)
        with self.assertLogs("bugnova.http", level="ERROR") as captured:
            response = client.get(
                "/api/test-failure/?credential=private-test-query",
                headers={"Authorization": "Bearer private-test-header", "X-Request-ID": "untrusted-request-id"},
            )
        result = self.assert_error(response, 500, "INTERNAL_ERROR")
        self.assertEqual(result["details"], {})
        encoded = RequestJSONFormatter().format(captured.records[0])
        log = json.loads(encoded)
        self.assertEqual(log["request_id"], response.headers["X-Request-ID"])
        self.assertEqual(log["route_name"], "test-api-failure")
        self.assertEqual(log["http_status"], 500)
        self.assertEqual(log["exception_type"], "RuntimeError")
        for hidden in ("private-test-database-diagnostic", "private-test-query", "private-test-header", "untrusted-request-id"):
            self.assertNotIn(hidden, encoded)
            self.assertNotIn(hidden, response.content.decode())

    def test_membership_writes_check_scope_before_parsing_the_body(self):
        users = get_user_model().objects
        lead = users.create_user(username="hardening-test-lead")
        outsider = users.create_user(username="hardening-test-outsider")
        project = create_project(creator=lead, name="Hardening test", key="HARD", description="").project
        path_prefix = f"/api/projects/{project.pk}/members/"
        outsider_header = {"Authorization": f"Bearer {issue_access_token(outsider)}"}
        for method, url in (("POST", path_prefix), ("PATCH", path_prefix + "1/")):
            with self.subTest(method=method):
                response = self.client.generic(method, url, b"{", "application/json", headers=outsider_header)
                self.assert_error(response, 404, "NOT_FOUND")
