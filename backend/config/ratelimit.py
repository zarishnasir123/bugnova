"""Shared, PostgreSQL-backed fixed-window request limits."""

from ipaddress import ip_address

from django.conf import settings
from django.db import DatabaseError, connection
from django.utils.crypto import salted_hmac

from config.api import api_error
from config.environment import is_alwaysdata_edge
from ratelimits.models import RateLimitBucket


_EXEMPT_PATHS = {
    "/api/health/",
    "/api/docs/",
    "/api/openapi.yaml",
}
_AUTH_PATHS = {
    "/api/auth/login",
    "/api/auth/register",
    "/api/auth/refresh",
}


class RateLimitMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info
        if not path.startswith("/api/") or path in _EXEMPT_PATHS or request.method == "OPTIONS":
            return self.get_response(request)

        request.get_host()
        address = client_address(request)
        windows = {
            _bucket_key("api", address): (settings.BUGNOVA_API_RATE_LIMIT, settings.BUGNOVA_API_RATE_WINDOW)
        }
        if request.method == "POST" and path.rstrip("/") in _AUTH_PATHS:
            windows[_bucket_key("auth", address)] = (
                settings.BUGNOVA_AUTH_RATE_LIMIT,
                settings.BUGNOVA_AUTH_RATE_WINDOW,
            )

        try:
            blocked_for = _increment_buckets(windows)
        except DatabaseError:
            return api_error("SERVICE_UNAVAILABLE", "Request throttling temporarily unavailable.", status=503)

        if blocked_for:
            return api_error(
                "RATE_LIMITED", "Too many requests.", status=429,
                headers={"Retry-After": str(blocked_for)},
            )
        return self.get_response(request)


def client_address(request):
    """Use the immediate peer unless a trusted proxy supplied the forwarding chain."""
    if is_alwaysdata_edge(request) and (address := _parse_address(request.headers.get("X-Real-IP", ""))):
        return str(address)
    peer = _parse_address(request.META.get("REMOTE_ADDR", ""))
    if peer is None:
        return "unknown"

    trusted = settings.BUGNOVA_TRUSTED_PROXY_NETWORKS

    def is_trusted(address):
        return any(address in network for network in trusted)

    if is_trusted(peer):
        forwarded = request.headers.get("X-Forwarded-For", "")
        for hop in reversed(forwarded.split(",")):
            address = _parse_address(hop.strip())
            if address is None:
                return str(peer)
            if not is_trusted(address):
                return str(address)
    return str(peer)


def _parse_address(value):
    if "%" in value:
        return None
    try:
        address = ip_address(value)
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def _bucket_key(scope, address):
    return salted_hmac("bugnova.rate-limit", f"{scope}:{address}", algorithm="sha256").hexdigest()


def _increment_buckets(windows):
    """Increment one or two scopes atomically using PostgreSQL's shared clock."""
    table = connection.ops.quote_name(RateLimitBucket._meta.db_table)
    window_values = ", ".join(["(%s::varchar, %s::integer)"] * len(windows))
    parameters = [
        parameter for key, (_, duration) in windows.items() for parameter in (key, duration)
    ]
    # A consistent lock order lets an auth request charge both scopes in one statement.
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            WITH windows(key, duration) AS (VALUES {window_values})
            INSERT INTO {table} AS bucket (key, hits, expires_at)
            SELECT key, 1, TO_TIMESTAMP(
                (FLOOR(EXTRACT(EPOCH FROM STATEMENT_TIMESTAMP()) / duration) + 1) * duration
            )
            FROM windows
            ORDER BY key
            ON CONFLICT (key) DO UPDATE SET
                hits = CASE WHEN bucket.expires_at < EXCLUDED.expires_at THEN 1 ELSE bucket.hits + 1 END,
                expires_at = GREATEST(bucket.expires_at, EXCLUDED.expires_at)
            RETURNING key, hits,
                GREATEST(1, CEIL(EXTRACT(EPOCH FROM (expires_at - STATEMENT_TIMESTAMP()))))
            """,
            parameters,
        )
        return max(
            (int(seconds) for key, hits, seconds in cursor.fetchall() if hits > windows[key][0]),
            default=0,
        )
