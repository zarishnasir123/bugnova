import os
import re
from ipaddress import ip_address, ip_network
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from dotenv import dotenv_values


HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.IGNORECASE | re.ASCII)


def load_environment(dotenv_path, environ=None):
    environ = os.environ if environ is None else environ
    mode = environ.get("BUGNOVA_ENV", "development")
    if mode not in {"development", "production"}:
        raise ImproperlyConfigured("BUGNOVA_ENV must be development or production.")
    values = dict(environ)
    if mode == "development":
        local = {key: value for key, value in dotenv_values(dotenv_path).items() if value is not None}
        values = {**local, **values}
    return Environment(mode, values)


class Environment:
    def __init__(self, mode, values):
        self.mode = mode
        self.values = values

    @property
    def production(self):
        return self.mode == "production"

    def required(self, name, *, allow_blank=False):
        value = self.values.get(name)
        if value is None or (not allow_blank and not value.strip()):
            raise ImproperlyConfigured(f"{name} is required.")
        return value

    def flag(self, name, default=False):
        value = self.values.get(name, str(default)).strip().lower()
        if value in {"true", "1"}:
            return True
        if value in {"false", "0"}:
            return False
        raise ImproperlyConfigured(f"{name} must be true or false.")

    def positive_int(self, name, default):
        value = self.values.get(name, str(default)).strip()
        if re.fullmatch(r"[0-9]{1,9}", value) and (number := int(value)) > 0:
            return number
        raise ImproperlyConfigured(f"{name} must be a positive integer.")

    def allowed_hosts(self):
        hosts = self._list("DJANGO_ALLOWED_HOSTS")
        if self.production and not hosts:
            raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS is required in production.")
        if any(not _valid_host(host) for host in hosts):
            raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS must contain exact hosts without ports or wildcards.")
        return hosts

    def origins(self, name):
        origins = set()
        for origin in self._list(name):
            try:
                parsed = urlsplit(origin)
                host, port = parsed.hostname, parsed.port
                authority = f"[{host}]" if host and ":" in host else host
                schemes = {"https"} if self.production else {"http", "https"}
                if (
                    any(character.isspace() or ord(character) < 32 for character in origin)
                    or parsed.scheme not in schemes
                    or authority is None
                    or not _valid_host(authority)
                    or parsed.username is not None
                    or parsed.password is not None
                    or parsed.path
                    or "?" in origin
                    or "#" in origin
                    or port == 0
                    or parsed.netloc.endswith(":")
                ):
                    raise ValueError()
            except ValueError:
                raise ImproperlyConfigured(f"{name} must contain exact HTTP(S) origins without paths.") from None
            default_port = 443 if parsed.scheme == "https" else 80
            if port not in {None, default_port}:
                authority += f":{port}"
            origins.add(f"{parsed.scheme}://{authority}")
        return frozenset(origins)

    def trusted_proxy_networks(self):
        try:
            networks = tuple(ip_network(value) for value in self._list("BUGNOVA_TRUSTED_PROXIES"))
        except ValueError:
            raise ImproperlyConfigured("BUGNOVA_TRUSTED_PROXIES must contain IP addresses or CIDRs.") from None
        if any(network.prefixlen == 0 for network in networks):
            raise ImproperlyConfigured("BUGNOVA_TRUSTED_PROXIES cannot trust all addresses.")
        return networks

    def signing_secrets(self):
        django_key = self.required("DJANGO_SECRET_KEY")
        jwt_key = self.required("JWT_SIGNING_KEY")
        if self.production:
            if len(django_key) < 50 or len(set(django_key)) < 5 or django_key.startswith("django-insecure-"):
                raise ImproperlyConfigured("DJANGO_SECRET_KEY must be a strong production secret.")
            if len(jwt_key.encode("utf-8")) < 32 or len(set(jwt_key)) < 5 or django_key == jwt_key:
                raise ImproperlyConfigured("JWT_SIGNING_KEY must be a strong secret distinct from DJANGO_SECRET_KEY.")
        return django_key, jwt_key

    def _list(self, name):
        return [value.strip() for value in self.values.get(name, "").split(",") if value.strip()]


def _valid_host(host):
    if host.startswith("[") and host.endswith("]"):
        try:
            return ip_address(host[1:-1]).version == 6
        except ValueError:
            return False
    return len(host) <= 253 and all(HOST_LABEL.fullmatch(label) for label in host.split("."))


class TrustedProxyTLSMiddleware:
    """Pass the edge's HTTPS assertion to Django only for configured direct peers."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if settings.BUGNOVA_TRUST_PROXY_PROTO:
            request.META.pop("BUGNOVA_VERIFIED_PROXY_PROTO", None)
            protocol = request.META.get("HTTP_X_FORWARDED_PROTO")
            if protocol in {"http", "https"} and self._trusted_peer(request):
                request.META["BUGNOVA_VERIFIED_PROXY_PROTO"] = protocol
        return self.get_response(request)

    @staticmethod
    def _trusted_peer(request):
        try:
            peer = ip_address(request.META.get("REMOTE_ADDR", ""))
        except ValueError:
            return False
        return any(peer in network for network in settings.BUGNOVA_TRUSTED_PROXY_NETWORKS)
