"""Normalize requests reaching a prefix-mounted WSGI application."""


def mount_wsgi(application, prefix):
    def mounted(environ, start_response):
        script_name = environ.get("SCRIPT_NAME", "")
        if script_name not in {"", prefix}:
            start_response("404 Not Found", [("Content-Type", "text/plain; charset=utf-8")])
            return [b"Not found."]

        path = environ.get("PATH_INFO", "")
        if path == prefix or path.startswith(prefix + "/"):
            path = path[len(prefix):]

        return application(
            {**environ, "SCRIPT_NAME": prefix, "PATH_INFO": path or "/"},
            start_response,
        )

    return mounted
