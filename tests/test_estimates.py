import re
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from werkzeug.security import generate_password_hash

import app as quotetrack
from migrate_estimates import migrate

SCHEMA = Path(__file__).resolve().parents[1] / "schema.sql"


class EstimateWorkflowTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "quotetrack.db"
        override = patch.object(quotetrack, "DATABASE", self.database)
        override.start()
        self.addCleanup(override.stop)
        with closing(quotetrack.get_db()) as conn, conn:
            conn.executescript(SCHEMA.read_text())
            conn.execute(
                "INSERT INTO owners (username, password_hash) VALUES (?, ?)",
                ("demo-owner", generate_password_hash("synthetic-password")),
            )
        self.client = quotetrack.app.test_client()
        self.assertEqual(self.client.post("/request", data={
            "name": "Demo Customer", "email": "test@example.test",
            "service_type": "Cleaning", "description": "Clean the fictional meeting room.",
        }).status_code, 302)
        self.assertEqual(self.client.post("/login", data={
            "username": "demo-owner", "password": "synthetic-password",
        }).status_code, 302)
        page = self.client.get("/requests/1").get_data(as_text=True)
        self.token = re.search(r'name="csrf_token" value="([^"]+)"', page)[1]

    def save(self, amount, request_id=1):
        return self.client.post(f"/requests/{request_id}/estimate", data={
            "csrf_token": self.token, "estimate_amount": amount,
        })

    def test_create_and_update_estimate_persist_without_changing_status(self):
        self.assertEqual(self.save("125.50").status_code, 302)
        self.assertIn("$125.50", self.client.get("/requests/1").get_data(as_text=True))
        self.assertEqual(self.save("130.1").status_code, 302)
        self.assertIn("$130.10", self.client.get("/requests/1").get_data(as_text=True))
        with closing(quotetrack.get_db()) as conn:
            self.assertEqual(conn.execute("SELECT amount_cents FROM estimates").fetchone()[0], 13010)
            self.assertEqual(conn.execute("SELECT count(*) FROM estimates").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT status FROM requests").fetchone()[0], "New")

    def test_estimates_are_stored_per_request(self):
        self.client.post("/request", data={
            "name": "Second Demo", "email": "second@example.test",
            "service_type": "Cleaning", "description": "Clean the other fictional room.",
        })
        self.assertEqual(self.save("20", 2).status_code, 302)
        self.assertIn("No estimate yet", self.client.get("/requests/1").get_data(as_text=True))
        self.assertIn("$20.00", self.client.get("/requests/2").get_data(as_text=True))

    def test_invalid_input_does_not_overwrite_existing_quote(self):
        self.assertEqual(self.save("35.25").status_code, 302)
        for invalid in ("", "-10", "0", "1.234", "NaN", "1e4", "10000000", "1,25"):
            with self.subTest(invalid=invalid):
                res = self.save(invalid)
                self.assertEqual(res.status_code, 400)
                self.assertIn("Enter a positive USD amount", res.get_data(as_text=True))
        self.assertIn("$35.25", self.client.get("/requests/1").get_data(as_text=True))

    def test_anonymous_post_and_invalid_token_cannot_write(self):
        response = quotetrack.app.test_client().post("/requests/1/estimate", data={
            "estimate_amount": "12", "csrf_token": self.token,
        })
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.location)
        self.assertEqual(self.client.post("/requests/1/estimate", data={
            "estimate_amount": "12", "csrf_token": "☃",
        }).status_code, 400)
        self.assertIn("No estimate yet", self.client.get("/requests/1").get_data(as_text=True))

    def test_missing_request_returns_404(self):
        self.assertEqual(self.save("75", 999).status_code, 404)

    def test_migration_is_repeatable_and_preserves_existing_rows(self):
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute("DROP TABLE estimates")
            conn.execute("UPDATE requests SET follow_up_date = '2026-12-08' WHERE id = 1")
        migrate(self.database)
        self.assertEqual(self.save("21.25").status_code, 302)
        migrate(self.database)
        self.assertIn("$21.25", self.client.get("/requests/1").get_data(as_text=True))
        with closing(quotetrack.get_db()) as conn:
            self.assertEqual(conn.execute("SELECT follow_up_date FROM requests").fetchone()[0], "2026-12-08")
            self.assertEqual(conn.execute("SELECT count(*) FROM customers").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT count(*) FROM owners").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
