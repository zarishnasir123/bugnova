# Contributing to BugNova

Use the [repository setup guide](README.md) to configure PostgreSQL and start Django and Vite. The [frontend guide](frontend/README.md) covers browser test setup and frontend configuration.

## Run the checks

From `backend/` with the Python virtual environment active, run these against a development PostgreSQL instance configured for Django tests. Django creates a separate test database, so the database role needs permission to create it.

```powershell
python manage.py check --database default
python manage.py makemigrations --check --dry-run
python manage.py test --noinput
```

Commit model changes with their migrations. For workflow changes involving permissions, transactions or concurrent requests, cover the expected response and resulting database state.

From `frontend/`, install the locked dependencies and verify the build. `build` runs TypeScript checks before building the Vite bundle.

```powershell
npm.cmd ci
npm.cmd run lint
npm.cmd run build
```

For browser behavior changes, use the [Playwright setup](frontend/README.md#playwright-verification) and run `npm.cmd test`. Playwright starts Vite and sends requests to a separately running Django server backed by a disposable PostgreSQL database. The tests create accounts and projects.

## Update the API contract

If a route, input, response or error changes, update the [OpenAPI schema](backend/docs/openapi.yaml) and [API guide](backend/docs/API.md). Test the changed endpoint from [local Swagger UI](http://127.0.0.1:8000/api/docs/), then run `npm.cmd run api:types` from `frontend/` to regenerate the typed client contract.

Include the checks you ran and any manual verification steps in the pull request. Use synthetic data in examples and screenshots. Keep local environment files, credentials and generated build output out of Git.
