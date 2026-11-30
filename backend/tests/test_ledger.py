"""Exercise the running HTTP application against an isolated, migrated database."""
from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3
import time
from email import policy
from email.parser import BytesParser
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from urllib import error, parse, request
from uuid import uuid4


BACKEND = Path(__file__).resolve().parents[1]


class LedgerServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.env = {**os.environ, "DATABASE_URL": f"sqlite:///{temp.name}/test.sqlite3",
                   "SECRET_KEY": "isolated-test-key", "PYTHONPATH": str(BACKEND)}
        # Start with a pre-existing account at the previous repo's migration head.
        cls.db_path = Path(temp.name) / "test.sqlite3"
        cls.mail = Path(temp.name) / "mail"
        cls.env.update(APP_BASE_URL="http://127.0.0.1:8000", LOCAL_MAIL_DIR=str(cls.mail), SMTP_HOST="")
        def migrate(revision):
            subprocess.run([sys.executable, "-m", "alembic", "upgrade", revision], cwd=BACKEND,
                           env=cls.env, check=True, capture_output=True)
        migrate("a39cbbe9ab8d")
        with sqlite3.connect(f"{temp.name}/test.sqlite3") as conn:
            conn.execute("INSERT INTO users(name,email) VALUES ('Legacy','legacy@example.com')")
        migrate("head")
        with sqlite3.connect(f"{temp.name}/test.sqlite3") as conn:
            assert conn.execute("SELECT name FROM users").fetchone()[0] == "Legacy"

        cls.server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app",
            "--host", "127.0.0.1", "--port", "0", "--no-access-log"], cwd=BACKEND, env=cls.env,
            stderr=subprocess.PIPE, text=True)
        cls.addClassCleanup(cls.stop_server)
        for line in cls.server.stderr:
            match = re.search(r"Uvicorn running on (http://127\.0\.0\.1:\d+)", line)
            if match:
                cls.url = match.group(1)
                break
        else:
            raise RuntimeError("Test server failed to start")

    @classmethod
    def stop_server(cls):
        cls.server.terminate()
        cls.server.wait(timeout=8)
        cls.server.stderr.close()

    def call(self, path, method="GET", data=None, token=None, expected=200, key=None):
        headers = {}
        payload = None
        if isinstance(data, str):
            payload = data.encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif data is not None:
            payload = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = "Bearer " + token
        if key:
            headers["Idempotency-Key"] = key
        req = request.Request(self.url + path, data=payload, headers=headers, method=method)
        try:
            response = request.urlopen(req, timeout=10)
        except error.HTTPError as exc:
            response = exc
        with response:
            body = response.read()
            self.assertEqual(response.status, expected, body)
            return json.loads(body) if body else None

    def account(self, name):
        email = name.lower() + "@example.com"
        self.call("/auth/register", "POST", dict(email=email, name=name, password="test-password"))
        form = parse.urlencode(dict(username=email, password="test-password"))
        return self.call("/auth/login", "POST", form)["access_token"]


class AuthProtectionTest(LedgerServerTest):
    def test_browser_policy(self):
        for path in ("/", "/index.html", "/app.js"):
            with self.subTest(path=path), request.urlopen(self.url + path) as response:
                policy = response.headers["Content-Security-Policy"]
                self.assertIn("script-src 'self'", policy)
                self.assertIn("frame-ancestors 'none'", policy)
                self.assertNotIn("unsafe-inline", policy)
        with request.urlopen(self.url + "/docs") as response:
            self.assertIn("Swagger", response.read().decode())

    def test_login_limit_is_scoped_to_account(self):
        self.account("LoginTester")
        form = parse.urlencode(dict(username="logintester@example.com", password="incorrect"))
        for _ in range(8):
            self.call("/auth/login", "POST", form, expected=401)
        self.call("/auth/login", "POST", form, expected=429)
        self.account("Unaffected")


class SignupProtectionTest(LedgerServerTest):
    def test_signup_limit_runs_before_validation(self):
        for _ in range(20):
            self.call("/auth/register", "POST", {}, expected=422)
        req = request.Request(self.url + "/auth/register", data=b"{}",
                              headers={"Content-Type": "application/json"})
        with self.assertRaises(error.HTTPError) as rejected:
            request.urlopen(req)
        with rejected.exception as response:
            self.assertEqual(response.status, 429)
            self.assertGreater(int(response.headers["Retry-After"]), 0)


class GroupLedgerTest(LedgerServerTest):
    def test_end_to_end(self):
        owner = self.account("Ali")
        friend = self.account("Beth")
        outsider = self.account("Cara")
        group = self.call("/groups", "POST", {"name":"House"}, owner, 201)
        path = "/groups/" + str(group["id"])
        def view():
            return self.call(path, token=owner)
        a = view()["members"][0]["id"]
        b = self.call(path+"/members", "POST", {"email":"beth@example.com"}, owner, 201)["id"]
        c = self.call(path+"/members", "POST", {"name":"Dee"}, owner, 201)["id"]
        self.call(path+"/members", "POST", {"name":"Dee"}, owner, 409)
        self.call(path+"/members", "POST", {"name":"New"}, friend, 403)
        self.assertEqual(self.call("/groups", token=outsider), [])
        self.call(path, token=outsider, expected=404)
        self.call(path, expected=401)

        bill = dict(description="Dinner", date="2026-11-30", amount_cents=1000, payer_id=a,
                    shares=[{"member_id": i} for i in (c,b,a)])
        self.call(path+"/expenses", "POST", bill, outsider, 404)
        key = str(uuid4())
        def record(_):
            return self.call(path+"/expenses", "POST", bill, friend, 201, key)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, retry = pool.map(record, range(2))
        self.assertEqual(first, retry)
        detail = view()
        self.assertEqual(len(detail["expenses"]), 1)
        self.assertEqual([s["cents"] for s in detail["expenses"][0]["shares"]], [334,333,333])
        self.assertEqual([m["balance_cents"] for m in detail["members"]], [666,-333,-333])
        payment = dict(sender_id=b, recipient_id=a, amount_cents=100)
        key = str(uuid4())
        for _ in range(2):
            self.call(path+"/payments", "POST", payment, owner, 201, key)
        detail = view()
        self.assertEqual(len(detail["payments"]), 1)
        self.assertEqual([m["balance_cents"] for m in detail["members"]], [566,-233,-333])
        self.call(path+"/payments", "POST", {**payment, "amount_cents":300}, owner, 409)
        url = path+"/expenses/"+str(first["id"])
        custom = {**bill, "shares":[{"member_id":b,"cents":700},{"member_id":c,"cents":300}]}
        self.call(url, "PUT", custom, owner)
        for shares in ([{"member_id":b,"cents":900}], [{"member_id":b},{"member_id":b}],
                       [{"member_id":b},{"member_id":99999}], []):
            self.call(url, "PUT", {**bill, "shares":shares}, owner, 422)
        self.assertEqual(view()["expenses"][0]["split_mode"], "exact")
        for suggestion in view()["suggestions"]:
            self.call(path+"/payments", "POST", suggestion, friend, 201)
        self.assertEqual(view()["suggestions"], [])
        self.assertEqual([m["balance_cents"] for m in view()["members"]], [0,0,0])
        for p in view()["payments"]:
            self.call(path+"/payments/"+str(p["id"]), "DELETE", token=owner, expected=204)
        self.call(url, "DELETE", token=owner, expected=204)
        self.assertEqual(view()["expenses"], [])
        self.assertEqual(view()["suggestions"], [])

    def test_password_recovery(self):
        old_session = self.account("Recover")
        email = "recover@example.com"
        reset = "/auth/password-reset"
        reply = self.call(reset+"/request", "POST", {"email": "unknown@example.com"}, expected=202)
        self.assertEqual(reply, self.call(reset+"/request", "POST", {"email": email}, expected=202))
        self.call(reset+"/request", "POST", {"email": email}, expected=202)
        for _ in range(100):
            files = list(self.mail.glob("*.eml"))
            if files and files[0].stat().st_size:
                break
            time.sleep(.02)
        self.assertEqual(len(files), 1)
        msg = BytesParser(policy=policy.default).parsebytes(files[0].read_bytes())
        self.assertEqual(str(msg["To"]), email)
        token = re.search(r"#reset=([a-zA-Z0-9_-]+)", msg.get_content()).group(1)
        change = {"token": token, "password": "new-password"}
        self.call(reset+"/confirm", "POST", change, expected=204)
        self.call(reset+"/confirm", "POST", change, expected=400)
        self.call("/me", token=old_session, expected=401)
        self.call("/auth/login", "POST", parse.urlencode(dict(username=email,password="test-password")), expected=401)
        new = self.call("/auth/login", "POST", parse.urlencode(dict(username=email,password="new-password")))
        self.assertEqual(self.call("/me", token=new["access_token"])["email"], email)
        # The same digest cannot be used past its expiry.
        import hashlib
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("UPDATE users SET reset_digest=?,reset_expires=0 WHERE email=?",
                         (hashlib.sha256(token.encode()).hexdigest(), email))
        self.call(reset+"/confirm", "POST", change, expected=400)

    def test_guest_claim(self):
        owner = self.account("TripOwner")
        friend = self.account("Traveller")
        group = self.call("/groups", "POST", {"name":"Trip"}, owner, 201)
        path = "/groups/" + str(group["id"])
        payer = self.call(path, token=owner)["members"][0]["id"]
        guest = self.call(path+"/members", "POST", {"name":"Guest"}, owner, 201)["id"]
        self.call(path+"/expenses", "POST", dict(description="Tickets", date="2026-11-30",
            amount_cents=1500, payer_id=payer, shares=[{"member_id":guest}]), owner, 201)
        url = f"{path}/members/{guest}/invite"
        self.call(url, "POST", token=friend, expected=404)
        def invite():
            return self.call(url, "POST", token=owner)
        revoked = invite()
        self.call(url, "DELETE", token=owner, expected=204)
        self.call("/invitations/accept", "POST", revoked, friend, 410)
        replaced = invite()
        active = invite()
        self.call("/invitations/accept", "POST", replaced, friend, 410)
        self.call("/invitations/accept", "POST", active, owner, 409)
        self.call("/invitations/accept", "POST", active, expected=401)
        self.assertEqual(self.call("/invitations/preview", "POST", active, friend),
                         {"guest":"Guest", "group":"Trip"})
        self.assertEqual(self.call("/invitations/accept", "POST", active, friend)["group_id"], group["id"])
        self.call("/invitations/accept", "POST", active, friend, 410)
        detail = self.call(path, token=friend)
        self.assertEqual(detail["members"][1]["id"], guest)
        self.assertEqual(detail["members"][1]["balance_cents"], -1500)
        self.assertEqual(detail["members"][1]["user_id"], self.call("/me", token=friend)["id"])
        self.call(url, "POST", token=owner, expected=404)

    def test_trip_and_member_removal(self):
        owner = self.account("TourOwner")
        friend = self.account("TourFriend")
        group = self.call("/groups", "POST", {"name": "Meadow"}, owner, 201)
        path = "/groups/" + str(group["id"])
        other = self.call("/groups", "POST", {"name": "Hill"}, owner, 201)
        other_path = "/groups/" + str(other["id"])
        payer = self.call(path, token=owner)["members"][0]["id"]
        email = {"email": "tourfriend@example.com"}
        participant = self.call(path + "/members", "POST", email, owner, 201)["id"]
        guest = self.call(path + "/members", "POST", {"name": "Guest"}, owner, 201)["id"]
        target = path + "/members/" + str(participant)
        guest_url = path + "/members/" + str(guest)
        link = self.call(guest_url + "/invite", "POST", token=owner)
        bill = dict(description="Train", date="2026-11-30", amount_cents=1200,
                    payer_id=payer, shares=[{"member_id": participant}])
        expense = self.call(path + "/expenses", "POST", bill, owner, 201)["id"]
        self.call(path, "DELETE", token=friend, expected=403)
        self.call(target, "DELETE", token=friend, expected=403)
        self.call(path + "/members/" + str(payer), "DELETE", token=owner, expected=409)
        self.call(other_path + "/members/" + str(participant), "DELETE", token=owner, expected=404)
        self.call(guest_url, "DELETE", token=owner, expected=204)
        self.call("/invitations/accept", "POST", link, friend, 410)
        self.call(guest_url + "/invite", "POST", token=owner, expected=404)
        self.call(target, "DELETE", token=owner, expected=204)
        self.assertEqual(self.call("/groups", token=friend), [])
        self.call(path, token=friend, expected=404)
        self.call(path + "/expenses", "POST", bill, friend, 404)
        self.call(path + "/expenses", "POST", bill, owner, 422)
        view = self.call(path, token=owner)
        former = next(m for m in view["members"] if m["id"] == participant)
        self.assertFalse(former["active"])
        self.assertEqual(former["balance_cents"], -1200)
        self.call(path + "/expenses/" + str(expense), "PUT", {**bill, "amount_cents": 1000}, owner)
        payment = self.call(path + "/payments", "POST", dict(sender_id=participant,
                            recipient_id=payer, amount_cents=400), owner, 201)["id"]
        self.assertEqual(self.call(path + "/members", "POST", email, owner, 201)["id"], participant)
        self.assertEqual(self.call(path, token=friend)["id"], group["id"])
        self.call(path, "DELETE", token=owner, expected=204)
        self.call(path, token=friend, expected=404)
        self.assertEqual(self.call("/groups", token=owner), [other])
        with sqlite3.connect(self.db_path) as db:
            for table in ("members", "expenses", "payments"):
                self.assertEqual(db.execute("SELECT COUNT(*) FROM " + table + " WHERE group_id=?",
                                            (group["id"],)).fetchone()[0], 0)
            self.assertIsNone(db.execute("SELECT 1 FROM shares WHERE expense_id=?", (expense,)).fetchone())
            self.assertIsNone(db.execute("SELECT 1 FROM payments WHERE id=?", (payment,)).fetchone())

    def test_archive_undo_and_balance_breakdown(self):
        owner = self.account("CabinOwner")
        friend = self.account("CabinFriend")
        stranger = self.account("OtherTraveller")
        group = self.call("/groups", "POST", {"name": "Cabin"}, owner, 201)
        path = "/groups/" + str(group["id"])
        a = self.call(path, token=owner)["members"][0]["id"]
        b = self.call(path + "/members", "POST", {"email": "cabinfriend@example.com"}, owner, 201)["id"]
        bill = dict(description="Groceries", date="2026-11-30", amount_cents=1001,
                    payer_id=a, shares=[{"member_id": a}, {"member_id": b}])
        key = str(uuid4())
        expense = self.call(path + "/expenses", "POST", bill, owner, 201, key)["id"]
        url = path + "/expenses/" + str(expense)
        self.call(path + "/payments", "POST", dict(sender_id=b, recipient_id=a, amount_cents=200), friend, 201)
        original = self.call(path, token=owner)
        self.assertEqual([m["balance_cents"] for m in original["members"]], [300, -300])
        self.assertEqual(original["members"][0]["breakdown_cents"],
                         dict(bills_paid=1001, shares_owed=501, payments_sent=0, payments_received=200))
        self.assertEqual(original["members"][1]["breakdown_cents"],
                         dict(bills_paid=0, shares_owed=500, payments_sent=200, payments_received=0))
        self.call(url, "DELETE", token=friend, expected=204)
        deleted = self.call(path, token=owner)
        self.assertEqual(deleted["expenses"], [])
        self.assertEqual(deleted["deleted_expenses"][0]["id"], expense)
        self.assertEqual([m["balance_cents"] for m in deleted["members"]], [-200, 200])
        self.call(url, "PUT", bill, owner, 409)
        self.call(path + "/expenses", "POST", bill, owner, 201, key)
        self.assertEqual(self.call(path, token=owner)["expenses"], [])
        self.call(url + "/restore", "PUT", token=stranger, expected=404)
        self.call(path + "/archive", "PUT", {"archived": True}, friend, 403)
        self.call(path + "/archive", "PUT", {"archived": True}, owner)
        self.assertEqual(self.call("/groups", token=friend), [])
        self.assertEqual(self.call("/groups?include_archived=true", token=friend)[0]["archived"], True)
        self.assertEqual(self.call("/groups?include_archived=true", token=stranger), [])
        self.assertEqual(self.call(path, token=friend)["payments"], original["payments"])
        for _ in range(2):
            self.call(url + "/restore", "PUT", token=friend, expected=204)
        self.call(path + "/archive", "PUT", {"archived": False}, owner)
        self.assertEqual(self.call(path, token=friend), original)
        self.assertEqual(self.call("/groups", token=friend), [group])
