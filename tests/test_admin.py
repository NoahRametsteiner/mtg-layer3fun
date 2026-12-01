"""Check admin access, status privacy and the public reverse-proxy contract."""

import hashlib  # Store a test customer session exactly like the sign-in route.
import json  # Seed immutable order snapshots.
import os  # Supply isolated deployment configuration.
import secrets  # Generate unique test-only tokens.
import tempfile  # Never touch a real order database.
import time  # Exercise expiry and revocation.
import unittest  # Use the existing test runner.
from pathlib import Path  # Create the temporary database path.
from unittest.mock import patch  # Isolate mail and environment settings.
from fastapi.testclient import TestClient  # Run the real HTTP routes.
from uvicorn.middleware.proxy_headers import (
    ProxyHeadersMiddleware,
)  # Exercise the shipped peer-trust implementation.
from backend import mail  # Keep the test outbox offline.
from backend.admin import COOKIE  # Verify the actual administrator cookie.
from backend.main import app, cookie_name  # Use the real app and customer session name.
from backend.storage import database, initialize  # Exercise upgrades and inspect stored states.


class AdminTest(unittest.TestCase):
    def setUp(self):
        tmp = (
            tempfile.TemporaryDirectory()
        )  # Give each test an independent database and rate-limit window.
        self.addCleanup(tmp.cleanup)
        self.token = secrets.token_urlsafe(32)  # No production credential is used by the test.
        self.origin = "https://shop.example.com"
        settings = {
            "DB_PATH": str(Path(tmp.name) / "orders.db"),
            "ADMIN_TOKEN": self.token,
            "PUBLIC_ORIGIN": self.origin,
            "COOKIE_SECURE": "true",
            "FORWARDED_ALLOW_IPS": "192.0.2.10",
        }
        self.enterContext(
            patch.dict(os.environ, settings)
        )  # Restore the outer environment after each test.
        self.enterContext(
            patch.object(mail, "deliver_orders")
        )  # Suppress background delivery for seeded rows.
        self.client = self.enterContext(TestClient(app, base_url=self.origin))  # Run startup migrations.
        with database() as db:
            db.execute(
                "INSERT INTO sessions VALUES(?,?,?)",
                (hashlib.sha256(b"test-customer").hexdigest(), "friend@example.com", time.time() + 3600),
            )
            db.executemany(
                "INSERT INTO orders(id,email,request_key,created,items,total_cents) VALUES(?,?,?,?,?,?)",
                [
                    (
                        f"L3-{i}",
                        "friend@example.com" if i == 0 else "other@example.com",
                        str(i),
                        i + 1,
                        json.dumps(
                            [{"card": {"name": "Island"}, "qty": 9, "finish": "Foil", "unit_cents": 50}]
                        ),
                        450,
                    )
                    for i in range(26)
                ],
            )
        self.client.cookies.set(cookie_name, "test-customer")  # Establish an ordinary buyer identity.

    def login(self):
        return self.client.post(
            "/api/admin/login", json={"token": self.token}
        )  # Use the public form's API.

    def test_access_and_status(self):
        path = "/api/admin/orders/L3-0/status"
        edit = {"previous": "Received", "status": "Printing"}
        self.assertEqual(
            self.client.get("/api/admin/orders").status_code, 401
        )  # A buyer cannot list the shop's orders.
        self.assertEqual(
            self.client.post(path, json=edit).status_code, 401
        )  # A buyer cannot mark an order.
        user_orders = self.client.get("/api/orders").json()
        self.assertEqual([(o["id"], o["status"]) for o in user_orders], [("L3-0", "Received")])
        reply = self.login()
        self.assertEqual(reply.status_code, 200)
        self.assertIn(COOKIE + "=", reply.headers["set-cookie"])  # The owner session uses its own host-prefixed cookie.
        for flag in ("HttpOnly", "Secure", "SameSite=strict", "Path=/"):
            self.assertIn(
                flag, reply.headers["set-cookie"]
            )  # Admin credentials stay in a host-bound browser cookie.
        self.assertNotIn(self.token, reply.text)
        first = self.client.get("/api/admin/orders").json()
        self.assertEqual(len(first["orders"]), 25)
        self.assertTrue(first["more"])
        self.assertEqual(self.client.get("/api/admin/orders?page=2").json()["orders"][0]["id"], "L3-0")
        self.assertEqual(first["statuses"], ["Received", "Printing", "Ready", "Completed", "Cancelled"])
        self.assertEqual(self.client.post(path, json=edit).status_code, 200)
        self.assertEqual(
            self.client.post(path, json={"previous": "Received", "status": "Completed"}).status_code, 409
        )  # Stale edit.
        self.assertEqual(
            self.client.post(path, json={"previous": "Printing", "status": "unknown"}).status_code, 422
        )
        updated = self.client.get("/api/orders").json()[0]  # The buyer sees the operator's change.
        self.assertEqual(
            updated, {**user_orders[0], "status": "Printing"}
        )  # All receipt amounts and printings remain intact.
        self.assertEqual(self.client.post("/api/admin/logout", json={}).status_code, 200)
        self.assertEqual(self.client.get("/api/admin/orders").status_code, 401)

    def test_workshop_overview(self):
        # Recreate an upgrade with legacy receipts, an expired verified session and a code-only visitor.
        with database() as db:
            db.execute("DROP TABLE verified_users")  # The earlier release had no customer registry.
            db.execute("INSERT INTO sessions VALUES('old','visitor@example.com',1)")
            db.execute("INSERT INTO codes VALUES('unverified@example.com','unused',1,5)")
            db.execute("UPDATE orders SET status='Cancelled' WHERE id='L3-0'")
            db.execute("UPDATE orders SET status='Ready' WHERE id='L3-1'")
            db.execute("UPDATE orders SET status='Completed' WHERE id='L3-2'")
            charges = {"Non Foil": {"sheets": 1, "rate_cents": 360}, "Surge Foil": {"sheets": 1, "rate_cents": 450}}
            db.execute("UPDATE orders SET status='Printing', sheet_charges=?, total_cents=810 WHERE id='L3-3'", (json.dumps(charges),))
            mixed = [{"finish": "Foil", "qty": 4}, {"finish": "Foil", "qty": 5}]
            db.execute("UPDATE orders SET items=? WHERE id='L3-4'", (json.dumps(mixed),))  # One legacy sheet.
        initialize()  # Backfill both buyers and the retained session, without counting an OTP request.
        with database() as db:
            db.execute("DELETE FROM sessions")  # The verified user count survives session cleanup.
        initialize()  # A second startup must preserve the backfilled users.
        self.assertEqual(self.client.get("/api/admin/orders").status_code, 401)
        self.login()
        overview = self.client.get("/api/admin/orders").json()["overview"]
        self.assertEqual(overview, {
            "verified_users": 3, "buyers": 2, "orders": 26, "order_value_cents": 11610,
            "by_status": {"Received": 22, "Printing": 1, "Ready": 1, "Completed": 1, "Cancelled": 1},
            "sheets_to_print": {"Non Foil": 1, "Foil": 22, "Surge Foil": 1},
        })
        self.assertEqual(self.client.get("/api/admin/orders?page=2").json()["overview"], overview)
        self.client.post("/api/admin/orders/L3-3/status", json={"previous": "Printing", "status": "Ready"})
        updated = self.client.get("/api/admin/orders").json()["overview"]
        self.assertEqual(updated["sheets_to_print"], {"Non Foil": 0, "Foil": 22, "Surge Foil": 0})
        self.assertEqual(updated["by_status"]["Ready"], 2)

    def test_token_lifetime_and_throttle(self):
        self.assertEqual(self.login().status_code, 200)
        with patch.dict(os.environ, {"ADMIN_TOKEN": secrets.token_urlsafe(32)}):
            self.assertEqual(
                self.client.get("/api/admin/orders").status_code, 401
            )  # Rotating the master key invalidates old cookies.
        with database() as db:
            db.execute("UPDATE admin_sessions SET expires=0")
        self.assertEqual(
            self.client.get("/api/admin/orders").status_code, 401
        )  # Expiry is enforced on the server.
        with patch.dict(os.environ, {"ADMIN_TOKEN": ""}):
            self.assertEqual(self.login().status_code, 503)  # Missing configuration never grants access.
        for _ in range(7):
            self.assertEqual(
                self.client.post("/api/admin/login", json={"token": "incorrect"}).status_code, 401
            )
        limited = self.login()
        self.assertEqual(limited.status_code, 429)
        self.assertIn("Retry-After", limited.headers)

    def test_browser_and_proxy_boundary(self):
        self.assertEqual(
            self.client.get("/api/prices", headers={"Host": "other.example.com"}).status_code, 400
        )
        answer = self.client.post(
            "/api/admin/login",
            json={"token": self.token},
            headers={"Origin": "https://other.example.com"},
        )
        self.assertEqual(
            answer.status_code, 403
        )  # Refuse foreign browser origins before reading credentials.
        self.assertIn("no-store", answer.headers["cache-control"])
        self.assertIn("frame-ancestors 'none'", answer.headers["content-security-policy"])
        too_large = self.client.post(
            "/api/admin/login",
            content=(b"x" * 65536 for _ in range(5)),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(too_large.status_code, 413)  # Streaming bodies also obey the limit.
        forwarded = {
            "X-Forwarded-Proto": "https",
            "X-Forwarded-For": "198.51.100.4",
            "Host": "shop.example.com",
        }
        proxy = ProxyHeadersMiddleware(
            app, trusted_hosts="192.0.2.10"
        )  # Only the internal proxy is trusted.
        for ip, expected in [("192.0.2.20", 403), ("192.0.2.10", 200)]:
            with TestClient(proxy, base_url="http://shop.example.com", client=(ip, 12345)) as peer:
                self.assertEqual(
                    peer.post(
                        "/api/admin/login", json={"token": self.token}, headers=forwarded
                    ).status_code,
                    expected,
                )
        with database() as db:
            visitor = db.execute("SELECT ip FROM request_limits WHERE action='admin-login'").fetchone()[
                "ip"
            ]
        self.assertEqual(
            visitor, "198.51.100.4"
        )  # Rate-limit the restored visitor after trusted forwarding.
