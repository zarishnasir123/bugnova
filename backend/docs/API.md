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

Send an `application/json` body with `username`, `password1`, and `password2`. The two passwords must match. The `email` field is optional. Invalid input or a duplicate username returns `400`. Registration validation errors are grouped by field under `error.details.fields`.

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

Logout uses the refresh token to identify the session, so it can succeed after the access token expires. Every access token now requires an active, unexpired login session. Sign in again if you were using an older token issued without a session.

The JSON endpoints return `415` for an unsupported media type, `413` for an oversized body, and `400` for malformed JSON or invalid fields.

## API errors and request IDs

Read `error.code` for program behavior and `error.message` for display. Field errors use
`error.details.fields`, a mapping from field names to arrays of messages. Blocked release
approval uses `error.details.blockers`. Every API error includes a `request_id` that matches the
server's `X-Request-ID` header and the structured request log.

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "One or more fields are invalid.",
    "details": {"fields": {"version": ["Enter a version in major.minor.patch format."]}}
  },
  "request_id": "32f21dc317e64f2f912d3eb76dd3d5b8"
}
```

| Situation | HTTP status | Client handling |
|---|---:|---|
| Missing, invalid or expired Bearer session | 401 | Refresh an eligible session or sign in again |
| Authenticated member lacks the required role | 403 | Show the permission error |
| Resource is missing or outside the caller's project | 404 | Show the resource as unavailable |
| Current state blocks the operation | 409 | Reload the affected resource and display the conflict |
| Request budget exceeded | 429 | Read `Retry-After` and wait that many seconds |
| Shared rate-limit store unavailable | 503 | Show a temporary service error |

Expected success payloads are unchanged. The security review, environment setup, CORS and browser token
strategy are covered in [backend hardening](hardening.md).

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

To report a bug, send all five text fields: `title`, `description`, `steps_to_reproduce`, `expected_result` and `actual_result`. Missing, empty or whitespace-only text returns `400`, and `title` allows up to 200 characters. The server sets `reporter_id` from the access token, `project_id` from the URL and `status` to `NEW`. `assignee_id`, `severity` and `priority` stay `null` until triage; sending them, or `status`, returns `400`. A caller without an active membership in the project receives `404`, even when the body is invalid. The bug and its `BUG_REPORTED` audit event are saved in the same transaction. Supply an optional `regression_of_id` when the bug repeats an issue in a released version of the same project.

The bug list returns 20 bugs per page, newest first, with the bug ID breaking ties: `{"count": 42, "page": 1, "page_size": 20, "total_pages": 3, "results": [...]}`. Each result has `id`, `title`, `status`, `severity`, `priority`, `assignee_id`, `assignee_username`, `created_at` and `fix_attempt`; triage fields are `null` until triage. Optional query parameters combine with AND: `search` (case-insensitive match in the title or description), `status`, `severity`, `priority`, `assignee_id`, `target_release_id` and `page`, for example `GET /api/projects/1/bugs/?status=TRIAGED&severity=CRITICAL&page=1`. An empty value means no filter. An invalid value, an unknown parameter or a page past the last one returns `400`. Bugs of other projects are never included, and a caller without an active membership receives `404`.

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

Reopen a `CLOSED` bug with `{"reason": "The issue still occurs with multiple products"}`. This clears the current successful verification. If the assignee is no longer an active developer, a lead must provide `assignee_id` for an active developer in the same project. A QA member who includes `assignee_id` receives `403`. An invalid replacement returns `400`, and a missing required replacement returns `409`. Reopening keeps the same fix attempt until the developer submits another fix. If the bug is part of a released version, reopening returns `409`.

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

## Releases and readiness

| Method and path | Required membership | Successful response |
|---|---|---|
| `POST /api/projects/{id}/releases/` | Active lead | `201` with the new `PLANNED` release |
| `GET /api/projects/{id}/releases/` | Active member | `200` with one page of release summaries |
| `GET /api/projects/{id}/releases/{release_id}/` | Active member | `200` with release and approval details |
| `PATCH /api/projects/{id}/bugs/{bug_id}/target-release/` | Active lead | `200` with the bug ID, project ID and current target |
| `GET /api/projects/{id}/releases/{release_id}/readiness/` | Active member | `200` with readiness, counts, progress and blockers |
| `POST /api/projects/{id}/releases/{release_id}/release/` | Active lead | `200` with the approved release |

All six routes use the Bearer access token. Missing or invalid credentials return `401`. Missing membership or a release or bug outside the URL's project returns `404`. An active developer or QA member receives `403` on lead-only operations.

### Create and browse releases

Create a release with an `application/json` body containing a version and an optional description.

```json
{
  "version": "1.1.0",
  "description": "Shopping cart and login fixes"
}
```

Use three ASCII numeric parts in `major.minor.patch` format. A part can be `0` and other parts start with a nonzero digit. The trimmed version can be up to 50 characters. The optional description defaults to an empty string and accepts up to 10,000 characters after trimming. The server sets the project, creator and initial `PLANNED` status. Reusing the version in the same project returns `409`. Different projects can use the same version. The release commits with its `RELEASE_CREATED` audit event.

List requests return `count`, `page`, `page_size`, `total_pages` and `results`. Each result has `id`, `version` and `status`. Pages contain up to 20 results, newest first, with the ID breaking ties. Use `?status=PLANNED&page=1` or `?status=RELEASED` to filter. The detail response includes the description, creator, creation and update times, and the approval actor and time. Approval fields are `null` while planned.

### Manage release scope

A bug has at most one `target_release_id`. Send the ID of a planned release in the project to add or move a bug. Send `null` to return it to the backlog.

```json
{
  "target_release_id": 2,
  "reason": "Required for the upcoming version"
}
```

The trimmed reason must contain text and can be up to 10,000 characters. Sending the current target returns `200` and preserves the existing audit history. An actual change into or out of a released version returns `409`. An unknown or other-project destination returns `404`. Each actual change writes a `RELEASE_SCOPE_CHANGED` event with the old target, new target and reason. The audit event links to the new release for an add or move and to the original release for a removal.

Find bugs selected for a release with `GET /api/projects/{id}/bugs/?target_release_id=2`. This filter combines with the existing status, severity, priority, assignee and search filters. Bugs with no target are in the backlog.

### Readiness and approval

The readiness endpoint computes `total_bugs`, `verified_bugs`, `pending_bugs` and `progress_percentage` from the selected bugs. A bug qualifies when it is `CLOSED`, has valid fix submission and successful verification fields, and its latest `fix_attempt` equals `verified_attempt`. The submitter and verifier must be different people. Progress is `verified_bugs / total_bugs ? 100`, rounded to two decimals, with zero progress for empty scope.

`can_release` is true when a planned release has at least one selected bug and every selected bug qualifies. A released version reports `readiness: RELEASED`, `can_release: false` and an empty blocker list.

| Blocker code | Meaning |
|---|---|
| `EMPTY_RELEASE` | No bugs are selected. The blocker has `bug_id: null`. |
| `BUG_NOT_TRIAGED` | The bug is `NEW`. |
| `WORK_NOT_STARTED` | The bug is `TRIAGED`. |
| `BUG_IN_PROGRESS` | The bug is `IN_PROGRESS`. |
| `AWAITING_QA` | The bug is `READY_FOR_QA`. |
| `INVALID_VERIFICATION` | A closed bug lacks valid independent verification of its latest submitted fix. |

Approval takes no request body. It locks the project, checks the lead's current membership and computes readiness again. A blocked release returns `409` with `error.code: RELEASE_NOT_READY` and the current blockers. A repeat approval also returns `409`. Successful approval sets `RELEASED`, `released_by_id` and `released_at`, and commits the `RELEASE_APPROVED` event with those changes.

When approval and reopening compete, the project lock gives them an order. If reopening commits first, approval sees the unverified bug and returns `409`. If approval commits first, reopening returns `409` and the bug stays closed. Released scope and bug workflow, fix and verification fields are frozen. Released bugs can still receive comments. To track a regression after approval, report a new bug with `regression_of_id` set to the original released bug in the same project. Invalid originals return a field error under `regression_of_id`. The new bug starts as `NEW` in the backlog and the detail response shows both its original bug ID and its current target release.

### Verify the release workflow in Swagger

1. Open [Swagger UI](http://127.0.0.1:8000/api/docs/) and authorize as the test project's lead. Create a new version and save the release ID from the `201` response. List planned releases and open its details. Confirm that both approval fields are null.
2. Check readiness before assigning a bug. Expect `BLOCKED` with `EMPTY_RELEASE`. Assign an unfinished bug using **Change a bug's target release**. Check its blocker and try approval. Expect `409` with `RELEASE_NOT_READY`.
3. Complete the developer and QA workflow and verify the latest fix attempt. Check readiness as a project member. The release should become `READY` when every selected bug is verified. As lead, approve it and confirm `RELEASED`, the actor and the timestamp.
4. Try moving a released bug to the backlog, reopening it and approving the release again. Each returns `409`. Report a regression with `regression_of_id` and verify the new bug details.

### Run the release lifecycle with cURL

Use your test project and bug IDs and an access token obtained from local login. Swap in the release ID returned by the first request.

```powershell
$projectUrl = "http://127.0.0.1:8000/api/projects/1"
$bugId = 101
$headers = "Authorization: Bearer $leadToken"
$body = @{ version = "1.1.0"; description = "Shopping cart fixes" } | ConvertTo-Json -Compress
$body | curl.exe -i -X POST "$projectUrl/releases/" -H $headers -H "Content-Type: application/json" --data-binary '@-'

$releaseId = 1
curl.exe -i "$projectUrl/releases/?status=PLANNED&page=1" -H $headers
curl.exe -i "$projectUrl/releases/$releaseId/" -H $headers
$body = @{ target_release_id = $releaseId; reason = "Required for this version" } | ConvertTo-Json -Compress
$body | curl.exe -i -X PATCH "$projectUrl/bugs/$bugId/target-release/" -H $headers -H "Content-Type: application/json" --data-binary '@-'
curl.exe -i "$projectUrl/bugs/?target_release_id=$releaseId" -H $headers
curl.exe -i "$projectUrl/releases/$releaseId/readiness/" -H $headers
curl.exe -i -X POST "$projectUrl/releases/$releaseId/release/" -H $headers
```

For an unfinished bug, the last request returns `409`. Rerun readiness and approval after QA verifies the latest attempt.

### Inspect releases in pgAdmin

Replace the sample project and release IDs with the IDs from your test. The `FILTER` clause counts verified fixes within the selected rows. The `LEFT JOIN` keeps releases with zero selected bugs in the results.

```sql
SELECT id, version, status, released_by_id, released_at
FROM tracking_release
WHERE project_id = 1
ORDER BY created_at DESC, id DESC;

SELECT id, title, status, fix_attempt, verified_attempt
FROM tracking_bug
WHERE project_id = 1 AND target_release_id = 1
ORDER BY id;

SELECT
    COUNT(*) AS total_bugs,
    COUNT(*) FILTER (
        WHERE status = 'CLOSED'
          AND fix_attempt > 0
          AND fix_submitted_by_id IS NOT NULL
          AND fix_submitted_at IS NOT NULL
          AND fix_summary ~ '\S'
          AND verification_instructions ~ '\S'
          AND verified_attempt = fix_attempt
          AND verified_by_id IS NOT NULL
          AND verified_at IS NOT NULL
          AND verification_notes ~ '\S'
          AND verified_by_id <> fix_submitted_by_id
    ) AS verified_bugs
FROM tracking_bug
WHERE project_id = 1 AND target_release_id = 1;

SELECT r.version, r.status, COUNT(b.id) AS total_bugs
FROM tracking_release AS r
LEFT JOIN tracking_bug AS b
    ON b.target_release_id = r.id AND b.project_id = r.project_id
WHERE r.project_id = 1
GROUP BY r.id, r.version, r.status
ORDER BY r.id;

SELECT release_id, bug_id, actor_id, action, previous_values, new_values, reason
FROM tracking_auditevent
WHERE project_id = 1
  AND action IN ('RELEASE_CREATED', 'RELEASE_SCOPE_CHANGED', 'RELEASE_APPROVED')
ORDER BY created_at, id;
```

## Project analytics summary

`GET /api/projects/{id}/analytics/summary/` gives active project members a read-only snapshot of current counts. Send a Bearer access token. A missing or invalid token returns `401`. A missing project or missing active membership returns `404`.

| Response field | What it counts |
|---|---|
| `summary` | Total bugs, open bugs, closed bugs and bugs awaiting QA |
| `status_counts` | All project bugs grouped into `NEW`, `TRIAGED`, `IN_PROGRESS`, `READY_FOR_QA` and `CLOSED` |
| `open_severity_counts` | Open bugs grouped into `CRITICAL`, `HIGH`, `MEDIUM`, `LOW` and `UNTRIAGED` |

An open bug has any status other than `CLOSED`. Bugs awaiting QA are therefore included in both `open_bugs` and `awaiting_qa`. An open bug with a blank severity goes in `UNTRIAGED`. All status and severity keys appear for an empty project, each with a count of zero. PostgreSQL calculates all counts in one aggregation query. Authentication and membership checks use separate queries.

### Verify the summary in Swagger

1. Open [Swagger UI](http://127.0.0.1:8000/api/docs/) while the local server is running. Log in as an active project member and paste the access token into **Authorize**.
2. Expand **Analytics**, then execute **Get project bug counts and distributions** with your project ID. Expect `200`. Confirm that `open_bugs + closed_bugs = total_bugs`, and that the open severity counts sum to `open_bugs`.
3. For a project where you have an active membership and zero bugs, confirm all counts are zero. Try an account outside the project and expect `404`.

### Compare cURL and pgAdmin

Set `$projectId` to a project you belong to and `$accessToken` to your current access token. The request returns the same counts as Swagger.

```powershell
$projectId = 1
curl.exe -i "http://127.0.0.1:8000/api/projects/$projectId/analytics/summary/" -H "Authorization: Bearer $accessToken"
```

Open the **Query Tool** in pgAdmin on the BugNova database. Set the project ID in the final line to the same value used in the request. All counts come from one SQL statement. Run this while the project data is steady so you can compare it with the API response.

```sql
SELECT
    COUNT(*) AS total_bugs,
    COUNT(*) FILTER (WHERE status <> 'CLOSED') AS open_bugs,
    COUNT(*) FILTER (WHERE status = 'CLOSED') AS closed_bugs,
    COUNT(*) FILTER (WHERE status = 'READY_FOR_QA') AS awaiting_qa,
    COUNT(*) FILTER (WHERE status = 'NEW') AS status_new,
    COUNT(*) FILTER (WHERE status = 'TRIAGED') AS status_triaged,
    COUNT(*) FILTER (WHERE status = 'IN_PROGRESS') AS status_in_progress,
    COUNT(*) FILTER (WHERE status = 'READY_FOR_QA') AS status_ready_for_qa,
    COUNT(*) FILTER (WHERE status = 'CLOSED') AS status_closed,
    COUNT(*) FILTER (WHERE status <> 'CLOSED' AND severity = 'CRITICAL') AS open_critical,
    COUNT(*) FILTER (WHERE status <> 'CLOSED' AND severity = 'HIGH') AS open_high,
    COUNT(*) FILTER (WHERE status <> 'CLOSED' AND severity = 'MEDIUM') AS open_medium,
    COUNT(*) FILTER (WHERE status <> 'CLOSED' AND severity = 'LOW') AS open_low,
    COUNT(*) FILTER (WHERE status <> 'CLOSED' AND severity = '') AS open_untriaged
FROM tracking_bug
WHERE project_id = 1;
```

Compare the first four columns with `summary`, the `status_*` columns with `status_counts`, and the remaining columns with `open_severity_counts`.

## Historical trends, release statistics and recent activity

All three endpoints are read-only and require a Bearer access token and active membership in the requested project. Each request reads current committed data, so a dashboard can request fresh results periodically.

| Method and path | Response |
|---|---|
| `GET /api/projects/{id}/analytics/trends/` | An opening open-bug balance, one point per reporting day, and the `as_of` cutoff |
| `GET /api/projects/{id}/analytics/releases/` | Total, planned, and released release counts plus verification progress for each release, newest first |
| `GET /api/projects/{id}/events/` | Paginated recent audit activity, newest first |

### How historical open bugs are counted

`days` defaults to 30 and accepts whole numbers from 1 through 90. Each day is an **Asia/Karachi calendar day**, and today's figures stop at `as_of`. A timestamp such as `2026-12-08T19:30:00Z` belongs to December 9 in this report.

The opening balance counts reports and reopens before the range and subtracts successful QA passes before the range. Each row starts from the preceding balance, adds that day's `reported` and `reopened` counts, then subtracts `qa_passes`. A day without activity appears with three zero event counts and the previous `open_bugs` balance. A bug can contribute more than one QA pass if it was reopened and passed again.

Historical trends reflect the audit events the project actually has. A direct import or edit with missing audit events can make the historical balance differ from the current summary. The trend preserves the recorded event balance, including a negative balance if history is incomplete. The summary counts current bug rows.

### Release progress and the activity feed

Release statistics reuse the individual release readiness rules. A selected bug contributes to `verified_bugs` only when its current fix has valid independent verification. A planned release with no selected bugs is blocked at zero progress. For the list of blockers, use the individual release's readiness endpoint.

The activity feed returns 20 events per page and accepts `page`, which defaults to 1. Each event includes its action, actor ID and username, the applicable bug or release IDs, and its creation timestamp.

### Check all analytics routes in Swagger or PowerShell

1. Open [Swagger UI](http://127.0.0.1:8000/api/docs/) while the local server runs. Log in as a project member and use **Authorize** with the access token.
2. From **Analytics**, open **Get daily bug activity and open-bug trends** with `days=7`. Expect seven daily rows. Try `days=91` and expect `400`.
3. Get release statistics and compare one release's progress with its individual readiness endpoint. For a planned release, reopen one of its verified bugs and repeat the statistics call. Expect the verified count to decrease.
4. Request recent project activity. After reopening a bug, confirm the latest event and its actor. Try a different project's ID without membership and expect `404`.

Use the same authorized project ID and access token to make these requests from PowerShell.

```powershell
$projectId = 1
$projectUrl = "http://127.0.0.1:8000/api/projects/$projectId"
curl.exe -i "$projectUrl/analytics/trends/?days=7" -H "Authorization: Bearer $accessToken"
curl.exe -i "$projectUrl/analytics/releases/" -H "Authorization: Bearer $accessToken"
curl.exe -i "$projectUrl/events/?page=1" -H "Authorization: Bearer $accessToken"
```

Measured query counts, response times and PostgreSQL execution plans are in the [analytics performance report](analytics-performance.md).
