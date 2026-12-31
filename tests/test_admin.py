"""Integration tests for owner authentication, dashboard, slot blocking, payments & reports."""

import io
import os
import re
import unittest
from datetime import date, timedelta

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-unit-tests")

from app import create_app
from db import connect, query_one
from security import hash_password


class AdminDashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests import require_test_db

        require_test_db()
        cls.app = create_app()
        cls.app.config["TESTING"] = True
        cls.day = date.today() + timedelta(days=60)
        conn = connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """INSERT IGNORE INTO admin (id, username, full_name, password_hash, role, is_active)
                       VALUES (1, 'test_owner', 'Test Owner', %s, 'owner', 1)""",
                    (hash_password("TestOwnerPass123!"),),
                )
            conn.commit()
        finally:
            conn.close()

    def setUp(self):
        self.client = self.app.test_client()
        html = self.client.get("/").get_data(as_text=True)
        self.csrf = re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)
        self._cleanup()

    def tearDown(self):
        self._cleanup()

    def _cleanup(self):
        conn = connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM bookings WHERE booking_date = %s", (self.day,))
                ids = [r["id"] for r in cur.fetchall()]
                if ids:
                    ph = ",".join(["%s"] * len(ids))
                    cur.execute(f"DELETE FROM notification_logs WHERE booking_id IN ({ph})", ids)
                    cur.execute(f"DELETE FROM bookings WHERE id IN ({ph})", ids)
                cur.execute("DELETE FROM slot_reminders WHERE booking_date = %s", (self.day,))
                cur.execute("DELETE FROM blocked_slots WHERE booking_date = %s", (self.day,))
            conn.commit()
        finally:
            conn.close()

    def _login(self):
        r = self.client.post("/owner/login", data={
            "csrf_token": self.csrf, "username": "test_owner", "password": "TestOwnerPass123!"
        })
        # Login rotates the session; fetch the new CSRF token.
        html = self.client.get("/owner/dashboard").get_data(as_text=True)
        self.csrf = re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)
        return r

    def test_auth_required_and_login(self):
        for path in ["/owner/dashboard", "/owner/bookings", "/owner/slots", "/owner/payments",
                     "/owner/reports", "/owner/reminders", "/owner/settings"]:
            r = self.client.get(path)
            self.assertEqual(r.status_code, 302)
            self.assertIn("/owner/login", r.location)

        bad = self.client.post("/owner/login", data={
            "csrf_token": self.csrf, "username": "test_owner", "password": "wrong"
        })
        self.assertEqual(bad.status_code, 401)
        self.assertIn("Invalid username or password", bad.get_data(as_text=True))

        ok = self._login()
        self.assertEqual(ok.status_code, 302)
        self.assertIn("/owner/dashboard", ok.location)

    def test_all_dashboard_pages_render(self):
        self._login()
        pages = ["/owner/dashboard", "/owner/bookings", "/owner/bookings/new",
                 "/owner/slots", "/owner/payments", "/owner/reports?period=day",
                 "/owner/reports?period=week", "/owner/reports?period=month",
                 "/owner/reminders", "/owner/settings"]
        for path in pages:
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200, f"Failed {path}: {r.status_code}")
            self.assertIn("Cue Master", r.get_data(as_text=True))

    def test_manual_booking_edit_payment_and_cancel(self):
        self._login()
        r = self.client.post("/owner/bookings/new", data={
            "csrf_token": self.csrf, "booking_date": self.day.isoformat(),
            "hours": ["14", "15"], "full_name": "Walkin Guest",
            "mobile": "9444455555", "player_names": ["Walkin Guest", "Friend One"],
            "notes": "Walk-in paid later",
        })
        self.assertEqual(r.status_code, 302)
        conn = connect()
        try:
            row = query_one("SELECT * FROM bookings WHERE booking_date = %s", (self.day,), db=conn)
            self.assertIsNotNone(row)
            self.assertEqual(row["source"], "walkin")
            self.assertEqual(row["total_amount"], 600)
            bid = row["id"]
        finally:
            conn.close()

        # Edit booking
        er = self.client.post(f"/owner/bookings/{bid}/edit", data={
            "csrf_token": self.csrf, "booking_date": self.day.isoformat(),
            "hours": ["14", "15", "16"], "full_name": "Walkin Guest Edited",
            "mobile": "9444455555", "player_names": ["Walkin Guest Edited", "Friend One", "Friend Two"],
        })
        self.assertEqual(er.status_code, 302)

        # Mark payment PAID
        pr = self.client.post(f"/owner/bookings/{bid}/payment", data={
            "csrf_token": self.csrf, "status": "PAID", "method": "CASH"
        })
        self.assertEqual(pr.status_code, 302)
        conn = connect()
        try:
            pay = query_one("SELECT * FROM payments WHERE booking_id = %s", (bid,), db=conn)
            self.assertEqual(pay["status"], "PAID")
            self.assertEqual(pay["method"], "CASH")
            self.assertIsNotNone(pay["paid_at"])
            b = query_one("SELECT total_amount, duration_hours FROM bookings WHERE id = %s", (bid,), db=conn)
            self.assertEqual(b["total_amount"], 900)
            self.assertEqual(b["duration_hours"], 3)
        finally:
            conn.close()

        # Owner cancel releases slots
        cr = self.client.post(f"/owner/bookings/{bid}/cancel", data={"csrf_token": self.csrf})
        self.assertEqual(cr.status_code, 302)
        status = self.client.get(f"/api/slots?date={self.day.isoformat()}").get_json()
        self.assertEqual(status["available"], 12)

    def test_slot_blocking_and_day_closure(self):
        self._login()
        r = self.client.post("/owner/slots/block", data={
            "csrf_token": self.csrf, "date": self.day.isoformat(), "hour": "10", "reason": "Maintenance"
        })
        self.assertEqual(r.status_code, 302)
        status = self.client.get(f"/api/slots?date={self.day.isoformat()}").get_json()
        self.assertEqual(status["slots"][0]["state"], "BLOCKED")

        # Public cannot book blocked slot
        denied = self.client.post("/booking/confirm", data={
            "csrf_token": self.csrf, "booking_date": self.day.isoformat(), "hours": ["10"],
            "full_name": "Blocked Attempt", "mobile": "9888877777", "player_names": ["Blocked Attempt"]
        })
        self.assertEqual(denied.status_code, 409)

        # Unblock
        self.client.post("/owner/slots/unblock", data={
            "csrf_token": self.csrf, "date": self.day.isoformat(), "hour": "10"
        })
        status = self.client.get(f"/api/slots?date={self.day.isoformat()}").get_json()
        self.assertEqual(status["slots"][0]["state"], "AVAILABLE")

        # Full-day closure
        self.client.post("/owner/slots/block", data={
            "csrf_token": self.csrf, "date": self.day.isoformat(), "hour": "ALL", "reason": "Private event"
        })
        status = self.client.get(f"/api/slots?date={self.day.isoformat()}").get_json()
        self.assertTrue(status["closed"])
        self.assertEqual(status["available"], 0)
        self.client.post("/owner/slots/unblock", data={
            "csrf_token": self.csrf, "date": self.day.isoformat(), "hour": "ALL"
        })
        status = self.client.get(f"/api/slots?date={self.day.isoformat()}").get_json()
        self.assertFalse(status["closed"])
        self.assertEqual(status["available"], 12)

    def test_reports_exports_and_backup(self):
        self._login()
        xlsx = self.client.get(f"/owner/reports/export/excel?period=month&ref={self.day.isoformat()}")
        self.assertEqual(xlsx.status_code, 200)
        self.assertIn("spreadsheetml", xlsx.mimetype)
        self.assertGreater(len(xlsx.data), 1000)
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(xlsx.data))
        self.assertIn("Bookings", wb.sheetnames)
        self.assertIn("Summary", wb.sheetnames)

        pdf = self.client.get(f"/owner/reports/export/pdf?period=month&ref={self.day.isoformat()}")
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf.mimetype, "application/pdf")
        self.assertTrue(pdf.data.startswith(b"%PDF"))

        backup = self.client.get("/owner/backup")
        self.assertEqual(backup.status_code, 200)
        self.assertIn(b"CREATE TABLE", backup.data)
        self.assertIn(b"booking_slots", backup.data)

    def test_csrf_on_admin_post(self):
        no_token = self.client.post("/owner/login", data={"username": "x", "password": "y"})
        self.assertEqual(no_token.status_code, 400)


if __name__ == "__main__":
    unittest.main()
