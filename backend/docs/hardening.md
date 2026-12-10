# Backend hardening

## Authentication and project permissions

JWT verification requires a signed, unexpired access token with a user ID and a session ID. The server checks that the session belongs to the active user and has neither expired nor been revoked. The 15-minute access lifetime is also bounded by the seven-day session. Sign in again if using an old access token issued without a session ID.

Refresh credentials remain opaque, are stored as digests, and rotate on use. Replay revokes the current refresh session. Logout revokes that session without affecting other logins. Project membership and roles are read from the database. Membership writes check the caller's project and Lead role before parsing the body, then check permission again under the transaction lock.

Registration enforces case-insensitive usernames at the PostgreSQL level. Concurrent registrations for the same name return a field validation error for the losing request. Unrelated database failures return a generic server error.

## Development and production

Copy the root `.env.example` to `.env` in development and fill in the database settings and two separate signing secrets. Existing process variables take precedence. Generate independent values using a secure generator and store them outside Git.

Set `BUGNOVA_ENV=production` in the deployment process environment. Production uses process variables and can load an explicit private file from `BUGNOVA_PRODUCTION_ENV_FILE`. It disables debug output, requires exact values in `DJANGO_ALLOWED_HOSTS` and requires distinct, strong `DJANGO_SECRET_KEY` and `JWT_SIGNING_KEY`. Provide the PostgreSQL `DB_*` settings through the deployment secret store. The private file must be an absolute path. Restrict it to owner access on Linux with `chmod 600`. Existing process values take precedence.

Production turns on HTTPS redirects and secure session and CSRF cookies. `DJANGO_HSTS_SECONDS` defaults to 3600 and can be set to `0` when a verified hosting edge sends the host-wide HSTS policy. Configure `DJANGO_HSTS_INCLUDE_SUBDOMAINS` and `DJANGO_HSTS_PRELOAD` only when TLS coverage and rollout policy permit them. Set `BUGNOVA_TRUST_PROXY_PROTO=true` only when the TLS edge overwrites incoming forwarding headers and the direct peer addresses are listed in `BUGNOVA_TRUSTED_PROXIES`. Restrict direct access to the production application server when TLS terminates at the edge. Django's deployment checker may flag intentionally deferred HSTS options. [Django deployment checklist](https://docs.djangoproject.com/en/6.0/howto/deployment/checklist/)

On the deployment host, use the production process environment when running the deployment checks and migrations.

```powershell
python manage.py check --deploy
python manage.py migrate
python manage.py collectstatic --noinput
```

## Request errors and logs

API failures share `error.code`, `error.message`, `error.details` and `request_id`. Field validation entries are in `error.details.fields` and release blockers in `error.details.blockers`. Existing success payloads and logout's empty `204` response are preserved. Older consumers of string-shaped `error` or top-level `errors` should use the new paths. [API contract](API.md#api-errors-and-request-ids)

Every API request gets a server-generated `X-Request-ID`. Match it to the JSON `bugnova.http` log entry, which contains the route name, method, status, duration and an exception class when available. These logs omit raw URLs, query strings, request bodies, cookies, authorization headers and exception messages. Apply equivalent redaction at the reverse proxy. Unexpected errors return a generic JSON error, including in development.

## Rate limits and request size

| Budget | Default | Usage |
|---|---:|---|
| `BUGNOVA_API_RATE_LIMIT` and `BUGNOVA_API_RATE_WINDOW` | 600 requests per 60 seconds | Shared API budget per IP |
| `BUGNOVA_AUTH_RATE_LIMIT` and `BUGNOVA_AUTH_RATE_WINDOW` | 12 requests per 60 seconds | Additional shared IP budget for login, registration and refresh |
| `BUGNOVA_MAX_REQUEST_BYTES` | 1048576 bytes | JSON parsing limit |

Set a request-size limit at the ingress as well. Django's JSON limit applies when the application parses the body.

PostgreSQL updates the fixed-window counters atomically for all workers. The stored keys are HMAC digests of addresses, and forwarding headers influence identity only for configured proxy peers. Co-located users behind a shared IP share a budget. Health, Swagger and preflight are exempt. Logout remains available after exhausting the stricter auth budget, subject to the general API budget.

A limited request returns `429` with `Retry-After` in seconds. If the limiter store is unavailable, protected traffic returns a generic `503`. Run `python manage.py prune_rate_limits` on the deployment scheduler to delete expired buckets.

The [analytics benchmark](analytics-performance.md) predates this middleware. The per-IP limiter adds one shared counter statement to protected requests.

## React integration and token storage

For direct Bearer requests from a separate React origin, set `BUGNOVA_CORS_ALLOWED_ORIGINS` to an exact value such as `http://localhost:5173` in development. Use HTTPS origins in production. The allowed API preflight headers include `Authorization` and `Content-Type`. JavaScript can read `X-Request-ID` and `Retry-After` on allowed responses. Direct Bearer requests use `credentials: "omit"`. [CORS configuration reference](https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/CORS)

The planned browser architecture uses a same-origin backend-for-frontend. It sends sign-in requests to BugNova, keeps the access and refresh credentials server-side, and issues an opaque browser session cookie with `Secure`, `HttpOnly` and `SameSite=Lax`. Protect state-changing requests with CSRF tokens and origin checks. The server serializes refresh per login session, replaces the rotated credential, and clears its local session on logout. Keep BugNova bearer and refresh tokens out of browser storage and URLs. The existing JSON token endpoints support Swagger, diagnostics and the future server-side client. [OWASP session management](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)

## Verify locally

1. In `/api/docs/`, call `GET /api/auth/me/` before authorizing. Expect `401`, `WWW-Authenticate: Bearer` and a request ID. Log in, authorize, then repeat the request and expect `200`.
2. Send malformed JSON to login. Expect `400` with `error.code = INVALID_JSON`. Match the request ID in the console log.
3. On a disposable development database, lower `BUGNOVA_AUTH_RATE_LIMIT`, restart the server and issue requests within the same window. Expect `429` and use `Retry-After` before retrying.
4. Configure the local React origin and inspect an `OPTIONS` preflight. Expect `204` with the exact origin. An unlisted preflight receives `403`.
