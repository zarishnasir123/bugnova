# Historical demo data

Run this from `backend/` with the development environment configured.

```powershell
python manage.py seed_demo_data --days 90 --projects 5 --bugs 1000 --seed 42
```

The default is 750 bugs in five projects across 90 days. The command accepts 7–365 days, 1–20 projects, at least ten bugs per project and at most 3,000 bugs. The seed makes profiles, issues and relative historical schedules repeatable. Dates are positioned relative to the day of the first run.

Projects are marked `[DEMO]` with keys `DEMO1`, `DEMO2` and so on. The twenty fictional accounts use usernames `demo_01` through `demo_20` and reserved `bugnova-demo.example` addresses. On `DEMO1`, `demo_01` is Lead, `demo_02` is Developer and `demo_03` is QA. Set a private `BUGNOVA_DEMO_PASSWORD` value in the shell environment before the first run if you want the accounts to be able to log in. Unconfigured demo passwords are unusable and can be set individually with Django's `changepassword` command.

The command builds synthetic workflow histories in batches. It records assignment, fixes and verification with the same fields as runtime audit events, and the standard approval service checks every completed release. Released versions are approved only after all scoped bugs have passed QA. Planned versions cover ready, partially verified and empty scopes.

The batch is transactional and protected by a PostgreSQL advisory lock. Repeating the same options leaves the existing demo batch intact. A different batch or a collision with a live project's key or username stops the command without changing existing data.

The command normally runs only with development settings and a loopback PostgreSQL host. For an isolated remote demo database, explicitly set `BUGNOVA_AUTHORIZED_DEMO_DB` to its exact `host:port/database` value. Keep requests and demo access scoped to that intended environment.
