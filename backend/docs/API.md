# BugNova API reference

Run Django from `backend/` with the project's virtual environment active.

```powershell
python manage.py runserver
```

- [Swagger UI](http://127.0.0.1:8000/api/docs/) runs requests against the local server.
- [OpenAPI schema](http://127.0.0.1:8000/api/openapi.yaml) defines the request and response contracts. The source is [openapi.yaml](openapi.yaml).

| Method and path | Authentication | Successful response |
|---|---|---|
| `GET /api/health/` | Public | `200` with `{"status": "ok"}` |
| `POST /api/auth/register/` | Public | `201` with the new user's `id` and `username` |
| `POST /api/auth/login/` | Public | `200` with `access_token` and `token_type` |
| `GET /api/auth/me/` | Bearer access token | `200` with the current user's profile |

## Register

Send an `application/json` body with `username`, `password1`, and `password2`. The two passwords must match. The `email` field is optional. Invalid input or a duplicate username returns `400`. Registration validation errors are grouped by field under `errors`.

## Try login and the protected profile in Swagger

1. In **POST /api/auth/login/**, choose **Try it out**. Enter the username and password of a local test account and select **Execute**.
2. From the `200` response, copy the `access_token`.
3. Select **Authorize** and paste the token into the `bearerAuth` field. Swagger supplies the `Bearer` prefix.
4. In **GET /api/auth/me/**, choose **Try it out** and select **Execute**.

Login returns a generic `400` error for invalid credentials. Access tokens last 15 minutes. The profile request uses `Authorization: Bearer <access_token>` and returns `id`, `username`, `email`, `first_name`, `last_name`, and `is_active`. Missing, invalid, or expired tokens and inactive accounts return `401`.

Both JSON POST endpoints return `415` when the request media type is unsupported. A malformed JSON body or a body with a non-object JSON value returns `400` with an `error` message.
