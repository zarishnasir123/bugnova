<div align="center">

# BugNova

**Software bug triage and release readiness system**

A Django and PostgreSQL backend that moves every bug through triage, development and independent QA verification, and blocks release approval until every selected bug has a successfully verified fix. A React and TypeScript dashboard consumes the JSON API.

[Live app](https://zarish-nasir12.alwaysdata.net/bugnova/) · [Swagger API docs](https://zarish-nasir12.alwaysdata.net/bugnova/api/docs/) · [API guide](backend/docs/API.md) · [OpenAPI schema](backend/docs/openapi.yaml)

![Python](https://img.shields.io/badge/Python-1e293b?style=flat-square&logo=python&logoColor=FFD43B)
![Django](https://img.shields.io/badge/Django_6.1-1e293b?style=flat-square&logo=django&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-1e293b?style=flat-square&logo=postgresql&logoColor=6DA6E8)
![JWT](https://img.shields.io/badge/JWT-1e293b?style=flat-square&logo=jsonwebtokens&logoColor=white)
![OpenAPI](https://img.shields.io/badge/OpenAPI-1e293b?style=flat-square&logo=openapiinitiative&logoColor=86E35B)
![React](https://img.shields.io/badge/React-1e293b?style=flat-square&logo=react&logoColor=61DAFB)
![TypeScript](https://img.shields.io/badge/TypeScript-1e293b?style=flat-square&logo=typescript&logoColor=6FA8DC)

</div>

---

## Overview

Small teams often track bugs in chat threads or spreadsheets. The developer who wrote a fix ends up marking it as done, QA checks a version that has already changed, and nobody can say with confidence whether a release is safe to ship.

BugNova encodes that process in the backend:

- **Project-level roles.** Each project has its own Lead, Developer and QA members, and every request checks the caller's current membership in the database.
- **A controlled workflow.** A bug can only move `NEW → TRIAGED → IN_PROGRESS → READY_FOR_QA → CLOSED`, and only the right role can make each move.
- **Independent QA.** The person who submitted a fix cannot verify it, and a QA decision about an older fix attempt is rejected.
- **A release approval gate.** Approval is blocked until every bug in the release has a successfully verified fix for its latest attempt.
- **Audit history and analytics.** Every change writes an audit event, and the dashboard reads 7, 30 and 90-day trends aggregated in PostgreSQL.

## Screenshots

Both views show a demo project with synthetic data from local development.

![Project overview with issue totals, an open-issues trend and daily QA activity](docs/screenshots/project-overview.png)

![Analytics with the 90-day range selected and charts for open issues, reports and QA passes](docs/screenshots/analytics-90-days.png)

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python, Django 6.1, plain Django JSON views (no DRF), PyJWT |
| Database | PostgreSQL via psycopg 3, Django ORM, database constraints and indexes |
| API docs | OpenAPI 3 schema served through Swagger UI |
| Frontend | React, TypeScript, Vite, TanStack Query, TanStack Table, React Hook Form, Zod, Recharts |
| Testing | Django test runner against PostgreSQL, Playwright browser tests |
| Deployment | alwaysdata, WhiteNoise for static files |

## Architecture

The backend follows a thin-views, service-layer design. Views parse and validate requests, `services.py` runs every state-changing operation inside a transaction, and `selectors.py` and `analytics.py` hold read-only queries.

```mermaid
flowchart LR
    UI["React + TypeScript<br/>dashboard"] -->|"JSON over HTTPS<br/>Bearer access token"| MW
    subgraph Django
        MW["Middleware<br/>request ID, rate limits,<br/>size limit"] --> V["Views<br/>parse and validate"]
        V --> P["Permissions<br/>membership and role"]
        P --> S["Services<br/>transactions and row locks"]
        V --> Q["Selectors and analytics<br/>read-only aggregation"]
    end
    S --> DB[("PostgreSQL<br/>constraints, indexes,<br/>audit events")]
    Q --> DB
```

| Path | Responsibility |
|---|---|
| `backend/accounts/` | Registration, JWT access tokens, refresh token rotation and session revocation |
| `backend/projects/` | Projects, memberships, project roles and permission checks |
| `backend/tracking/` | Bug workflow, releases, readiness evaluation, audit events and analytics |
| `backend/config/` | Settings, API error format, middleware, CORS and deployment checks |
| `backend/ratelimits/` | PostgreSQL-backed fixed-window rate limit counters |
| `frontend/src/` | React pages, typed API client and charts |

## Data model

```mermaid
erDiagram
    USER ||--o{ PROJECT_MEMBERSHIP : "has"
    PROJECT ||--o{ PROJECT_MEMBERSHIP : "has"
    USER ||--o{ REFRESH_SESSION : "signs in with"
    REFRESH_SESSION ||--o{ REFRESH_TOKEN : "rotates through"
    PROJECT ||--o{ BUG : "contains"
    PROJECT ||--o{ RELEASE : "plans"
    RELEASE |o--o{ BUG : "targets"
    BUG |o--o{ BUG : "regression of"
    BUG ||--o{ COMMENT : "has"
    PROJECT ||--o{ AUDIT_EVENT : "records"
    BUG |o--o{ AUDIT_EVENT : "about"
    RELEASE |o--o{ AUDIT_EVENT : "about"

    PROJECT_MEMBERSHIP {
        string role "LEAD, DEVELOPER or QA"
        bool is_active
    }
    BUG {
        string status "NEW to CLOSED"
        string severity
        string priority
        int fix_attempt
        int verified_attempt
    }
    RELEASE {
        string version "unique per project"
        string status "PLANNED or RELEASED"
    }
    REFRESH_TOKEN {
        string digest "hash only, never the raw token"
        datetime consumed_at
    }
```

The database enforces the rules as well as the code. Examples from the models:

- One membership per user per project, and only valid role values (`UniqueConstraint`, `CheckConstraint`).
- Case-insensitive unique usernames, enforced by PostgreSQL.
- A triaged bug must have severity, priority and an assignee. A closed bug must carry a verification that matches its latest fix attempt.
- A release version is unique within its project, and a released release must record who approved it and when.

## Authentication and authorization

```mermaid
sequenceDiagram
    participant C as Client
    participant A as Django API
    participant D as PostgreSQL
    C->>A: POST /api/auth/login/
    A->>D: create refresh session, store token digest
    A-->>C: access token (15 min) + opaque refresh token
    C->>A: request with Bearer access token
    A->>D: session active? membership and role for this project?
    A-->>C: 200, or 401 / 403
    C->>A: POST /api/auth/refresh/
    A->>D: mark old refresh token consumed, issue new pair
    A-->>C: new access + refresh token
    Note over A,D: Reusing a consumed refresh token revokes the whole session
    C->>A: POST /api/auth/logout/
    A->>D: revoke this session only
```

- Access tokens last 15 minutes and are tied to a server-side session that lasts up to seven days.
- Refresh tokens are opaque, stored only as digests, and rotate on every use. Replaying an old one is treated as theft and revokes the session.
- Logout revokes one session without signing the user out elsewhere. A management command removes expired tokens.
- Roles are read from the database on each request, never from the token, so removing a member takes effect immediately.

## Bug workflow

```mermaid
stateDiagram-v2
    [*] --> NEW: any member reports
    NEW --> TRIAGED: Lead sets severity, priority, assignee
    TRIAGED --> TRIAGED: Lead reassigns
    TRIAGED --> IN_PROGRESS: assigned Developer starts
    IN_PROGRESS --> TRIAGED: Lead reassigns
    IN_PROGRESS --> READY_FOR_QA: Developer submits fix (attempt + 1)
    READY_FOR_QA --> IN_PROGRESS: QA fails the fix
    READY_FOR_QA --> CLOSED: independent QA passes the fix
    CLOSED --> IN_PROGRESS: QA or Lead reopens
```

Every transition is a service function that checks the caller's role and the bug's current status, then writes an audit event in the same transaction. An invalid move returns `409 Conflict` with a clear error code.

## Consistency and concurrency

Two people acting on the same record at the same moment is normal in a team tool, so the services are written for it:

- **Row-level locks.** Each workflow operation locks the project, membership or bug row with `select_for_update()` inside `transaction.atomic()`, then re-checks permissions and status under the lock.
- **Stale QA decisions.** QA sends the `fix_attempt` it reviewed. If the developer has submitted a newer fix since, the verification is rejected with `409` and QA must review the latest attempt.
- **Tested race conditions.** Tests cover two leads triaging the same bug at once, simultaneous lead self-deactivation that must leave one active lead, and a fail, resubmit and stale-request sequence that keeps both fix attempts in the history.
- **Consistent snapshots.** Readiness and trend queries compute their totals in a single statement, so a concurrent update can't produce a half-old, half-new answer.

## Release readiness engine

`GET /api/projects/{id}/releases/{release_id}/readiness/` evaluates a release in one aggregate query and returns whether it can be approved, how many bugs are still pending, and a list of blockers:

| Bug state | Blocker code |
|---|---|
| No bugs in scope | `EMPTY_RELEASE` |
| `NEW` | `BUG_NOT_TRIAGED` |
| `TRIAGED` | `WORK_NOT_STARTED` |
| `IN_PROGRESS` | `BUG_IN_PROGRESS` |
| `READY_FOR_QA` | `AWAITING_QA` |
| `CLOSED` without a valid verification of its latest fix | `INVALID_VERIFICATION` |

Approving a release re-runs the same check under a lock. If anything still blocks it, the API returns `409 RELEASE_NOT_READY` together with the blockers. Reopening a bug after a readiness check blocks approval again until its newest fix passes QA.

## Analytics

The summary, trends and release analytics endpoints aggregate in PostgreSQL with conditional `Count`, `TruncDate` and grouped queries, and the dashboard refreshes them on an interval. A local benchmark on synthetic projects of up to 10,000 bugs ([report](backend/docs/analytics-performance.md)) recorded:

- Release analytics went from 53 SQL statements to 3, and the median request time at 10,000 bugs went from about 294 ms to 42 ms.
- A composite index on `(project_id, created_at DESC, id DESC)` serves the audit feed.

These are local, in-process measurements, not production load tests.

## API overview

All endpoints are under `/api/`. The full contract is in the [API guide](backend/docs/API.md) and the [OpenAPI schema](backend/docs/openapi.yaml).

| Area | Endpoints |
|---|---|
| Health | `GET health/` |
| Auth | `POST auth/register/`, `auth/login/`, `auth/refresh/`, `auth/logout/` · `GET auth/me/` |
| Projects and members | `projects/`, `projects/{id}/`, `projects/{id}/members/`, `projects/{id}/members/{member_id}/` |
| Bugs | `projects/{id}/bugs/`, `bugs/{bug_id}/`, and the actions `triage/`, `assignment/`, `start/`, `submit-fix/`, `verify/`, `reopen/`, `comments/` |
| Releases | `projects/{id}/releases/`, `releases/{release_id}/`, `readiness/`, `release/`, `bugs/{bug_id}/target-release/` |
| Analytics and history | `analytics/summary/`, `analytics/trends/`, `analytics/releases/`, `events/` |

Errors share one shape (`error.code`, `error.message`, `error.details`, `request_id`). Every response carries an `X-Request-ID` that matches a structured log line.

## Security hardening

- Per-IP rate limits with a stricter budget for login, registration and refresh, stored atomically in PostgreSQL. Limited requests get `429` with `Retry-After`.
- A request body size limit for JSON parsing.
- Production refuses to start without distinct, strong `DJANGO_SECRET_KEY` and `JWT_SIGNING_KEY`, and turns on HTTPS redirects, secure cookies and HSTS.
- Logs omit URLs, query strings, bodies, cookies and authorization headers.

Details are in [backend hardening](backend/docs/hardening.md).

## Project structure

```text
bugnova/
├── backend/
│   ├── accounts/      # users, JWT, refresh sessions
│   ├── projects/      # projects, memberships, permissions
│   ├── tracking/      # bugs, releases, audit, analytics
│   ├── ratelimits/    # PostgreSQL rate limit counters
│   ├── config/        # settings, middleware, API errors
│   └── docs/          # API guide, OpenAPI, hardening, benchmarks
├── frontend/          # React + TypeScript (Vite)
├── deploy/            # alwaysdata packaging script
└── docs/              # deployment guide, screenshots
```

## Run locally

Install Python 3.12+, Node.js 22.12+ with npm, and PostgreSQL. Create an empty development database and a PostgreSQL login role that owns it. For example, create `bugnova_app` as a login role in pgAdmin and select it as the owner of a database named `bugnova`.

The commands below use Windows PowerShell. On macOS or Linux, use `python3 -m venv .venv`, `../.venv/bin/python` from `backend/`, and `npm` in place of `npm.cmd`.

### 1. Configure Django

From the repository root, create the virtual environment and copy the sample settings.

~~~powershell
py -3 -m venv .venv
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
~~~

Edit the root `.env`. Set `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, and `DB_PORT` for your PostgreSQL database. Set `DJANGO_SECRET_KEY` and `JWT_SIGNING_KEY` to two different values. Run this command once for each value.

~~~powershell
& .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
~~~

Install the backend dependencies, apply migrations, and start Django.

~~~powershell
Set-Location backend
& ..\.venv\Scripts\python.exe -m pip install -r requirements.txt
& ..\.venv\Scripts\python.exe manage.py migrate
& ..\.venv\Scripts\python.exe manage.py runserver
~~~

### 2. Start React

In another terminal at the repository root, install the locked dependencies and start Vite.

~~~powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
~~~

Open the URL Vite prints, usually `http://127.0.0.1:5173`, and create a local account. Vite proxies `/api/` to Django at `http://127.0.0.1:8000` by default. [Frontend configuration](frontend/README.md#run-locally)

### 3. Add optional demo data

From `backend/`, seed five marked `[DEMO]` projects with 1,000 synthetic bug histories over 90 days.

~~~powershell
& ..\.venv\Scripts\python.exe manage.py seed_demo_data --days 90 --projects 5 --bugs 1000 --seed 42
& ..\.venv\Scripts\python.exe manage.py changepassword demo_01
~~~

Sign in as `demo_01` with the password you just set. Open a demo project, then go to **Analytics** to change the date range or **Releases** to compare readiness states. [Demo data guide](backend/docs/demo-data.md)

## Verify a local run

1. Open [the API health endpoint](http://127.0.0.1:8000/api/health/). Expect `200 OK` and `{"status": "ok"}`.
2. In the React workspace, create a project and confirm that it appears with the Lead role. Report a bug and confirm that it appears in **All issues** with status **New**.
3. To inspect the same HTTP API directly, open Swagger UI and follow the login instructions in the API guide. [Swagger UI](http://127.0.0.1:8000/api/docs/) ? [API guide](backend/docs/API.md#try-login-and-the-protected-profile-in-swagger)


## Configuration

Copy `.env.example` to `.env` and fill in placeholder values. Never commit `.env`.

```dotenv
BUGNOVA_ENV=development
DJANGO_SECRET_KEY=<generate-a-long-random-value>
JWT_SIGNING_KEY=<generate-a-different-long-random-value>
DB_NAME=bugnova
DB_USER=bugnova_app
DB_PASSWORD=<your-local-password>
DB_HOST=127.0.0.1
DB_PORT=5432
```

`.env.example` also lists optional settings for allowed hosts, CORS origins, proxies, HSTS and rate limits.

## Tests

The backend has 185 Django test cases covering the workflow, permissions, concurrency, releases, analytics, rate limits and deployment settings. They need a development PostgreSQL instance.

```bash
cd backend
python manage.py test --noinput
```

Frontend checks and Playwright browser tests:

```bash
cd frontend
npm ci
npm run lint
npm run build
npm test
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for details.

## Deployment

The live app runs on alwaysdata with Django serving the built React app and the API under `/bugnova/`. The [deployment guide](docs/DEPLOYMENT.md) walks through packaging, environment variables, `check --deploy`, migrations and static files.

## Design decisions

- **Plain Django instead of Django REST Framework.** Writing the JSON views, validation and error format by hand made every part of the request lifecycle explicit.
- **Business rules in services, not views.** Every write goes through one function that locks, checks and audits, so the API and the demo seeder can't bypass the rules.
- **Constraints in the database too.** Invalid states are rejected by PostgreSQL even if application code has a bug.
- **Opaque, rotating refresh tokens.** Storing digests and revoking on replay limits the damage from a stolen refresh token.
- **PostgreSQL for rate limits.** It avoids adding Redis for a single-server deployment while still being safe across workers.

## Known limitations and next steps

- The React app keeps tokens in memory, so reloading the page requires signing in again. A same-origin backend-for-frontend with an HttpOnly session cookie is planned.
- The tests are not yet run by CI on every push.
- Notifications (email or in-app) for assignments and QA results are not implemented.
- The performance figures come from a local benchmark, not from production traffic.

## More documentation

- [API guide](backend/docs/API.md) and [OpenAPI schema](backend/docs/openapi.yaml)
- [Backend hardening](backend/docs/hardening.md)
- [Analytics performance report](backend/docs/analytics-performance.md)
- [Demo data guide](backend/docs/demo-data.md)
- [Deployment guide](docs/DEPLOYMENT.md)
- [Frontend guide](frontend/README.md)
- [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md)

---

Built by [Zarish Nasir](https://github.com/zarishnasir123).
