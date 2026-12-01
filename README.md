# Evenly

Evenly helps friends split bills for trips, households, and dinners. Record who paid, choose who shared each bill, and see what everyone owes after repayments.

[Open Evenly](https://expense-splitter-ybmu.onrender.com/) · [Run locally](#run-locally) · [Tour the ledger](docs/ledger.md) · [Host the app](docs/setup.md#host-the-app) · [Run the tests](docs/setup.md#run-the-tests)

[![Evenly’s sign-in page showing a $72.30 dinner split three ways at $24.10 each.](docs/images/evenly-landing.jpg)](https://expense-splitter-ybmu.onrender.com/)

## A weekend in Portland

Maya covers the cabin and train tickets, Sam buys groceries, and Jo pays for dinner. Their four bills total **$396.30**, split equally three ways. Sam’s share is **$132.10**. After paying **$45.30** for groceries and sending Maya **$20**, Sam still owes **$66.80**. Select any balance in the app to see that arithmetic.

![The Portland trip ledger showing four expenses totaling $396.30, with Sam and Jo owing Maya a combined $120.](docs/images/trip-ledger.png)

| When you need to… | What you can do |
| --- | --- |
| Split a bill | Choose a payer and any subset of the group. Split equally down to the cent or enter exact amounts. |
| Include a friend who hasn’t signed up | Track them as a guest. Share a single-use invitation so they can claim their existing expenses and balance. |
| Settle up over time | See suggested repayments and record the amount that actually changed hands. Partial payments count, too. |
| Fix an entry | Edit a bill or delete it. Choose **Undo** immediately or restore the original bill later from **Deleted**. |
| Finish a trip | Archive it to clear the active list. Members can revisit the ledger and settle outstanding balances. |
| Recover your account | Choose **Forgot password?** on the sign-in screen. The hosted app emails a single-use link that expires in 30 minutes. |

## Run locally

With Python 3.12 installed, clone the repo and start the local app:

```sh
git clone https://github.com/zombers1/expense-splitter.git
cd expense-splitter
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
python backend/run_local.py
```

Open [Evenly on localhost](http://127.0.0.1:8000), create an account, then create a group. The launcher applies migrations and saves your ledger in SQLite between restarts. For Windows commands, PostgreSQL, and a shareable deployment, see the [setup guide](docs/setup.md).

## Inside the project

FastAPI serves both the JSON API and the HTML, CSS, and JavaScript interface. SQLAlchemy stores the ledger in SQLite or PostgreSQL, and Alembic handles schema changes. The frontend runs directly from the repo without a build step.

| Source | What lives there |
| --- | --- |
| [Ledger arithmetic](backend/app/ledger.py) | Cent allocation, balance components, and suggested transfers |
| [Group and expense API](backend/app/routes_groups.py) | Membership, bills, payments, undo, and archiving |
| [Account links](backend/app/routes_links.py) | Password recovery and guest invitations |
| [Browser interface](backend/app/static/) | Trip dashboard, expense editor, and balance details |
| [Integration tests](backend/tests/test_ledger.py) | Real HTTP requests against an isolated, migrated database |
