"""Add estimate storage to an existing QuoteTrack database without resetting it."""

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path


def migrate(database):
    database = Path(database).resolve().as_uri()
    with closing(sqlite3.connect(database + "?mode=rw", uri=True)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'requests'"
        ).fetchone():
            raise RuntimeError("This is not an initialized QuoteTrack database.")
        conn.execute("""
CREATE TABLE IF NOT EXISTS estimates (
    request_id INTEGER PRIMARY KEY REFERENCES requests(id) ON DELETE CASCADE,
    amount_cents INTEGER NOT NULL CHECK (amount_cents BETWEEN 1 AND 999999999),
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
        """)
        conn.execute("""CREATE TABLE IF NOT EXISTS estimate_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id INTEGER NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    item TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 9999),
    unit_price_cents INTEGER NOT NULL CHECK (unit_price_cents BETWEEN 1 AND 999999999)
);
        """)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", nargs="?", default="quotetrack.db")
    args = parser.parse_args()
    migrate(args.database)
    print("Estimate storage is ready. Existing requests were preserved.")
