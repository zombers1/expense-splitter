# Expense Splitter

A shared ledger for trips, households, and meals. Create a group, enter a bill, choose who paid and who participated, and record repayments as friends settle up.

## Run locally

From the repository root, with Python 3.12 or newer:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
python backend/run_local.py
```

On Windows, use `py -3.12 -m venv .venv` and activate with `.venv\Scripts\Activate.ps1` in PowerShell.

Open [Expense Splitter](http://127.0.0.1:8000) and create an account. The launcher applies migrations and keeps the SQLite database and session signing key in the ignored `backend/.local/` directory. Restarting the launcher preserves your ledger. Use the `PORT` environment variable to select a different port.

## Use a group

1. Create a group and choose its currency. Each group keeps a separate ledger.
2. Add a friend by registered email to give them access, or add a named guest to track their share. A guest is a ledger entry and has no login. The group owner manages membership.
3. Add an expense, choose a payer, and select participants. An equal split assigns leftover cents in the order people joined. For an exact split, enter each selected person’s share. The total must match the bill.
4. Check balances and suggested repayments. Once money changes hands, choose **Record** and enter the amount paid. Partial repayments update the outstanding balances. The app records payments made elsewhere.
5. Select an expense to change or delete it. To undo a repayment, select it in the Payments tab and delete it. Group account members can maintain the shared ledger.

## PostgreSQL and the API

The existing PostgreSQL workflow and authentication endpoints are supported. With the virtual environment active, start the database from the repo root:

```sh
docker compose up -d db
cd backend
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
python -m alembic upgrade head
python -m uvicorn app.main:app
```

The default connection uses the local PostgreSQL database configured in `docker-compose.yml`. Set `DATABASE_URL` to use another database. Supply a persistent `SECRET_KEY` across workers and restarts to keep sessions valid. Upgrading from the original hardcoded signing key requires signing in again. Both startup methods serve the web interface at `/` and the [interactive API documentation at /docs](http://127.0.0.1:8000/docs).

Expense and payment creation accept an optional UUID in the `Idempotency-Key` header. Reuse a key when retrying the same entry. The web interface does this automatically.

## Verify

From the repo root with the virtual environment active:

```sh
python -m unittest discover -s backend/tests -v
```

The tests migrate an isolated database and exercise the HTTP API, including existing account preservation, group permissions, split validation, concurrent retries, partial payments, and corrections.

## Password recovery and guest invitations

Select **Forgot password?** on the sign-in page. Reset links expire after 30 minutes, work once, and sign out existing sessions on use. In the local launcher, reset messages are saved as private email files under `backend/.local/mail/`. Open the newest message for your address and follow its link on the same Mac. The app serves only the static frontend directory.

For a hosted instance, configure these environment variables for outbound email:

| Variable | Value |
| --- | --- |
| `APP_BASE_URL` | Public HTTPS origin for this instance |
| `MAIL_FROM` | Sender address approved by your mail provider |
| `SMTP_HOST`, `SMTP_PORT` | Provider's STARTTLS server and port (defaults to 587) |
| `SMTP_USER`, `SMTP_PASSWORD` | Provider credentials if authentication is required |

Group owners can select **Invite** next to a guest and privately share the generated link. The recipient signs in or creates an account, previews the group and guest name, then accepts. Their account takes over the existing guest membership and its balances. Each link expires after seven days and can be replaced or revoked through the same dialog. A link from the local launcher works on the Mac running the app. For remote friends, create invitations from the deployed HTTPS site.

## Remove people, expenses, or trips

Owners can choose **Remove** beside a person under **Balances**. Removal ends their access, revokes their guest invitation, and excludes them from new bills. Earlier entries keep their names and amounts. Former members with an outstanding balance remain visible for settlement. Adding the same account by email or the same guest by name restores their membership.

Select a bill in **Expenses** to edit it or choose **Delete**. The confirmation identifies the entry and amount. To remove an entire group, the owner can choose **Delete trip** and confirm the trip name shown. This permanently removes the group's ledger for everyone.

## Undo, archive and balances

- After deleting an expense, choose **Undo** in the ledger. The **Deleted** tab also lets members restore a bill after refreshing or signing back in. Restoring brings back the original date, payer and exact shares. Permanent trip deletion also clears recoverable bills.
- Owners can **Archive trip** to move a group out of the active picker for everyone. Use **Archived trips** to open its ledger, or **Reopen trip** to return it to the picker. Archiving organizes trips; existing members can still record corrections and repayments.
- Select your balance in the summary, or anyone's amount under **Balances**, to see bills paid, shares owed, repayments sent and repayments received. Each line shows its signed contribution to the final balance.
