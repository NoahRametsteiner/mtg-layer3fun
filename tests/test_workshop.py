"""Run with python -m unittest discover -s tests after installing httpx for the test client."""

import json  # Load the same reference printings as the running app.
import os  # Point the app at a temporary database.
import re  # Read the six-digit code from a captured email.
import tempfile  # Isolate all test data from real orders.
import time  # Wait briefly for the asynchronous mail worker.
import unittest  # Use the standard library's test runner.
from pathlib import Path  # Locate temporary and bundled files.
from unittest.mock import patch  # Substitute captured mail and deterministic remote card lookups.
from uuid import uuid4  # Generate independent checkout attempts.
from fastapi.testclient import TestClient  # Exercise the actual HTTP endpoints and cookies.
from backend import catalog, mail  # Inspect deck parsing and wake the delivery worker.
from backend.main import app  # Run the application with its real startup/shutdown hooks.
from backend.storage import ROOT, database  # Inspect durable state after requests complete.


class WorkshopTest(unittest.TestCase):
    def test_order_lifecycle(self):
        messages = []  # Capture outgoing emails without any production credentials.
        unavailable = True  # Simulate an SMTP interruption immediately after checkout.

        def send(to, subject, body, message_id=None, *, html=None):
            if message_id and unavailable:  # Only order mail fails during the temporary outage.
                raise OSError("test SMTP interruption")
            messages.append((to, subject, body))  # Preserve delivered codes and fulfillment details.

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(
                os.environ, {"DB_PATH": str(Path(tmp) / "test.db"), "ORDER_EMAIL": "owner@example.com"}
            ),
            patch.object(mail, "send", send),
        ):
            with TestClient(app, base_url="https://shop.local") as client:
                cards = client.get("/api/featured").json()  # Use real, cached Scryfall printings.
                a, b = [card["id"] for card in cards[:2]]  # Mix two different cards on one sheet.
                foils = [{"id": a, "finish": "Foil", "qty": 4}, {"id": b, "finish": "Foil", "qty": 5}]
                order = {"key": str(uuid4()), "items": foils}  # Reuse this key to test a lost response.
                self.assertEqual(
                    client.post("/api/orders", json=order).status_code, 401
                )  # Anonymous checkout fails.
                self.assertEqual(
                    client.get("/api/orders").status_code, 401
                )  # Anonymous histories stay private.

                def sign_in(email):
                    address = {"email": email}  # A single normalized address identifies the account.
                    self.assertEqual(
                        client.post("/api/auth/code", json=address).status_code, 202
                    )  # Deliver a code.
                    self.assertEqual(
                        client.post("/api/auth/code", json=address).status_code, 429
                    )  # Enforce resend cooldown.
                    body = {
                        **address,
                        "code": re.search(r"\b\d{6}\b", messages[-1][2])[0],
                    }  # Read what the user received.
                    response = client.post(
                        "/api/auth/verify", json=body
                    )  # Verify through the same route as Svelte.
                    self.assertEqual(response.status_code, 200)  # Verification establishes a session.
                    self.assertIn(
                        "HttpOnly", response.headers["set-cookie"]
                    )  # Hide the session from browser JS.
                    self.assertIn(
                        "Secure", response.headers["set-cookie"]
                    )  # Production cookies require HTTPS.
                    self.assertEqual(
                        client.post("/api/auth/verify", json=body).status_code, 400
                    )  # Codes cannot be replayed.

                sign_in("Friend@example.com")  # Place the first friend's order.
                split = [{**foils[0], "qty": 1}, {**foils[1], "finish": "Surge Foil", "qty": 1}]
                self.assertEqual(
                    client.post("/api/orders", json={**order, "items": split, "expected_total_cents": 450}).status_code, 409
                )  # Two different finishes cannot share one sheet, even for one card each.
                self.assertEqual(
                    client.post("/api/orders", json={**order, "items": []}).status_code, 422
                )  # Empty orders fail.
                order["items"] = foils + [
                    {"id": a, "finish": "Non Foil", "qty": 10},
                    {"id": b, "finish": "Surge Foil", "qty": 1},
                ]  # Four sheets across three finishes.
                receipt = client.post(
                    "/api/orders", json=order
                ).json()  # The order survives the SMTP outage.
                self.assertIn("id", receipt)  # A successful checkout returns its reference.
                self.assertEqual(
                    client.post("/api/orders", json=order).json(), receipt
                )  # Retry returns the same order.
                history = client.get("/api/orders").json()  # Read this user's saved order.
                self.assertEqual(history[0]["total_cents"], 1620)  # Ten Non Foil, nine mixed Foil and one Surge Foil.
                self.assertEqual([charge["sheets"] for charge in history[0]["sheet_charges"].values()], [2, 1, 1])
                self.assertEqual(len(history), 1)  # Double submission creates only one record.
                self.assertEqual(
                    history[0]["items"][1]["card"]["id"], b
                )  # Exact printing survives checkout.
                for _ in range(100):  # Wait for the simulated failure to be persisted.
                    with database() as db:
                        if db.execute("SELECT retry_after FROM orders").fetchone()[0]:
                            break
                    time.sleep(0.02)
                with database() as db:
                    self.assertGreater(
                        db.execute("SELECT retry_after FROM orders").fetchone()[0], 0
                    )  # Failure is queued for retry.
                    db.execute("UPDATE orders SET retry_after=0")  # Advance the retry for a fast test.
                unavailable = False
                mail.wake.set()  # Restore SMTP and ask the worker to drain the outbox.
                for _ in range(100):
                    if any(to == "owner@example.com" for to, _, _ in messages):
                        break  # Wait for successful delivery.
                    time.sleep(0.02)
                sent = [body for to, _, body in messages if to == "owner@example.com"]
                self.assertEqual(len(sent), 1)  # One accepted owner notification for the saved order.
                self.assertTrue(
                    all(
                        word in sent[0]
                        for word in (
                            "friend@example.com",
                            "Foil",
                            "10 cards / 2 sheets × €3.60 = €7.20",
                            "Sol Ring",
                            "https://scryfall.com/",
                        )
                    )
                )  # Include fulfillment details.
                client.post("/api/auth/logout", json={})  # Revoke the first session.
                sign_in("other@example.com")  # Sign in from the same browser as another user.
                self.assertEqual(
                    client.get("/api/orders").json(), []
                )  # Orders are scoped to the verified address.
                client.post(
                    "/api/auth/code", json={"email": "third@example.com"}
                )  # Exercise attempt limits on a fresh inbox.
                actual = re.search(r"\b\d{6}\b", messages[-1][2])[
                    0
                ]  # Keep the correct code for the last attempt.
                bad = "111111" if actual != "111111" else "222222"  # Choose a guaranteed incorrect code.
                for _ in range(5):
                    client.post(
                        "/api/auth/verify", json={"email": "third@example.com", "code": bad}
                    )  # Exhaust the guess budget.
                self.assertEqual(
                    client.post(
                        "/api/auth/verify", json={"email": "third@example.com", "code": actual}
                    ).status_code,
                    400,
                )  # A locked code stays invalid.
                with database() as db:
                    db.execute("UPDATE sends SET created=created-61 WHERE email='other@example.com'")  # Advance the resend cooldown.
                sign_in("Other@example.com")  # A second valid login must count as the same verified customer.
                with database() as db:
                    self.assertEqual(
                        [row["email"] for row in db.execute("SELECT email FROM verified_users ORDER BY email")],
                        ["friend@example.com", "other@example.com"],
                    )  # Both verified customers count, including the signed-out buyer and the non-buyer.

    def test_moxfield_export(self):
        rows = catalog.identifiers(
            "Commander\n1 Sol Ring (CMM) 410 *F*\n\n5x Island\n"
        )  # Read a representative Moxfield export.
        self.assertEqual(
            rows, [(1, {"set": "cmm", "collector_number": "410"}), (5, {"name": "Island"})]
        )  # Preserve exact print and count.
        cards = json.loads(
            (ROOT / "backend/featured.json").read_text()
        )  # Use artifacts that ship with the app.
        self.assertEqual(len(cards), 9)  # All featured cards should resolve on first load.
        for card in cards:
            self.assertTrue(
                (ROOT / "frontend/public" / card["art"].lstrip("/")).is_file()
            )  # Each featured printing has local art.

    def test_public_deck_boards(self):
        # Model the v3 public-deck response without requiring someone's approved Moxfield identity.
        main = {"quantity": 4, "card": {"scryfall_id": "46ca0b66-a000-4483-b916-f5b89e710244"}}
        commander = {"quantity": 1, "card": {"scryfall_id": "1920dae4-fb92-4f19-ae4b-eb3276b8dac7"}}
        boards = {
            "commanders": {"cards": {"c": commander}},
            "mainboard": {"cards": {"m": main}},
            "sideboard": {"cards": {"s": main}},
        }
        with (
            patch.dict(os.environ, {"MOXFIELD_USER_AGENT": "test-agent"}),
            patch.object(catalog, "fetch", return_value={"boards": boards}) as fetch,
        ):
            rows = catalog.public_deck(
                "https://moxfield.com/decks/PublicDeck123"
            )  # Read the deck through the URL parser.
        self.assertEqual(
            rows,
            [(1, {"id": commander["card"]["scryfall_id"]}), (4, {"id": main["card"]["scryfall_id"]})],
        )  # Preserve printings and leave out the sideboard.
        fetch.assert_called_once_with(
            "https://api2.moxfield.com/v3/decks/all/PublicDeck123", agent="test-agent"
        )  # Use the configured provider identity.

    def test_frozen_prices_across_upgrades(self):
        """Migrate an old order, price a new one, then change .env and retry both reads and checkout."""
        from backend.main import (
            require_user,
        )  # Exercise the normal order routes with a fixed test identity.

        email = "buyer@example.com"  # Both saved receipts belong to this buyer.
        card = json.loads((ROOT / "backend/featured.json").read_text())[
            0
        ]  # Reuse a real, recognized printing.
        items = [
            {"card": card, "finish": finish, "qty": 9} for finish in ("Non Foil", "Foil", "Surge Foil")
        ]
        original_rates = [40, 50, 50]  # These apply to unpriced orders even with a customized .env.
        new_rates = [555, 610, 700]  # Deliberately make each finish distinct to catch mapping errors.
        settings = dict(
            zip(
                ("SHEET_PRICE_NON_FOIL_CENTS", "SHEET_PRICE_FOIL_CENTS", "SHEET_PRICE_SURGE_FOIL_CENTS"),
                map(str, new_rates),
            )
        )
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(
                os.environ,
                {**settings, "DB_PATH": str(Path(tmp) / "old.db"), "ORDER_EMAIL": "owner@example.com"},
            ),
            patch.object(mail, "deliver_orders"),
            patch.dict(app.dependency_overrides, {require_user: lambda: email}),
        ):
            with database() as db:
                db.execute("""CREATE TABLE orders(id TEXT PRIMARY KEY, email TEXT, request_key TEXT, created INTEGER,
                    items TEXT, notified INTEGER DEFAULT 0, retry_after INTEGER DEFAULT 0, UNIQUE(email, request_key))""")  # Original schema.
                db.execute(
                    "INSERT INTO orders VALUES(?,?,?,?,?,1,0)",
                    ("L3-LEGACY", email, str(uuid4()), 1, json.dumps(items)),
                )  # Already notified.
            order = {
                "key": str(uuid4()),
                "items": [
                    {"id": card["id"], "finish": row["finish"], "qty": row["qty"]} for row in items
                ],
            }
            with TestClient(app) as client:
                self.assertEqual(
                    list(client.get("/api/prices").json().values()), new_rates
                )  # Live quotes read the environment.
                legacy = client.get("/api/orders").json()[
                    0
                ]  # The first boot upgrades the original receipt.
                self.assertEqual(
                    [row["unit_cents"] for row in legacy["items"]], original_rates
                )  # Freeze the original per-card rates.
                self.assertEqual(legacy["total_cents"], 1260)  # Three old sheets cost €12.60.
                self.assertEqual(
                    client.post("/api/orders", json={**order, "expected_total_cents": 1260}).status_code,
                    409,
                )  # Require a fresh quote.
                self.assertEqual(
                    len(client.get("/api/orders").json()), 1
                )  # An outdated quote creates no order.
                order["expected_total_cents"] = 1865  # One sheet at each of the three custom rates.
                receipt = client.post(
                    "/api/orders", json=order
                ).json()  # Store a second receipt at the current price.
                self.assertIn("id", receipt)
            with patch.dict(os.environ, {"SHEET_PRICE_FOIL_CENTS": "800"}), TestClient(app) as client:
                self.assertEqual(
                    client.get("/api/prices").json()["Foil"], 800
                )  # A restart applies an edited .env.
                saved, old = client.get(
                    "/api/orders"
                ).json()  # Read both receipts after the second startup.
                self.assertEqual(old, legacy)  # The migration does not run again.
                self.assertEqual(
                    [charge["rate_cents"] for charge in saved["sheet_charges"].values()], new_rates
                )  # The second receipt keeps its rates.
                self.assertEqual(saved["total_cents"], 1865)  # Its total is independent of the new quote.
                self.assertEqual(
                    client.post("/api/orders", json=order).json(), receipt
                )  # Retry returns the prior sale at its original price.
                with database() as db:
                    self.assertEqual(
                        db.execute("SELECT notified FROM orders WHERE id='L3-LEGACY'").fetchone()[0], 1
                    )  # Preserve delivery state.
                    pending = db.execute(
                        "SELECT * FROM orders WHERE id=?", (receipt["id"],)
                    ).fetchone()  # Simulate a delayed notification.
                with patch.object(mail, "send") as delivered:
                    mail.notify(pending)  # Render from the saved line items and total.
                    self.assertIn(
                        "Order total: €18.65", delivered.call_args.args[2]
                    )  # Mail agrees with the receipt.
                    self.assertIn(
                        "1 sheet × €6.10 = €6.10", delivered.call_args.args[2]
                    )  # Delayed delivery keeps the historical foil rate.
