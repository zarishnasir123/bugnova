# BugNova API reference

Run Django from `backend/` with the project's virtual environment active.

```powershell
python manage.py migrate
python manage.py runserver
```

- [Swagger UI](http://127.0.0.1:8000/api/docs/) runs requests against the local server.
- [OpenAPI schema](http://127.0.0.1:8000/api/openapi.yaml) defines the request and response contracts. The source is [openapi.yaml](openapi.yaml).

| Method and path | Authentication | Successful response |
|---|---|---|
| `GET /api/health/` | Public | `200` with `{"status": "ok"}` |
| `POST /api/auth/register/` | Public | `201` with the new user's `id` and `username` |
| `POST /api/auth/login/` | Username and password | `200` with `access_token`, `refresh_token`, and `token_type` |
| `POST /api/auth/refresh/` | Refresh token in JSON body | `200` with a new token pair |
| `POST /api/auth/logout/` | Refresh token in JSON body | `204` with an empty body |
| `GET /api/auth/me/` | Bearer access token | `200` with the current user's profile |

## Register

Send an `application/json` body with `username`, `password1`, and `password2`. The two passwords must match. The `email` field is optional. Invalid input or a duplicate username returns `400`. Registration validation errors are grouped by field under `errors`.

## Try login and the protected profile in Swagger

1. In **POST /api/auth/login/**, choose **Try it out**. Enter the username and password of a local test account and select **Execute**.
2. From the `200` response, copy the `access_token`.
3. Select **Authorize** and paste the token into the `bearerAuth` field. Swagger supplies the `Bearer` prefix.
4. In **GET /api/auth/me/**, choose **Try it out** and select **Execute**.

Login returns a generic `400` error for invalid credentials. Access tokens last 15 minutes. The profile request uses `Authorization: Bearer <access_token>` and returns `id`, `username`, `email`, `first_name`, `last_name`, and `is_active`. Missing, invalid, or expired tokens and inactive accounts return `401`.

## Renew access in Swagger

1. In **POST /api/auth/login/**, log in and copy the `refresh_token` from the response.
2. Open **POST /api/auth/refresh/ > Try it out**. Send `{"refresh_token": "<copied refresh token>"}` and select **Execute**. The response contains a new access token and the replacement refresh token.
3. In Swagger **Authorize**, clear the previous authorization if present, then paste the new `access_token`. Run **GET /api/auth/me/** and check for `200` and the same user profile.
4. To verify reuse rejection, submit the original refresh token again. It returns `400` and revokes that refresh session. Submitting the replacement from that session then also returns `400`. Log in again to start a new refresh session.

An access token lasts 15 minutes. The refresh session lasts 7 days from login, and each refresh token is usable once within that window. A client should send one refresh request at a time for a session and use the replacement token for the next renewal. Revoking a session also invalidates access tokens issued for that session, even before their JWT expiry. A missing, invalid, expired, or revoked refresh credential returns `400` with a generic error.

## Log out a session in Swagger

1. Log in twice with the same test account. Keep the two token pairs separate. Authorize with the first access token and confirm **GET /api/auth/me/** returns `200`.
2. In **POST /api/auth/logout/**, send `{"refresh_token": "<first login's refresh token>"}`. Expect `204` and an empty response body. Sending the same request again also returns `204`.
3. Call **GET /api/auth/me/** with the first access token. Expect `401`. Send the first refresh token to **POST /api/auth/refresh/** and expect `400`.
4. Authorize with the second login's access token and confirm **GET /api/auth/me/** still returns `200`. Its refresh token can still be exchanged.

Logout uses the refresh token to identify the session, so it can succeed after the access token expires. Access tokens issued before session binding continue to expire on their original schedule. A fresh login gives tokens linked to a revocable session.

The JSON POST endpoints return `415` when the request media type is unsupported. A malformed JSON body or a body with a non-object JSON value returns `400` with an `error` message.
