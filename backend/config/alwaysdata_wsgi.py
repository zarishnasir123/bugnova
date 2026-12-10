"""Entry point for alwaysdata-managed Python WSGI sites.

alwaysdata strips incoming forwarding headers, then sets its own at the edge.
Enable BUGNOVA_ALWAYSDATA_PROXY only for this provider-managed ingress.
"""

from config.wsgi import application as django_application


def application(environ, start_response):
    return django_application({**environ, "BUGNOVA_ALWAYSDATA_EDGE": True}, start_response)
