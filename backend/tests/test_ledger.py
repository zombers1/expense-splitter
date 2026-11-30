"""Exercise the running HTTP application against an isolated, migrated database."""
from concurrent.futures import ThreadPoolExecutor
import json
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


class GroupLedgerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.env = {**os.environ, "DATABASE_URL": f"sqlite:///{temp.name}/test.sqlite3",
                   "SECRET_KEY": "isolated-test-key", "PYTHONPATH": str(BACKEND)}
        # Start with a pre-existing account at the previous repo's migration head.
        import sqlite3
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
