# BugNova web workspace

BugNova connects to the existing Django JSON API. It includes sign-in and registration, projects, an overview, issue tables and board, assignments, a QA queue, bug reports and details, releases and readiness, analytics, team membership, project activity and account information.

## Run locally

Use the repository's Python virtual environment and a configured PostgreSQL development database. Install the backend requirements, apply migrations and start Django from the repository root.

```powershell
Set-Location backend
& ..\.venv\Scripts\python.exe -m pip install -r requirements.txt
& ..\.venv\Scripts\python.exe manage.py migrate
& ..\.venv\Scripts\python.exe manage.py runserver
```

In another terminal, use Node 22.12 or later and run the frontend.

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

Open the Vite address shown in the terminal. Vite proxies `/api` to `http://127.0.0.1:8000` by default. To point to a different development server, set `BUGNOVA_API_TARGET` in the frontend process or `frontend/.env.local`. For a separate deployment origin, `VITE_API_BASE_URL` is a public URL ending in `/api` and Django must allow the exact frontend origin. For same-origin production serving, route `/api/` to Django and configure the frontend host to serve `index.html` for client-side routes. Frontend variables must never contain signing keys, database credentials or demo passwords. [Vite reference](https://vite.dev/guide/)

## Historical demo

The backend command adds marked demo projects and synthetic histories to a PostgreSQL development database.

```powershell
& ..\.venv\Scripts\python.exe manage.py seed_demo_data --days 90 --projects 5 --bugs 1000 --seed 42
```

Run it from `backend/` with a private `BUGNOVA_DEMO_PASSWORD` process value if the new demo accounts need browser login. The safe default creates unusable passwords. In the seeded workspace, `demo_01` is a Lead, `demo_02` is a Developer and `demo_03` is QA for `DEMO1`. If a local `.env.demo` was generated during setup, it is Git-ignored and contains the demo-only login. Keep it local. [Seed command guide](../backend/docs/demo-data.md)

## Architecture and sessions

React routes are protected by the auth provider. Axios sends the current in-memory access token and coordinates refresh across simultaneous eligible requests. Each request is replayed at most once after a successful refresh. Sign-out clears browser memory and the TanStack Query cache and asks Django to revoke the refresh session. A full page reload ends the browser session because the current API returns refresh credentials in JSON. The planned same-origin backend-for-frontend design can add safe persistence when needed. [Backend hardening](../backend/docs/hardening.md)

The UI uses Tailwind CSS and local shadcn-style Button and Dialog primitives. TanStack Table controls issue columns and uses server-side search, filters and pagination. The Kanban board calls the same role-specific workflow endpoints as the issue actions. Recharts consumes API reporting data. Active analytics refresh on a 10-second interval, pause in a hidden tab and retain successful data if a refresh fails. API types are generated from Django's OpenAPI document.

```powershell
npm.cmd run api:types
npm.cmd run typecheck
npm.cmd run lint
npm.cmd run build
```

## Playwright verification

Use a disposable PostgreSQL database with Django migrations applied. Start Django pointing to that database. Allow enough test traffic for the isolated test run through `BUGNOVA_AUTH_RATE_LIMIT` and `BUGNOVA_API_RATE_LIMIT`. The browser tests create independent accounts and projects.

```powershell
$env:BUGNOVA_E2E = '1'
$env:BUGNOVA_API_TARGET = 'http://127.0.0.1:8000'
npm.cmd test
```

Playwright starts its own Vite server. It uses installed Chrome by default and accepts `BUGNOVA_BROWSER_CHANNEL` for another supported browser channel.

## Backend limitations shown in the interface

- The project list has names, keys and membership roles. It does not include team size or project creation dates.
- The issue list uses the server's fixed ordering. Reporter, target release and update time are available in issue details rather than the list response.
- QA notes and fix instructions are loaded when opening a review, without fetching every issue's details for the queue.
- Release details expose descriptions and timestamps. The release collection supplies a smaller record shape, with progress coming from release analytics.
- Activity is a paginated project feed with actor, action, time and related identifiers. Full before-and-after values, reasons, and server filters for a single bug or release are unavailable. Detail pages use only related records in the activity pages they explicitly load.
- Account settings reflect the profile and operations offered by the backend. Appearance is saved locally. The API exposes no profile editing or multi-session management operations.
