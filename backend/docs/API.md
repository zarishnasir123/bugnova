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

## Projects and memberships

Authorize with an access token in Swagger. Each project and membership route ends with a trailing slash.

| Method and path | Required membership | Successful response |
|---|---|---|
| POST /api/projects/ | Signed-in user | 201 with the project and `my_role: LEAD` |
| GET /api/projects/ | Signed-in user | 200 with `count` and project summaries, scoped to active memberships |
| GET /api/projects/{id}/ | Active member | 200 with project details and the caller's role |
| GET /api/projects/{id}/members/ | Active member | 200 with `members`, active by default. Leads can use `?is_active=false` for inactive memberships, including those of deactivated accounts |
| POST /api/projects/{id}/members/ | Active lead | 201 for a new membership, 200 for a reactivated membership, 409 if the user is already an active member |
| PATCH /api/projects/{id}/members/{member_id}/ | Active lead | 200 with the updated membership |

To create a project, send `{"name": "E-commerce Application", "key": "ecom", "description": "Online shopping platform"}`. The server saves `ECOM`, derives `created_by` from the access token and assigns the creator `LEAD`. The database saves both rows in the same transaction. Sending the normalized key again returns `409`. Sending `created_by` or `my_role` in the body returns `400`.

To add a team member, send `{"user_id": 2, "role": "QA"}` using an active user's actual ID. The response includes the project ID and membership ID. Re-adding an inactive membership reuses its ID. Adding a user who is already an active member returns `409`; change an active member's role with PATCH. Use the membership ID from the response with PATCH to change `role`, `is_active`, or both. The last active lead cannot be removed or demoted through the API. A developer with unfinished assigned bugs (any status except `CLOSED`) cannot be deactivated or moved to another role; reassign those bugs first, or the request returns `409`.

The project list returns `id`, `name`, `key`, and `my_role` per project. `count` is the number of visible projects. An account with no active memberships receives `{"count": 0, "projects": []}`.

### Project permissions

The access token identifies the caller and their login session. Project authorization reads the current membership from the database on each protected request. Role changes take effect on the next request with the same valid token.

| Action within a project | Lead | Developer | QA |
|---|---|---|---|
| View the project and active roster | Yes | Yes | Yes |
| View inactive memberships | Yes | No | No |
| Add, update, or deactivate memberships | Yes | No | No |

Project creation is available to any authenticated user. The permissions above apply to active project memberships.

Use a second test account to verify access. A project is absent from the account's list when the account lacks an active membership in that project. Its detail endpoint then returns `404`. Once added to the team, it can read the project. A non-lead member receives `403` when attempting a membership change.

## Bugs

| Method and path | Required membership | Successful response |
|---|---|---|
| POST /api/projects/{id}/bugs/ | Active member (LEAD, DEVELOPER or QA) | 201 with the new bug |
| GET /api/projects/{id}/bugs/ | Active member | 200 with one page of matching bugs, newest first |
| GET /api/projects/{id}/bugs/{bug_id}/ | Active member | 200 with the full bug |
| PATCH /api/projects/{id}/bugs/{bug_id}/ | Reporter or active lead, while the bug is NEW | 200 with the updated bug |
| POST /api/projects/{id}/bugs/{bug_id}/triage/ | Active lead | 200 with the triaged bug |
| PATCH /api/projects/{id}/bugs/{bug_id}/assignment/ | Active lead | 200 with the reassigned bug |

To report a bug, send all five text fields: `title`, `description`, `steps_to_reproduce`, `expected_result` and `actual_result`. Missing, empty or whitespace-only text returns `400`, and `title` allows up to 200 characters. The server sets `reporter_id` from the access token, `project_id` from the URL and `status` to `NEW`. `assignee_id`, `severity` and `priority` stay `null` until triage; sending them, or `status`, returns `400`. A caller without an active membership in the project receives `404`, even when the body is invalid. The bug and its `BUG_REPORTED` audit event are saved in the same transaction.

The bug list returns 20 bugs per page, newest first, with the bug ID breaking ties: `{"count": 42, "page": 1, "page_size": 20, "total_pages": 3, "results": [...]}`. Each result has `id`, `title`, `status`, `severity`, `priority`, `assignee_id`, `assignee_username` and `created_at`; triage fields are `null` until triage. Optional query parameters combine with AND: `search` (case-insensitive match in the title or description), `status`, `severity`, `priority`, `assignee_id` and `page`, for example `GET /api/projects/1/bugs/?status=TRIAGED&severity=CRITICAL&page=1`. An empty value means no filter. An invalid value, an unknown parameter or a page past the last one returns `400`. Bugs of other projects are never included, and a caller without an active membership receives `404`.

Bug details look up the bug by its ID and the project ID together. A bug of another project returns `404` with `Bug not found.`, exactly like a bug that does not exist. A caller without an active membership receives `404` with `Project not found.`

To edit a report, send one or more of the five report fields. Only the reporter or an active lead can edit (`403` otherwise), and only while the status is `NEW` (`409` otherwise). `status`, `reporter_id`, `assignee_id`, `severity` and `priority` return `400`, because their own operations change them. The changed fields are saved with a `BUG_EDITED` audit event; a request that changes nothing records no event.

To triage, an active lead sends `{"severity": "CRITICAL", "priority": "URGENT", "assignee_id": 2}`. Severity is the impact of the problem and priority is how soon the team fixes it. Severity choices are `CRITICAL`, `HIGH`, `MEDIUM` and `LOW`; priority choices are `URGENT`, `HIGH`, `NORMAL` and `LOW`. The assignee must be an active `DEVELOPER` of the same project, or the request returns `400`. Only a `NEW` bug can be triaged (`409` otherwise). The bug becomes `TRIAGED`, and a `BUG_TRIAGED` audit event is saved in the same transaction. Other members receive `403`, even when the body is also invalid.

To reassign, an active lead sends `{"assignee_id": 5, "reason": "Bilal is unavailable"}`. Only a `TRIAGED` or `IN_PROGRESS` bug can be reassigned, and only to another active `DEVELOPER` of the same project. The current assignee or another status returns `409`. An `IN_PROGRESS` bug returns to `TRIAGED`, so the new developer starts the work again. `reason` is optional and is saved with the `BUG_REASSIGNED` audit event.
