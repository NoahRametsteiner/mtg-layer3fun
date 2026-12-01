"""SQLite storage shared by authentication, catalog lookups and orders."""

import json  # Store card snapshots as ordinary, human-readable JSON.
import os  # Read the database location from the deployment environment.
import sqlite3  # Use Python's built-in transactional database.
from contextlib import contextmanager  # Close each connection after its request.
from pathlib import Path  # Resolve packaged files independently of the working directory.

from .pricing import legacy_card_total  # Backfill receipts with the agreed original rates.

ROOT = Path(__file__).resolve().parent.parent  # Locate the project and its built frontend.


@contextmanager
def database():
    path = Path(os.getenv("DB_PATH", "data/workshop.sqlite3"))  # Keep state on the mounted volume.
    path.parent.mkdir(parents=True, exist_ok=True)  # Create the data directory on first start.
    db = sqlite3.connect(path, timeout=15)  # Give short concurrent writes time to finish.
    db.row_factory = sqlite3.Row  # Let callers access columns by their names.
    try:
        with db:  # Commit a successful operation or roll it back on failure.
            yield db  # Hand the connection to the request or background worker.
    finally:
        db.close()  # Release file handles and locks immediately.


def initialize():
    with database() as db:  # Perform all first-run work against the configured volume.
        db.execute("PRAGMA journal_mode=WAL")  # Allow readers during a write.
        db.executescript("""
            -- Remember only a keyed digest of the current code for an address.
            CREATE TABLE IF NOT EXISTS codes(email TEXT PRIMARY KEY, digest TEXT, expires INTEGER, attempts INTEGER);
            -- Count email requests by address and client over a rolling hour.
            CREATE TABLE IF NOT EXISTS sends(email TEXT, ip TEXT, created INTEGER);
            -- Keep only hashes of browser session tokens.
            CREATE TABLE IF NOT EXISTS sessions(digest TEXT PRIMARY KEY, email TEXT, expires INTEGER);
            -- Isolate administrator sessions from customer email sessions.
            CREATE TABLE IF NOT EXISTS admin_sessions(digest TEXT PRIMARY KEY, expires INTEGER NOT NULL);
            -- Keep separate bounded request windows for costly operations and authentication.
            CREATE TABLE IF NOT EXISTS request_limits(ip TEXT, action TEXT, used INTEGER, expires INTEGER, PRIMARY KEY(ip,action));
            CREATE INDEX IF NOT EXISTS request_limits_expiry ON request_limits(expires);
            -- Cache trusted Scryfall data for checkout and exact printing identification.
            CREATE TABLE IF NOT EXISTS cards(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            -- Store the order and its pending email together. A request key prevents duplicate checkout.
            CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, email TEXT, request_key TEXT, created INTEGER,
                items TEXT, total_cents INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'Received', notified INTEGER DEFAULT 0, retry_after INTEGER DEFAULT 0, UNIQUE(email, request_key));
            CREATE INDEX IF NOT EXISTS orders_email_created ON orders(email,created);
            -- Pending status emails. The increasing ID also supplies a stable Message-ID across retries.
            CREATE TABLE IF NOT EXISTS status_mail (
                id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT NOT NULL,
                previous TEXT NOT NULL, status TEXT NOT NULL, changed_at INTEGER NOT NULL,
                retry_after INTEGER NOT NULL DEFAULT 0
            );
            -- Find the earliest unsent update for each order.
            CREATE INDEX IF NOT EXISTS status_mail_order ON status_mail(order_id, id);
        """)
        db.execute("BEGIN IMMEDIATE")  # Migrate the schema and all legacy receipts together.
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='verified_users' AND type='table'").fetchone():
            db.execute("CREATE TABLE verified_users(email TEXT PRIMARY KEY NOT NULL)")  # One row per verified address.
            db.execute("""
                INSERT INTO verified_users(email)
                SELECT email FROM sessions UNION SELECT email FROM orders
            """)  # Only these two historical sources prove that the email code was verified.
        columns = {
            row["name"] for row in db.execute("PRAGMA table_info(orders)")
        }  # Identify the original schema.
        if "sheet_charges" not in columns:
            db.execute("ALTER TABLE orders ADD COLUMN sheet_charges TEXT")  # NULL identifies historical per-card receipts.
        if "status" not in columns:
            db.execute(
                "ALTER TABLE orders ADD COLUMN status TEXT NOT NULL DEFAULT 'Received'"
            )  # Existing receipts begin at Received.
        if "total_cents" not in columns:  # Run exactly once for a database from the unpriced release.
            db.execute(
                "ALTER TABLE orders ADD COLUMN total_cents INTEGER"
            )  # Retain orders, sessions and email state.
            for row in db.execute("SELECT id, items FROM orders ORDER BY rowid"):
                items = json.loads(row["items"])  # Load the original printings and quantities.
                total = legacy_card_total(items)  # Always use 40/50/50, regardless of current settings.
                db.execute(
                    "UPDATE orders SET items=?, total_cents=? WHERE id=?",
                    (json.dumps(items), total, row["id"]),
                )  # Freeze the receipt without requeuing mail.
        featured = json.loads((ROOT / "backend/featured.json").read_text())  # Load the starter printings.
        save_cards(db, featured)  # Recognize these printings even before the first live search.


def unpack_receipt(row):
    receipt = dict(row)  # Keep both the buyer and owner views on the same saved receipt.
    receipt["items"] = json.loads(row["items"])
    if row["sheet_charges"] is not None:  # Older receipts keep their per-card line prices.
        receipt["sheet_charges"] = json.loads(row["sheet_charges"])
    return receipt


def save_cards(db, cards):
    db.executemany(
        "INSERT OR REPLACE INTO cards VALUES (?, ?)",  # Refresh trusted catalog snapshots.
        [(card["id"], json.dumps(card)) for card in cards],
    )  # Store one record per printing.
