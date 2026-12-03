import re
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import unquote

from werkzeug.security import generate_password_hash

import app as quotetrack

SCHEMA = Path(__file__).resolve().parents[1] / "schema.sql"


class PrintAndSendTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        override = patch.object(quotetrack, "DATABASE", Path(directory.name) / "quotetrack.db")
        override.start()
        self.addCleanup(override.stop)
        with closing(quotetrack.get_db()) as conn, conn:
            conn.executescript(SCHEMA.read_text())
            conn.execute(
                "INSERT INTO owners (username, password_hash) VALUES (?, ?)",
                ("owner", generate_password_hash("correct-password")),
            )
        self.client = quotetrack.app.test_client()
        self.client.post("/request", data={
            "name": "Jordan Lee", "email": "jordan@example.test", "phone": "313-555-0142",
            "service_type": "Cleaning", "description": "Deep clean before move-out.",
        })
        self.client.post("/login", data={"username": "owner", "password": "correct-password"})
        page = self.client.get("/requests/1").get_data(as_text=True)
        self.token = re.search(r'name="csrf_token" value="([^"]+)"', page)[1]

    def save_estimate(self):
        self.client.post("/requests/1/estimate", data={
            "csrf_token": self.token,
            "item": ["Deep clean, per room", "Window washing"],
            "quantity": ["3", "4"],
            "unit_price": ["40", "12.50"],
        })

    def print_page(self):
        return self.client.get("/requests/1/estimate/print")

    def test_print_page_shows_customer_items_and_total(self):
        self.save_estimate()
        response = self.print_page()
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        for text in ("Jordan Lee", "jordan@example.test", "313-555-0142", "Deep clean before move-out.",
                     "Deep clean, per room", "$120.00", "$50.00", "$170.00", "Estimate"):
            self.assertIn(text, body)

    def test_print_page_has_print_button_hidden_when_printing(self):
        self.save_estimate()
        body = self.print_page().get_data(as_text=True)
        self.assertIn("window.print()", body)
        self.assertIn("@media print", body)

    def test_gmail_link_is_addressed_and_includes_the_estimate(self):
        self.save_estimate()
        body = self.print_page().get_data(as_text=True)
        self.assertNotIn("mailto:", body)
        link = re.search(r'href="(https://mail.google.com/[^"]+)"', body)[1].replace("&amp;", "&")
        self.assertIn("to=jordan%40example.test", link)
        decoded = unquote(link)
        self.assertIn("Your estimate from", decoded)
        self.assertIn("Deep clean, per room: 3 x $40.00 = $120.00", decoded)
        self.assertIn("Total: $170.00", decoded)

    def test_request_page_links_to_print_once_an_estimate_exists(self):
        self.assertNotIn("/estimate/print", self.client.get("/requests/1").get_data(as_text=True))
        self.save_estimate()
        self.assertIn('href="/requests/1/estimate/print"', self.client.get("/requests/1").get_data(as_text=True))

    def test_no_estimate_returns_404(self):
        self.assertEqual(self.print_page().status_code, 404)
        self.assertEqual(self.client.get("/requests/999/estimate/print").status_code, 404)

    def test_print_page_requires_login(self):
        self.save_estimate()
        response = quotetrack.app.test_client().get("/requests/1/estimate/print")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.location)

    def test_issued_date_is_converted_from_utc_to_local_time(self):
        self.assertEqual(
            quotetrack.local_date("2026-12-03 02:30:00"),
            quotetrack.datetime(2026, 12, 3, 2, 30, tzinfo=quotetrack.timezone.utc).astimezone().date().isoformat(),
        )

    def test_old_single_amount_estimate_still_prints(self):
        with closing(quotetrack.get_db()) as conn, conn:
            conn.execute("INSERT INTO estimates (request_id, amount_cents) VALUES (1, 15000)")
        body = self.print_page().get_data(as_text=True)
        self.assertIn("$150.00", body)
        self.assertIn("Estimated total for the job", body)


if __name__ == "__main__":
    unittest.main()
