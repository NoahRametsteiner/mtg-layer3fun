"""SQLite storage shared by authentication, catalog lookups and orders."""

import json  # Store card snapshots as ordinary, human-readable JSON.
import os  # Read the database location from the deployment environment.
import sqlite3  # Use Python's built-in transactional database.
from contextlib import contextmanager  # Close each connection after its request.
from pathlib import Path  # Resolve packaged files independently of the working directory.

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
            -- Cache trusted Scryfall data for checkout and exact printing identification.
            CREATE TABLE IF NOT EXISTS cards(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            -- Store the order and its pending email together. A request key prevents duplicate checkout.
            CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, email TEXT, request_key TEXT, created INTEGER,
                items TEXT, notified INTEGER DEFAULT 0, retry_after INTEGER DEFAULT 0, UNIQUE(email, request_key));
        """)
        featured = json.loads((ROOT / "backend/featured.json").read_text())  # Load the starter printings.
        save_cards(db, featured)  # Recognize these printings even before the first live search.


def save_cards(db, cards):
    db.executemany(
        "INSERT OR REPLACE INTO cards VALUES (?, ?)",  # Refresh trusted catalog snapshots.
        [(card["id"], json.dumps(card)) for card in cards],
    )  # Store one record per printing.
