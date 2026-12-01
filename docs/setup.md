# Setup and development

## Local setup

Follow the [macOS and Linux quickstart](../README.md#run-locally). On Windows, run these commands from the cloned repo in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe backend/run_local.py
```

The launcher listens on `127.0.0.1:8000`. Set `PORT` to choose another port. The SQLite database and session signing key live under the ignored `backend/.local/` directory. Use the same directory across restarts to keep local accounts and trips.

## PostgreSQL on your machine

With Docker running and the Python virtual environment active, start the database from the repository root. Wait until PostgreSQL is ready to accept connections before applying migrations.

```sh
docker compose up -d db
cd backend
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
python -m alembic upgrade head
python -m uvicorn app.main:app
```

The default PostgreSQL connection matches the included [Compose configuration](../docker-compose.yml). To use another database, set `DATABASE_URL` before running both Alembic and Uvicorn. The command above generates a signing key for the current shell. Keep a stable secret across workers and restarts when hosting. Accounts upgrading from the original hardcoded signing key must sign in again.

## Host the app

One Python web service serves the UI and API. A separate PostgreSQL database keeps the ledger across app restarts. For example, create a Neon Postgres project, open **Connect**, and copy its direct connection string, including the SSL parameters. Create a Render **Web Service** connected to this repo and configure the settings below. [Neon connection guide](https://neon.com/docs/get-started/connect-neon) · [Render FastAPI deployment guide](https://render.com/docs/deploy-fastapi)

| Web service setting | Value |
| --- | --- |
| Branch and root directory | `main` and `backend` |
| Runtime | Python 3, with `PYTHON_VERSION=3.12.14` to match the tested interpreter |
| Build command | `pip install -r requirements.txt` |
| Start command for a single instance | `python -m alembic upgrade head && python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| Health check | `/health` |
| `DATABASE_URL` | The private `postgresql://` connection string from Neon |
| `SECRET_KEY` | A long random value saved in the service environment |

Share the web service’s public HTTPS URL. A new hosted database starts empty. Local SQLite accounts and trips stay on the original machine until migrated separately. To check persistence, create a test trip, redeploy the web service, and open the same trip again. Keep database backups for trips you want to preserve.

The single web worker allows 20 signup attempts per network address every 10 minutes and 60 login attempts per address every 5 minutes. Each account also has an 8-attempt login limit over 5 minutes, cleared by a successful login. A limited request returns HTTP 429 and a `Retry-After` header in seconds. Counters live in memory and reset when the worker restarts.

## Email and password recovery

On the sign-in screen, choose **Forgot password?**. Each reset link expires after 30 minutes, works once, and invalidates existing sessions when used. By default the local launcher saves messages in `backend/.local/mail/`. Open the newest `.eml` for your address on the same machine. On macOS, use **Finder → Go → Go to Folder** to open the hidden directory.

The hosted app sends password reset emails through Brevo using STARTTLS on port `2525`. Render Free blocks outbound connections on the app’s default SMTP port, `587`. [Brevo SMTP setup](https://help.brevo.com/hc/en-us/articles/7924908994450) · [Render free service limits](https://render.com/docs/free#other-limitations)

Verify a sender in Brevo, then open **Settings → SMTP & API → SMTP** to find the SMTP login and generate a key. In the Render web service, open **Environment** and set these variables.

| Variable | Value on Render |
| --- | --- |
| `APP_BASE_URL` | The web service’s public HTTPS origin, used in reset links |
| `MAIL_FROM` | The verified sender, for example `Evenly <support@example.com>` |
| `SMTP_HOST` | `smtp-relay.brevo.com` |
| `SMTP_PORT` | `2525` |
| `SMTP_USER` | The SMTP login shown in Brevo |
| `SMTP_PASSWORD` | The generated Brevo SMTP key. Store it in Render’s environment settings. |

Save and deploy. Once Render shows **Live**, request a reset for a registered account whose inbox you control. Check the inbox and **Transactional → Email → Logs** in Brevo to confirm delivery. To switch addresses later, verify the new sender, update `MAIL_FROM` and redeploy.

## API and tests

While the app is running, open the [interactive API documentation](http://127.0.0.1:8000/docs). Register with `POST /auth/register`, then use `POST /auth/login` with the email in the `username` form field. Use the returned bearer token for group and ledger calls.

Expense and payment creation accept a UUID in the optional `Idempotency-Key` header. Reuse the same key when retrying an entry so it is recorded once. The browser interface supplies this automatically.

### Run the tests

From the repo root with the virtual environment active:

```sh
python -m unittest discover -s backend/tests -v
```

The suite starts a temporary HTTP server, migrates an isolated SQLite database, and checks access rules, rounding, concurrent retries, partial repayments, password recovery, guest claims, trip removal, archiving, and expense restoration.

[Back to Evenly](../README.md)
