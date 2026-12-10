# BugNova

BugNova tracks software bugs from reporting through QA verification and release approval. The React dashboard uses Django's JSON API and reads historical analytics from PostgreSQL.

## Live deployment

[Open BugNova](https://zarish-nasir12.alwaysdata.net/bugnova/) or try its [Swagger API documentation](https://zarish-nasir12.alwaysdata.net/bugnova/api/docs/).

## Demo screenshots

Both views show Harbor Commerce with synthetic data from local development. The hosted app shows activity from each user's projects.

![Harbor Commerce project overview with issue totals, an open-issues trend, and daily QA activity](docs/screenshots/project-overview.png)

![Harbor Commerce analytics with the 90-day range selected and charts for open issues, reports, and QA passes](docs/screenshots/analytics-90-days.png)

## What you can do

- Create projects and assign project-specific Lead, Developer, and QA roles.
- Report, triage, assign, and track bugs through five workflow statuses. Record fix attempts, QA decisions, reopened issues, and comments in the audit history.
- Plan releases, track verification progress, and see which issues block approval.
- Review 7-, 30-, or 90-day activity, open issues, and release readiness.
- Try the API interactively in Swagger UI or use the React issue list, Kanban board, and QA queue.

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

## Architecture

~~~mermaid
flowchart LR
    React["React and TypeScript"] -->|"JSON over HTTP"| API["Django API"]
    API -->|"Django ORM"| DB[("PostgreSQL")]
    Schema["OpenAPI schema"] -->|"Generates TypeScript types"| React
    Schema -->|"Describes endpoints"| API
~~~

| Path | Responsibility |
| --- | --- |
| `backend/accounts/` | Registration, JWT authentication, refresh rotation, and server-side session revocation |
| `backend/projects/` | Project membership, roles, and authorization |
| `backend/tracking/` | Issue workflow, audit events, release approval, and historical analytics |
| `backend/config/` and `backend/ratelimits/` | Environment settings, API middleware, and PostgreSQL-backed request limits |
| `frontend/src/` | React pages, typed API client, and charts |

Tokens stay in browser memory. Reloading the page clears those credentials and requires sign-in again. Django checks the current project membership on protected requests. [Authentication and deployment configuration](backend/docs/hardening.md)

## More documentation

- [Contributing and running tests](CONTRIBUTING.md)
- [API reference](backend/docs/API.md) and [OpenAPI source](backend/docs/openapi.yaml)
- [Deploy on alwaysdata Free](docs/DEPLOYMENT.md)
- [Frontend setup, browser tests, and API limits](frontend/README.md)
- [Analytics query design and benchmarks](backend/docs/analytics-performance.md)
- [Security reporting](SECURITY.md)
- [Changelog](CHANGELOG.md)
