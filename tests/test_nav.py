import re
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from werkzeug.security import generate_password_hash

import app as quotetrack

SCHEMA = Path(__file__).resolve().parents[1] / "schema.sql"


class OwnerNavTests(unittest.TestCase):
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
            "name": "Jordan Lee", "email": "jordan@example.test", "phone": "",
            "service_type": "Cleaning", "description": "Deep clean before move-out.",
        })
        self.client.post("/login", data={"username": "owner", "password": "correct-password"})
        page = self.client.get("/requests/1").get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page)[1]
        self.client.post("/requests/1/estimate", data={
            "csrf_token": token, "item": ["Labor"], "quantity": ["2"], "unit_price": ["50"],
        })

    def assert_has_nav(self, path):
        body = self.client.get(path).get_data(as_text=True)
        self.assertIn('class="owner-nav"', body)
        self.assertIn(">QuoteTrack</a>", body)
        self.assertIn("Signed in as owner", body)
        self.assertIn('action="/logout"', body)

    def test_dashboard_has_owner_nav(self):
        self.assert_has_nav("/dashboard")

    def test_request_page_has_owner_nav_with_logout(self):
        self.assert_has_nav("/requests/1")

    def test_print_page_has_owner_nav_hidden_when_printing(self):
        self.assert_has_nav("/requests/1/estimate/print")
        body = self.client.get("/requests/1/estimate/print").get_data(as_text=True)
        self.assertIn(".toolbar, .owner-nav { display: none; }", body)

    def test_customer_pages_have_no_owner_nav(self):
        self.client.post("/logout")
        for path in ("/request", "/login"):
            body = self.client.get(path).get_data(as_text=True)
            self.assertNotIn('class="owner-nav"', body)

    def test_logout_from_request_page_works(self):
        response = self.client.post("/logout")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", self.client.get("/requests/1").headers["Location"])


if __name__ == "__main__":
    unittest.main()
