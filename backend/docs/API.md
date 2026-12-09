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

The bug list returns 20 bugs per page, newest first, with the bug ID breaking ties: `{"count": 42, "page": 1, "page_size": 20, "total_pages": 3, "results": [...]}`. Each result has `id`, `title`, `status`, `severity`, `priority`, `assignee_id`, `assignee_username`, `created_at` and `fix_attempt`; triage fields are `null` until triage. Optional query parameters combine with AND: `search` (case-insensitive match in the title or description), `status`, `severity`, `priority`, `assignee_id` and `page`, for example `GET /api/projects/1/bugs/?status=TRIAGED&severity=CRITICAL&page=1`. An empty value means no filter. An invalid value, an unknown parameter or a page past the last one returns `400`. Bugs of other projects are never included, and a caller without an active membership receives `404`.

Bug details look up the bug by its ID and the project ID together. A bug of another project returns `404` with `Bug not found.`, exactly like a bug that does not exist. A caller without an active membership receives `404` with `Project not found.`

To edit a report, send one or more of the five report fields. Only the reporter or an active lead can edit (`403` otherwise), and only while the status is `NEW` (`409` otherwise). `status`, `reporter_id`, `assignee_id`, `severity` and `priority` return `400`, because their own operations change them. The changed fields are saved with a `BUG_EDITED` audit event; a request that changes nothing records no event.

To triage, an active lead sends `{"severity": "CRITICAL", "priority": "URGENT", "assignee_id": 2}`. Severity is the impact of the problem and priority is how soon the team fixes it. Severity choices are `CRITICAL`, `HIGH`, `MEDIUM` and `LOW`; priority choices are `URGENT`, `HIGH`, `NORMAL` and `LOW`. The assignee must be an active `DEVELOPER` of the same project, or the request returns `400`. Only a `NEW` bug can be triaged (`409` otherwise). The bug becomes `TRIAGED`, and a `BUG_TRIAGED` audit event is saved in the same transaction. Other members receive `403`, even when the body is also invalid.

To reassign, an active lead sends `{"assignee_id": 5, "reason": "Bilal is unavailable"}`. Only a `TRIAGED` or `IN_PROGRESS` bug can be reassigned, and only to another active `DEVELOPER` of the same project. The current assignee or another status returns `409`. An `IN_PROGRESS` bug returns to `TRIAGED`, so the new developer starts the work again. `reason` is optional and is saved with the `BUG_REASSIGNED` audit event.

## Developer workflow, QA verification and comments

Each route below takes a Bearer access token and uses the trailing slash. A missing or invalid token returns `401`. A bug outside the URL's project or a caller without an active membership returns `404`.

| Method and path | Who can call it | Success |
|---|---|---|---|
| `POST /api/projects/{id}/bugs/{bug_id}/start/` | Assigned active developer | `200` and `IN_PROGRESS` |
| `POST /api/projects/{id}/bugs/{bug_id}/submit-fix/` | Assigned active developer | `200` and `READY_FOR_QA` |
| `POST /api/projects/{id}/bugs/{bug_id}/verify/` | Active QA member who did not submit the fix | `200` and `CLOSED` for PASS or `IN_PROGRESS` for FAIL |
| `POST /api/projects/{id}/bugs/{bug_id}/reopen/` | Active QA or lead | `200` and `IN_PROGRESS` |
| `GET /api/projects/{id}/bugs/{bug_id}/comments/` | Active project member | `200` with `count` and `comments`, oldest first |
| `POST /api/projects/{id}/bugs/{bug_id}/comments/` | Active project member | `201` with the new comment ID, bug ID, author ID and body |

Start work on a `TRIAGED` bug with an empty request body. `started_at` records when work first started. To submit a fix while `IN_PROGRESS`, send `fix_summary` and `verification_instructions`. Each submission increases `fix_attempt` by one. `GET /api/projects/{id}/bugs/?status=READY_FOR_QA` shows the QA queue. Use the bug detail to read the fix instructions and identify the attempt to test.

To verify a fix, send `result` (`PASS` or `FAIL`), the `fix_attempt` you tested and `notes`. A `PASS` records who verified the fix, when, the attempt number and the notes. A `FAIL` keeps the assignee and records the feedback in the audit history. Testing attempt 1 and sending that decision after attempt 2 is submitted returns `409`. If the submitter later becomes QA, verifying their own fix still returns `403`.

Reopen a `CLOSED` bug with `{"reason": "The issue still occurs with multiple products"}`. This clears the current successful verification. If the assignee is no longer an active developer, a lead must provide `assignee_id` for an active developer in the same project. A QA member who includes `assignee_id` receives `403`. An invalid replacement returns `400`, and a missing required replacement returns `409`. Reopening keeps the same fix attempt until the developer submits another fix.

To add a comment, send `{"body": "Issue reproduced on Chrome and Firefox."}`. The server sets the author from the access token. The list includes `created_at` and orders comments by creation time and ID. A bug with no comments returns `{"count": 0, "comments": []}`.

Required text fields are trimmed, must contain text and accept up to 10,000 characters. Unknown fields and invalid values return `400`. Role or assignment restrictions return `403`. Actions from an incompatible state return `409`. Workflow changes and audit events commit together. The project lock serializes competing writes, and the attempt check catches requests made using older data.

### Verify the workflow in Swagger

1. Create or use a test project with a lead, a developer and a QA member. Report a bug and have the lead triage it and assign it to the developer. Save the project ID and bug ID from the responses.
2. Log in as the assigned developer and replace the token in **Authorize**. Execute **Start work**. Expect `200` and `IN_PROGRESS`. Execute it again to see `409`.
3. Execute **Submit a fix** with a summary and test instructions. Expect `200`, `READY_FOR_QA` and `fix_attempt: 1` for a fresh bug. Try **Verify** with the developer token and expect `403`.
4. Authorize as QA. List bugs with `status=READY_FOR_QA`, then open the bug detail and read the instructions. Verify attempt 1 with `FAIL` and notes. Expect `200` and `IN_PROGRESS`.
5. Authorize as the developer and submit a second fix. Switch back to QA and send a `PASS` for attempt 1. Expect `409`. Send a `PASS` for attempt 2 and expect `200`, `CLOSED` and `verified_attempt: 2`.
6. As QA or lead, reopen the bug with a reason. Expect `200` and `IN_PROGRESS`. Retrieve the bug detail and confirm `fix_attempt` is still 2, `verified_by`, `verified_at` and `verified_attempt` are `null`, and `verification_notes` is empty.
7. Add and list comments as a member. Expect `201` and `200`. Switch to an authenticated user without membership and call the comments URL again. Expect `404`.

### Try the same requests in PowerShell

Use your test project and bug IDs and the access tokens obtained from local login. Replace the sample attempt with the one the detail endpoint returns.

```powershell
$bugUrl = "http://127.0.0.1:8000/api/projects/1/bugs/101"
curl.exe -i -X POST "$bugUrl/start/" -H "Authorization: Bearer $developerToken"

$body = @{ fix_summary = "Fixed cart persistence"; verification_instructions = "Add a product and refresh the page" } | ConvertTo-Json -Compress
$body | curl.exe -i -X POST "$bugUrl/submit-fix/" -H "Authorization: Bearer $developerToken" -H "Content-Type: application/json" --data-binary '@-'

$body = @{ result = "PASS"; fix_attempt = 1; notes = "The product remains after refresh" } | ConvertTo-Json -Compress
$body | curl.exe -i -X POST "$bugUrl/verify/" -H "Authorization: Bearer $qaToken" -H "Content-Type: application/json" --data-binary '@-'
```

### Inspect the database in pgAdmin

Run these read-only queries in the Query Tool after trying the workflow. Use your test project's ID.

```sql
SELECT id, title, status, fix_attempt
FROM tracking_bug
WHERE project_id = 1 AND status = 'READY_FOR_QA';

SELECT status, COUNT(*) AS total
FROM tracking_bug
WHERE project_id = 1
GROUP BY status;

SELECT action, actor_id, previous_values, new_values, reason, created_at
FROM tracking_auditevent
WHERE project_id = 1 AND action IN ('FIX_SUBMITTED', 'QA_PASSED', 'QA_FAILED', 'BUG_REOPENED')
ORDER BY created_at DESC, id DESC;
```

The bug row holds the latest submission. Each `FIX_SUBMITTED` audit event keeps its own summary, instructions, attempt number and submitter. `QA_PASSED` and `QA_FAILED` record the decision and feedback for that attempt.

## Create a release

`POST /api/projects/{id}/releases/` creates a `PLANNED` release. An active project lead sends an access token and an `application/json` body.

```json
{
  "version": "1.1.0",
  "description": "Shopping cart and login fixes"
}
```

`version` uses three numbers in `major.minor.patch` format. Each part uses ASCII digits with no leading zeros unless the part is `0`. The trimmed version can be up to 50 characters. `description` is optional, defaults to an empty string and accepts up to 10,000 characters after trimming. The API accepts these two request fields. It determines the project from the URL, the creator from the access token and the initial status from the release workflow.

| Status | Meaning |
|---|---|
| `201` | Release created. The JSON response contains `id`, `project_id`, `version`, `status`, `created_by_id` and `released_at`. |
| `400` | Malformed JSON, unknown field or invalid value. |
| `401` | A valid Bearer access token is required. |
| `403` | The caller is an active project member and this action requires the lead role. |
| `404` | The project is unavailable to the caller. |
| `409` | The requested version already exists in this project. A different project can use the same version. |
| `415` | The request must use `application/json`. |

The database enforces one release per project and version. The `released_by` and `released_at` fields are empty for a `PLANNED` release and required for a `RELEASED` release. A bug's optional `target_release_id` records the selected release. An empty target means the bug is in the backlog. The release and its linked `RELEASE_CREATED` audit event commit together.

### Verify release creation in Swagger

1. Open [Swagger UI](http://127.0.0.1:8000/api/docs/). Log in with the account that leads your test project and paste its access token into **Authorize**.
2. Expand **Releases**, then open **POST /api/projects/{id}/releases/**. Select **Try it out**, enter your project ID and send the example JSON with a version you have yet to use in that project.
3. Check the response for `201`, `status: PLANNED`, the expected `created_by_id` and `released_at: null`. Repeat the request for the same project and version and expect `409`.
4. Authorize as an active developer or QA member of the same project. Send a different valid version and expect `403`.

To verify the records in pgAdmin, use the release ID from the `201` response in these read-only queries.

```sql
SELECT id, project_id, version, status, created_by_id, released_by_id, released_at
FROM tracking_release
WHERE id = 1;

SELECT release_id, actor_id, action, new_values
FROM tracking_auditevent
WHERE release_id = 1 AND action = 'RELEASE_CREATED';
```

The first query shows the planned release and empty approval fields. The second shows the creation event for the same release and lead.
