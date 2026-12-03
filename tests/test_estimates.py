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
        self.add_request("Demo Customer", "test@example.test")
        self.assertEqual(self.client.post("/login", data={
            "username": "demo-owner", "password": "synthetic-password",
        }).status_code, 302)
        page = self.client.get("/requests/1").get_data(as_text=True)
        self.token = re.search(r'name="csrf_token" value="([^"]+)"', page)[1]

    def add_request(self, name, email):
        self.assertEqual(self.client.post("/request", data={
            "name": name, "email": email,
            "service_type": "Cleaning", "description": "Clean the fictional meeting room.",
        }).status_code, 302)

    def save(self, rows, request_id=1, token=None):
        data = {"csrf_token": self.token if token is None else token, "item": [], "quantity": [], "unit_price": []}
        for item, quantity, price in rows:
            data["item"].append(item)
            data["quantity"].append(quantity)
            data["unit_price"].append(price)
        return self.client.post(f"/requests/{request_id}/estimate", data=data)

    def page(self, request_id=1):
        return self.client.get(f"/requests/{request_id}").get_data(as_text=True)

    def stored(self, sql):
        with closing(quotetrack.get_db()) as conn:
            return conn.execute(sql).fetchall()

    def test_total_is_calculated_from_line_items(self):
        response = self.save([
            ("Deep clean, per room", "3", "40"),
            ("Window washing", "1", "25.50"),
            ("", "", ""),
        ])
        self.assertEqual(response.status_code, 302)
        page = self.page()
        self.assertIn("Deep clean, per room", page)
        self.assertIn("$120.00", page)
        self.assertIn("$25.50", page)
        self.assertIn("$145.50", page)
        self.assertEqual(self.stored("SELECT amount_cents FROM estimates")[0][0], 14550)
        self.assertEqual(len(self.stored("SELECT id FROM estimate_items")), 2)

    def test_saving_again_replaces_the_items(self):
        self.save([("Deep clean", "3", "40"), ("Windows", "1", "25")])
        self.save([("Deep clean", "2", "40")])
        self.assertEqual(
            [tuple(r) for r in self.stored("SELECT item, quantity, unit_price_cents FROM estimate_items")],
            [("Deep clean", 2, 4000)],
        )
        self.assertEqual(self.stored("SELECT amount_cents FROM estimates")[0][0], 8000)
        self.assertNotIn("Windows", self.page())

    def test_status_moves_to_estimate_sent_but_not_from_won_or_lost(self):
        self.save([("Deep clean", "1", "40")])
        self.assertEqual(self.stored("SELECT status FROM requests WHERE id = 1")[0][0], "Estimate Sent")
        with closing(quotetrack.get_db()) as conn, conn:
            conn.execute("UPDATE requests SET status = 'Won' WHERE id = 1")
        self.save([("Deep clean", "2", "40")])
        self.assertEqual(self.stored("SELECT status FROM requests WHERE id = 1")[0][0], "Won")

    def test_estimates_are_stored_per_request(self):
        self.add_request("Second Demo", "second@example.test")
        self.assertEqual(self.save([("Haul away", "1", "20")], 2).status_code, 302)
        self.assertIn("No estimate yet", self.page(1))
        self.assertIn("$20.00", self.page(2))

    def test_invalid_rows_are_rejected_and_keep_the_saved_estimate(self):
        self.save([("Deep clean", "1", "35.25")])
        bad_rows = {
            "missing name": ("", "1", "10"),
            "zero quantity": ("Item", "0", "10"),
            "decimal quantity": ("Item", "1.5", "10"),
            "negative price": ("Item", "1", "-10"),
            "three decimals": ("Item", "1", "1.234"),
            "text price": ("Item", "1", "NaN"),
            "missing price": ("Item", "2", ""),
        }
        for label, row in bad_rows.items():
            with self.subTest(label):
                response = self.save([row])
                self.assertEqual(response.status_code, 400)
                self.assertIn("Row 1:", response.get_data(as_text=True))
        self.assertIn("$35.25", self.page())

    def test_typed_values_stay_in_the_form_after_an_error(self):
        response = self.save([("Gutter cleaning", "2", "abc")])
        body = response.get_data(as_text=True)
        self.assertIn('value="Gutter cleaning"', body)
        self.assertIn('value="abc"', body)

    def test_all_blank_rows_are_rejected(self):
        response = self.save([("", "", ""), ("", "", "")])
        self.assertEqual(response.status_code, 400)
        self.assertIn("Add at least one item", response.get_data(as_text=True))

    def test_anonymous_post_and_invalid_token_cannot_write(self):
        response = quotetrack.app.test_client().post("/requests/1/estimate", data={
            "item": "Deep clean", "quantity": "1", "unit_price": "12", "csrf_token": self.token,
        })
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.location)
        self.assertEqual(self.save([("Deep clean", "1", "12")], token="☃").status_code, 400)
        self.assertIn("No estimate yet", self.page())

    def test_missing_request_returns_404(self):
        self.assertEqual(self.save([("Deep clean", "1", "75")], 999).status_code, 404)

    def test_old_single_amount_estimate_still_displays(self):
        with closing(quotetrack.get_db()) as conn, conn:
            conn.execute("INSERT INTO estimates (request_id, amount_cents) VALUES (1, 15000)")
        self.assertIn("$150.00 (no line items)", self.page())

    def test_migration_is_repeatable_and_preserves_existing_rows(self):
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute("DROP TABLE estimate_items")
            conn.execute("DROP TABLE estimates")
            conn.execute("UPDATE requests SET follow_up_date = '2026-12-08' WHERE id = 1")
        migrate(self.database)
        self.assertEqual(self.save([("Deep clean", "1", "21.25")]).status_code, 302)
        migrate(self.database)
        self.assertIn("$21.25", self.page())
        self.assertEqual(self.stored("SELECT follow_up_date FROM requests")[0][0], "2026-12-08")
        self.assertEqual(len(self.stored("SELECT id FROM customers")), 1)
        self.assertEqual(len(self.stored("SELECT id FROM owners")), 1)


if __name__ == "__main__":
    unittest.main()
