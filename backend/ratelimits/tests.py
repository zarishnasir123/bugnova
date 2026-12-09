from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from hmac import compare_digest
from io import StringIO
from ipaddress import ip_network
from threading import Barrier
from unittest.mock import patch

from django.core.management import call_command
from django.db import DatabaseError, connections
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from config.ratelimit import RateLimitMiddleware, client_address

from .models import RateLimitBucket


@override_settings(
    BUGNOVA_TRUSTED_PROXY_NETWORKS=(ip_network("192.0.2.1/32"), ip_network("192.0.2.2/32")),
)
class ClientAddressTests(SimpleTestCase):
    factory = RequestFactory()

    def request(self, remote, forwarded):
        return self.factory.get("/api/projects/", REMOTE_ADDR=remote, HTTP_X_FORWARDED_FOR=forwarded)

    def test_untrusted_peer_cannot_override_its_address(self):
        self.assertEqual(client_address(self.request("198.51.100.7", "198.51.100.8")), "198.51.100.7")

    def test_uses_first_untrusted_hop_from_right(self):
        request = self.request("192.0.2.1", "198.51.100.99, 198.51.100.7, 192.0.2.2")
        self.assertEqual(client_address(request), "198.51.100.7")

    def test_ipv4_mapped_and_native_addresses_share_identity(self):
        request = self.request("::ffff:198.51.100.7", "198.51.100.8")
        self.assertEqual(client_address(request), "198.51.100.7")

    def test_malformed_or_entirely_trusted_chain_falls_back_to_peer(self):
        for forwarded in ("198.51.100.7, malformed", "192.0.2.2", ""):
            with self.subTest(forwarded=forwarded):
                self.assertEqual(client_address(self.request("192.0.2.1", forwarded)), "192.0.2.1")


@override_settings(
    BUGNOVA_API_RATE_LIMIT=2,
    BUGNOVA_API_RATE_WINDOW=86400,
    BUGNOVA_AUTH_RATE_LIMIT=1,
    BUGNOVA_AUTH_RATE_WINDOW=86400,
    BUGNOVA_TRUSTED_PROXY_NETWORKS=(),
)
class RateLimitTests(TestCase):
    factory = RequestFactory()

    def setUp(self):
        self.middleware = RateLimitMiddleware(lambda request: HttpResponse(status=204))

    def test_global_budget_is_per_ip_and_stores_only_keyed_digest(self):
        for forwarded in ("198.51.100.1", "198.51.100.2"):
            self.assertEqual(self.middleware(self.factory.get(
                "/api/projects/", REMOTE_ADDR="198.51.100.7", HTTP_X_FORWARDED_FOR=forwarded,
            )).status_code, 204)

        response = self.middleware(self.factory.get("/api/projects/", REMOTE_ADDR="198.51.100.7"))
        self.assertEqual(response.status_code, 429)
        self.assertGreaterEqual(int(response["Retry-After"]), 1)
        self.assertLessEqual(int(response["Retry-After"]), 86400)
        key = RateLimitBucket.objects.get().key
        self.assertRegex(key, r"^[0-9a-f]{64}$")
        raw_hash = sha256(b"api:198.51.100.7").hexdigest()
        self.assertFalse(compare_digest(raw_hash, key))

        next_source = self.middleware(self.factory.get("/api/projects/", REMOTE_ADDR="198.51.100.8"))
        self.assertEqual(next_source.status_code, 204)

    @override_settings(BUGNOVA_API_RATE_LIMIT=10)
    def test_auth_budget_is_shared_across_auth_routes_and_does_not_apply_to_logout(self):
        with patch.object(self.middleware, "get_response", return_value=HttpResponse(status=204)) as view:
            self.assertEqual(self.middleware(self.factory.post("/api/auth/login/")).status_code, 204)
            self.assertEqual(self.middleware(self.factory.post("/api/auth/register/")).status_code, 429)
            self.assertEqual(self.middleware(self.factory.post("/api/auth/refresh/")).status_code, 429)
            self.assertEqual(self.middleware(self.factory.post("/api/auth/logout/")).status_code, 204)
            self.assertEqual(view.call_count, 2)

    def test_api_error_envelope_and_headers_survive_throttling(self):
        for _ in range(2):
            self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)

        response = self.client.get("/api/auth/me/")
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json()["error"]["code"], "RATE_LIMITED")
        self.assertEqual(response.json()["request_id"], response["X-Request-ID"])
        self.assertGreaterEqual(int(response["Retry-After"]), 1)

    def test_bucket_resets_after_expiry(self):
        request = self.factory.get("/api/projects/")
        self.middleware(request)
        RateLimitBucket.objects.update(hits=100, expires_at=timezone.now() - timedelta(seconds=1))

        self.assertEqual(self.middleware(request).status_code, 204)
        self.assertEqual(RateLimitBucket.objects.get().hits, 1)

    def test_throttling_failure_returns_generic_unavailable_response(self):
        with patch("config.ratelimit._increment_buckets", side_effect=DatabaseError("private backend details")):
            response = self.middleware(self.factory.get("/api/projects/"))
        self.assertEqual(response.status_code, 503)
        self.assertNotIn(b"private backend details", response.content)

    def test_excludes_health_docs_preflight_and_non_api_paths(self):
        requests = [
            self.factory.get("/api/health/"),
            self.factory.get("/api/docs/"),
            self.factory.get("/api/openapi.yaml"),
            self.factory.options("/api/projects/"),
            self.factory.get("/admin/"),
        ]
        for request in requests:
            self.assertEqual(self.middleware(request).status_code, 204)
        self.assertFalse(RateLimitBucket.objects.exists())

    def test_cleanup_prunes_only_expired_buckets(self):
        now = timezone.now()
        RateLimitBucket.objects.create(key="a" * 64, expires_at=now - timedelta(minutes=1))
        RateLimitBucket.objects.create(key="b" * 64, expires_at=now + timedelta(minutes=1))
        call_command("prune_rate_limits", stdout=StringIO())
        self.assertEqual(list(RateLimitBucket.objects.values_list("key", flat=True)), ["b" * 64])


@override_settings(
    BUGNOVA_API_RATE_LIMIT=1,
    BUGNOVA_API_RATE_WINDOW=86400,
    BUGNOVA_TRUSTED_PROXY_NETWORKS=(),
)
class ConcurrentRateLimitTests(TransactionTestCase):
    def test_shared_budget_cannot_be_overrun_by_two_requests(self):
        barrier = Barrier(2)

        def count_one_request():
            try:
                request = RequestFactory().get("/api/projects/")
                middleware = RateLimitMiddleware(lambda request: HttpResponse(status=204))
                barrier.wait(timeout=10)
                return middleware(request).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(count_one_request) for _ in range(2)]
            statuses = sorted(future.result(timeout=15) for future in futures)

        self.assertEqual(statuses, [204, 429])
        self.assertEqual(RateLimitBucket.objects.get().hits, 2)
