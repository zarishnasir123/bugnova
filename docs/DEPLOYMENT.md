# Deploy BugNova on alwaysdata Free

Run React, Django, and Swagger under `/bugnova/` on the account's assigned `alwaysdata.net` host. alwaysdata's Python WSGI site runs Django, and WhiteNoise serves the compiled React assets and Django static files. The browser and API share one origin. PostgreSQL stores the application's data. On a hostname shared with another application, the prefix separates routing. BugNova uses distinct admin cookie names scoped to `/bugnova/`.

## Confirm the account and site address

1. Sign in to the alwaysdata panel. Confirm that the account is on **Free**, note its assigned hostname, and check current usage. The provider lists the personal plan at €0/month with 1 GB of shared disk space, 256 MB of RAM, one-quarter CPU, and three rolling days of backups. Files, mail, and databases count toward the disk quota. [Free plan and current limits](https://help.alwaysdata.com/en/docs/admin-billing/billing/public-cloud-prices/)
2. In **Web > Sites > Add a site**, confirm that a separate site can register the assigned address with the `/bugnova` suffix. Use `zarish-nasir12.alwaysdata.net/bugnova` only if the panel confirms that assigned hostname. Save the site in the configuration step below, after installation. [Site configuration](https://help.alwaysdata.com/en/docs/web-hosting/sites/add-a-site/)
3. In **Databases > PostgreSQL**, create a dedicated BugNova database and login. Give the new PostgreSQL login full access only to the new BugNova database so Django can create tables, indexes, and constraints. Record the database major version shown in the panel. Record the exact database name, login, host, and direct port shown in the panel. The direct port is normally `5432`. [PostgreSQL setup](https://help.alwaysdata.com/en/docs/web-hosting/databases/postgresql/)

## Build and package locally

From the repository root in PowerShell, build the frontend for the mounted path. Leave `VITE_API_BASE_URL` unset or blank across both the shell and Vite environment files so the built-in same-origin API URL is used. The 60-second analytics interval reduces traffic on the Free plan.

```powershell
$env:VITE_WEB_BASE_PATH = '/bugnova/'
$env:VITE_ANALYTICS_POLL_SECONDS = '60'
Set-Location frontend
npm.cmd ci
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
npm.cmd run lint
if ($LASTEXITCODE -ne 0) { throw 'Frontend lint failed.' }
npm.cmd run build
if ($LASTEXITCODE -ne 0) { throw 'The frontend build failed.' }
Set-Location ..

$release = Get-Date -Format 'yyyyMMddHHmmss'
$archive = Join-Path $env:TEMP "bugnova-$release.tar.gz"
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\deploy\Package-Alwaysdata.ps1 -BasePath /bugnova/ -OutputPath $archive
if ($LASTEXITCODE -ne 0) { throw 'Packaging failed.' }
Get-FileHash -Algorithm SHA256 -LiteralPath $archive
```

The archive contains the Django application and compiled frontend. Keep the printed SHA-256 value to verify the upload.

## Prepare the server and database

Connect over SSH as the account owner. Verify the server fingerprint against **Remote access > SSH/SFTP** at first connection. Use your confirmed account name in PowerShell, then run the next Bash block in the hosted shell. [SSH setup](https://help.alwaysdata.com/en/docs/web-hosting/remote-access/ssh/)

```powershell
$account = 'ACCOUNT'
ssh "${account}@ssh-${account}.alwaysdata.net"
```

```bash
app_root="$HOME/apps/bugnova"
install -d -m 700 "$app_root" "$app_root/incoming" "$app_root/releases" "$app_root/shared" "$app_root/shared/backups"
PYTHON_VERSION=3.13 python --version
```

Use Python 3.13 for both the virtual environment and site. If that version is unavailable in the account, check the supported list and pick a compatible version before building the virtual environment. [alwaysdata Python configuration](https://help.alwaysdata.com/en/docs/web-hosting/languages/python/configuration/)

On the local machine, upload the archive to the newly created directory. Replace the sample account with the confirmed account name.

```powershell
$account = 'ACCOUNT'
scp $archive "${account}@ssh-${account}.alwaysdata.net:apps/bugnova/incoming/$release.tar.gz"
$release
```

If SCP is unavailable, create a dedicated upload user in **Remote access > WebDAV** with root directory `apps/bugnova/incoming`. Upload over HTTPS using the hostname shown on that screen. curl prompts for the WebDAV password. [WebDAV setup](https://help.alwaysdata.com/en/docs/web-hosting/remote-access/webdav/)

```powershell
$webdavHost = "webdav-${account}.alwaysdata.net"
curl.exe --fail --digest --user "${account}_bugnova_upload" --upload-file $archive "https://$webdavHost/$release.tar.gz"
if ($LASTEXITCODE -ne 0) { throw 'WebDAV upload failed.' }
```

On the host, use the release ID printed above. Compare both hashes before extracting, then verify the listing shows the expected two directories. Create the virtual environment directly inside this release, which keeps its installed scripts pointing to a stable path.

```bash
release=RELEASE_ID
bundle="$app_root/incoming/$release.tar.gz"
candidate="$app_root/releases/$release"
sha256sum "$bundle"
tar -tzf "$bundle"
mkdir -m 700 "$candidate" &&
  tar -xzf "$bundle" -C "$candidate" &&
  PYTHON_VERSION=3.13 python -m venv "$candidate/.venv" &&
  "$candidate/.venv/bin/python" -m pip install --no-cache-dir -r "$candidate/backend/requirements.txt"
```

Test the database connection with a password prompt. Replace these values with the exact panel values. Confirm the query reports the expected database, role, and TLS connection.

```bash
db_host='postgresql-ACCOUNT.alwaysdata.net'
db_port='5432'
db_user='ACCOUNT_bugnova_user'
db_name='ACCOUNT_bugnova'
export PGSSLMODE=require
psql -X -W -h "$db_host" -p "$db_port" -U "$db_user" -d "$db_name" -v ON_ERROR_STOP=1 \
  -c 'SELECT current_database(), current_user, ssl, version FROM pg_stat_ssl WHERE pid = pg_backend_pid();'
```

`require` enables encryption. Use `verify-full` when the hosting stack has a trusted CA for the database hostname. For that setup, also set `PGSSLROOTCERT` for the PostgreSQL client if a custom trusted CA is needed. [PostgreSQL TLS modes](https://www.postgresql.org/docs/current/libpq-ssl.html)

## Create private production settings

On first setup, generate distinct signing keys directly into a private shared file. The command opens the file in exclusive creation mode, so a repeat invocation leaves the existing signing keys in place.

```bash
umask 077
PYTHON_VERSION=3.13 python - "$app_root/shared/production.env" <<'PY'
from pathlib import Path
from secrets import token_urlsafe
from sys import argv

with Path(argv[1]).open('x', encoding='utf-8') as settings:
    settings.write(f'DJANGO_SECRET_KEY={token_urlsafe(64)}\n')
    settings.write(f'JWT_SIGNING_KEY={token_urlsafe(64)}\n')
PY
chmod 600 "$app_root/shared/production.env"
```

Open `~/apps/bugnova/shared/production.env` in a private SSH editor and add the settings below. Fill in the actual database password within the editor and keep this file outside the archive and Git.

```dotenv
BUGNOVA_URL_PREFIX=/bugnova
BUGNOVA_SERVE_FRONTEND=true
BUGNOVA_ALWAYSDATA_PROXY=true
BUGNOVA_TRUST_PROXY_PROTO=false
DJANGO_ALLOWED_HOSTS=ACCOUNT.alwaysdata.net
DB_HOST=postgresql-ACCOUNT.alwaysdata.net
DB_PORT=5432
DB_NAME=ACCOUNT_bugnova
DB_USER=ACCOUNT_bugnova_user
DB_PASSWORD=REPLACE_IN_PRIVATE_EDITOR
DB_SSLMODE=require
DJANGO_HSTS_SECONDS=0
```

Match `DB_SSLMODE` to the tested client setting. For `verify-full` with a custom trusted CA, set `DB_SSLROOTCERT` to that certificate's absolute path. Use `BUGNOVA_ALWAYSDATA_PROXY=true` only with BugNova's dedicated alwaysdata uWSGI entry point and after verifying that the hosting edge provides the HTTPS information and strips incoming forwarding headers. The normal trusted-proxy flag stays `false` for this setup. [alwaysdata HTTP stack](https://help.alwaysdata.com/en/docs/web-hosting/sites/http-stack/)

Export the environment selectors for management commands in the SSH session. Django loads the private file from the explicit path. Quote the database password as a dotenv value when it contains spaces or comment characters.

Set `DJANGO_HSTS_SECONDS=0` for this shared-host recipe once the alwaysdata HTTPS response confirms that the provider already sends HSTS. Django still enforces HTTPS and secure cookies. Expect application-level `security.W004` from `check --deploy` because HSTS is enforced at the edge. Review any other warning before publishing.

```bash
export BUGNOVA_ENV=production
export BUGNOVA_PRODUCTION_ENV_FILE="$app_root/shared/production.env"
cd "$candidate/backend"
"$candidate/.venv/bin/python" manage.py check
"$candidate/.venv/bin/python" manage.py check --deploy
"$candidate/.venv/bin/python" manage.py migrate --plan
```

## Back up, migrate, and activate

Before an update, take a private PostgreSQL dump and copy it to a secure location outside the hosting account. A custom-format dump can be inspected and restored with `pg_restore`.

```bash
umask 077
backup=$(mktemp "$app_root/shared/backups/before-$release.XXXXXX.dump") &&
  pg_dump -W -Fc -h "$db_host" -p "$db_port" -U "$db_user" -d "$db_name" -f "$backup" &&
  pg_restore --list "$backup"
```

Rehearse restoring the dump into an empty, isolated database with its own database name and login. Confirm the target with the `SELECT current_database()` query before the restore. Use the same TLS mode, then verify expected tables, migrations, and key record counts in the rehearsal database.

```bash
pg_restore -W --exit-on-error --no-owner --no-privileges \
  -h "$restore_host" -p "$restore_port" -U "$restore_user" -d "$restore_db" "$backup"
```

Review deployment checks and migration plans before changing data. Schedule downtime for schema changes incompatible with the running release. Apply migrations to the verified BugNova database, then collect static files for the candidate release.

```bash
cd "$candidate/backend"
"$candidate/.venv/bin/python" manage.py migrate --noinput
"$candidate/.venv/bin/python" manage.py collectstatic --noinput
"$candidate/.venv/bin/python" manage.py check --database default
"$candidate/.venv/bin/python" manage.py showmigrations
```

Save the previous `current` target for rollback, if one exists. Once all checks pass, replace the symlink atomically within the application directory.

```bash
if [ -e "$app_root/current" ] && [ ! -L "$app_root/current" ]; then
  printf '%s\n' 'Stop: current exists and is not a symlink.' >&2
else
  if [ -L "$app_root/current" ]; then
    readlink "$app_root/current"
  fi
  next_link="$app_root/.current-$release"
  ln -s "releases/$release" "$next_link" && mv -T -- "$next_link" "$app_root/current"
fi
```

## Configure the BugNova site

In **Web > Sites**, add a **Python WSGI** site with the verified `ACCOUNT.alwaysdata.net/bugnova` address. Enter the paths below relative to the account home where the panel supplies the home prefix.

| Field | Value |
| --- | --- |
| Name or annotation, if offered | `BugNova` |
| Application path | `apps/bugnova/current/backend/config/alwaysdata_wsgi.py` |
| Working directory | `apps/bugnova/current/backend` |
| Virtualenv directory | `apps/bugnova/current/.venv` |
| Python version | `3.13`, matching the release virtual environment |
| Environment variables | `BUGNOVA_ENV=production` and `BUGNOVA_PRODUCTION_ENV_FILE=/home/ACCOUNT/apps/bugnova/shared/production.env` |

When the panel accepts environment variables as space-separated assignments, enter `BUGNOVA_ENV=production BUGNOVA_PRODUCTION_ENV_FILE=/home/ACCOUNT/apps/bugnova/shared/production.env`. Enable **Trim path** if offered for this site. The WSGI entry point handles requests with `/bugnova` present in the incoming path and requests where the provider removes it. Require HTTPS on the BugNova site and leave HTTP caching disabled for dynamic responses. On updates, use the Restart action for this site after switching `current`. [WSGI fields](https://help.alwaysdata.com/en/docs/web-hosting/languages/python/configuration/#wsgi-deployment) · [HTTPS certificates](https://help.alwaysdata.com/en/docs/web-hosting/sites/ssl-tls/lets-encrypt/) · [Site restart](https://help.alwaysdata.com/en/docs/web-hosting/sites/restart-a-site/)

## Verify the hosted site

Use your confirmed HTTPS URL ending in `/bugnova`. Check the deployed app before sharing that link.

1. Open `/bugnova/` and verify that the sign-in screen, styles, and scripts load. Check Network for `200` responses from `/bugnova/static/` and use the browser's Security panel to verify HTTPS. Open or reload a React deep link to verify that Django serves the frontend entry point for it.
2. Open `/bugnova/api/health/` and expect `200` and `{"status":"ok"}`. Open `/bugnova/api/docs/`, confirm it loads `/bugnova/api/openapi.yaml`, and confirm Swagger requests preserve the prefix.
3. Register and sign in with a test account. In Network, confirm API requests use `/bugnova/api/` on the current origin. Create a test project, confirm the Lead role, and report a synthetic issue. Sign out and confirm the UI returns to sign-in and a protected API request without credentials returns `401`.
4. Follow the Swagger walkthroughs for refresh rotation and logout. Test separate Lead, Developer, and QA accounts through triage, assignment, a failed fix, a new fix attempt, QA pass and reopening. Use another verified issue to check blocked approval and successful release approval. [API walkthroughs](../backend/docs/API.md)
5. Check the BugNova site's uWSGI and HTTP logs for startup errors, redirect loops, and repeated failures. Verify the deployment link from a private browser window. [alwaysdata logs](https://help.alwaysdata.com/en/docs/web-hosting/sites/add-a-site/)

From PowerShell, confirm the health response and verify that a missing API route returns a 404 and a nested frontend route returns HTML.

```powershell
$bugnova = "https://${account}.alwaysdata.net/bugnova"
curl.exe -fsS "$bugnova/api/health/"
curl.exe -sS -I "$bugnova/api/unknown/"
curl.exe -sS -I "$bugnova/projects/1/analytics"
```

Use separately authorized synthetic data only if the hosted database is dedicated to that demo. The seed command requires `BUGNOVA_AUTHORIZED_DEMO_DB` to match the exact `host:port/database` for a hosted database. Leave accounts with unusable passwords unless the demo explicitly needs a sign-in. For a separately approved run, verify the remote database name and role again, then start with this volume in the hosted Bash shell. A second run with identical options leaves the batch intact. [Seed command guide](../backend/docs/demo-data.md)

```bash
BUGNOVA_AUTHORIZED_DEMO_DB="${db_host}:${db_port}/${db_name}" \
  "$app_root/current/.venv/bin/python" "$app_root/current/backend/manage.py" \
  seed_demo_data --days 90 --projects 3 --bugs 300 --seed 42
```

## Maintain and roll back

In **Advanced > Scheduled tasks**, add these two daily **Command** tasks under the same SSH account. Schedule them at different times. Set `BUGNOVA_ENV=production` and `BUGNOVA_PRODUCTION_ENV_FILE=/home/ACCOUNT/apps/bugnova/shared/production.env` in each task's environment. Replace `ACCOUNT` in the commands. Run `cleanup_expired_tokens --dry-run` from the configured SSH session before scheduling it. Schedule jobs daily, for example at 04:15 and 04:35 in the panel's time zone, and inspect both logs after the first run. [Scheduled tasks](https://help.alwaysdata.com/en/docs/web-hosting/tasks/)

```text
/home/ACCOUNT/apps/bugnova/current/.venv/bin/python /home/ACCOUNT/apps/bugnova/current/backend/manage.py cleanup_expired_tokens
/home/ACCOUNT/apps/bugnova/current/.venv/bin/python /home/ACCOUNT/apps/bugnova/current/backend/manage.py prune_rate_limits
```

Use **Usage** to track the shared disk, RAM, and CPU. In SSH, `du -sh "$app_root"` shows BugNova's local disk usage. Django request events include a request ID and route name. Inspect the BugNova site's uWSGI log under `~/admin/logs/uwsgi/`, HTTP log under `~/admin/logs/http/`, and job logs under `~/admin/logs/jobs/`. Keep account-wide retention consistent with the existing sites. Keep the current release and a tested previous release within the shared quota. Keep verified database backups off the host. Keep the Free account active by signing in to the administration panel at the required interval. [Free account activity requirements](https://help.alwaysdata.com/en/docs/admin-billing/profile/suspension/#inactivity)

To roll back code, verify the previous release can use the current database schema. If it can, repeat the atomic `current` switch with the recorded previous release target and restart the BugNova site. Re-run the hosted checks. Schema or data rollback is a separate operation. Test it on an isolated restore first and account for writes made after the backup before doing any production restore.
