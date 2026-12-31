"""Integration tests for public pages, booking transactions, reminders & cancellation.

Run against a MySQL test database (never point these at live customer data):
    set DB_PORT=3307 & set DB_USER=root & set DB_PASSWORD=
    python -m unittest discover -s tests -v
"""

import os
import re
import unittest
from datetime import date, timedelta

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-unit-tests")

from app import create_app
from db import connect, query_one
from security import hash_password


class PublicBookingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests import require_test_db

        require_test_db()
        cls.app = create_app()
        cls.app.config["TESTING"] = True
        cls.day = date.today() + timedelta(days=45)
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
        match = re.search(r'name="csrf-token" content="([^"]+)"', html)
        self.csrf = match.group(1) if match else ""
        self._cleanup_day()

    def tearDown(self):
        self._cleanup_day()

    def _cleanup_day(self):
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

    def _book(self, hours=(10, 11), name="Aarav Mehta", mobile="9988776655", consent=True):
        return self.client.post("/booking/confirm", data={
            "csrf_token": self.csrf,
            "booking_date": self.day.isoformat(),
            "hours": [str(h) for h in hours],
            "full_name": name,
            "mobile": mobile,
            "player_names": [name, "Rohan Verma"],
            "whatsapp_consent": "1" if consent else "",
        })

    def test_homepage_and_booking_page(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        for text in ["Cue Master", "Book Your Table", "Owner Login", "₹300", "10:00 AM - 10:00 PM"]:
            self.assertIn(text, html)
        r = self.client.get("/booking")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Select a Date", r.get_data(as_text=True))

    def test_csrf_protection(self):
        r = self.client.post("/api/reminders", json={"date": self.day.isoformat(), "hour": 10})
        self.assertEqual(r.status_code, 400)

    def test_12_slots_and_booking_lifecycle(self):
        status = self.client.get(f"/api/slots?date={self.day.isoformat()}").get_json()
        self.assertEqual(status["total"], 12)
        self.assertEqual(status["available"], 12)

        r = self._book()
        self.assertEqual(r.status_code, 302)
        self.assertIn("/booking/confirmed/", r.location)

        status = self.client.get(f"/api/slots?date={self.day.isoformat()}").get_json()
        self.assertEqual(status["available"], 10)
        self.assertEqual(status["booked"], 2)
        states = {s["hour"]: s["state"] for s in status["slots"]}
        self.assertEqual(states[10], "BOOKED")
        self.assertEqual(states[11], "BOOKED")
        self.assertEqual(states[12], "AVAILABLE")

        # Extract private token from confirmation URL
        confirm_html = self.client.get(r.location).get_data(as_text=True)
        self.assertIn("Your Table is", confirm_html)
        cancel_match = re.search(r"/cancel/(CMS-[A-Z0-9-]+)/([A-Za-z0-9_\-]+)", confirm_html)
        self.assertIsNotNone(cancel_match)
        ref, token = cancel_match.group(1), cancel_match.group(2)

        # Overlapping slot must be rejected
        dup = self._book(hours=(11, 12), name="Neha Kapoor", mobile="9876543210")
        self.assertEqual(dup.status_code, 409)
        self.assertIn("booked", dup.get_data(as_text=True).lower())

        # WhatsApp is kept aside/disabled by default: no reminder endpoint or messages
        r2 = self._book(hours=(12,), name="Vikram Rao", mobile="9123456789")
        self.assertEqual(r2.status_code, 302)
        rem = self.client.post("/api/reminders", headers={"X-CSRFToken": self.csrf}, json={
            "date": self.day.isoformat(), "hour": 12, "name": "Imran Khan",
            "mobile": "9000011111", "whatsapp_consent": True,
        })
        self.assertEqual(rem.status_code, 409)
        confirm2 = self.client.get(r2.location).get_data(as_text=True)
        self.assertNotIn("whatsapp", confirm2.lower())

        # Cancel the 12:00 booking -> slot released
        cancel2 = re.search(r"/cancel/(CMS-[A-Z0-9-]+)/([A-Za-z0-9_\-]+)", confirm2)
        ref2, token2 = cancel2.group(1), cancel2.group(2)
        cr = self.client.get(f"/cancel/{ref2}/{token2}")
        self.assertEqual(cr.status_code, 200)
        cr_post = self.client.post(f"/cancel/{ref2}/{token2}", data={"csrf_token": self.csrf})
        self.assertEqual(cr_post.status_code, 200)
        self.assertIn("Booking", cr_post.get_data(as_text=True))
        self.assertIn("Cancelled", cr_post.get_data(as_text=True))

        status = self.client.get(f"/api/slots?date={self.day.isoformat()}").get_json()
        self.assertEqual([s["state"] for s in status["slots"] if s["hour"] == 12], ["AVAILABLE"])

        conn = connect()
        try:
            row = query_one("SELECT COUNT(*) AS n FROM notification_logs WHERE status = 'SIMULATED'", db=conn)
            self.assertEqual(row["n"], 0)
        finally:
            conn.close()

        # Wrong token cannot cancel
        bad = self.client.post(f"/cancel/{ref}/wrong-token", data={"csrf_token": self.csrf})
        self.assertEqual(bad.status_code, 404)

        # Valid cancellation works
        ok = self.client.post(f"/cancel/{ref}/{token}", data={"csrf_token": self.csrf})
        self.assertEqual(ok.status_code, 200)

    def test_booking_with_players_only_no_mobile(self):
        page = self.client.get("/booking").get_data(as_text=True)
        self.assertLess(page.find('id="numPlayers"'), page.find('id="playerInputs"'))
        self.assertNotIn('id="mobile"', page)
        self.assertNotIn('id="fullName"', page)
        r = self.client.post("/booking/confirm", data={
            "csrf_token": self.csrf,
            "booking_date": self.day.isoformat(),
            "hours": ["20"],
            "player_names": ["Aarav Mehta", "Rohan Verma", "Neha Kapoor"],
        })
        self.assertEqual(r.status_code, 302)
        conn = connect()
        try:
            b = query_one(
                """SELECT b.*, c.full_name, c.mobile FROM bookings b
                   JOIN customers c ON c.id = b.customer_id WHERE b.booking_date = %s""",
                (self.day,), db=conn,
            )
            self.assertEqual(b["full_name"], "Aarav Mehta")
            self.assertTrue(b["mobile"].startswith("NA-"))
        finally:
            conn.close()

    def test_whatsapp_workflow_when_reenabled(self):
        self.app.config["WHATSAPP_ENABLED"] = True
        try:
            r = self._book(hours=(19,), name="Rohan Verma", mobile="9111111222")
            self.assertEqual(r.status_code, 302)
            rem = self.client.post("/api/reminders", headers={"X-CSRFToken": self.csrf}, json={
                "date": self.day.isoformat(), "hour": 19, "name": "Imran Khan",
                "mobile": "9000011111", "whatsapp_consent": True,
            })
            self.assertEqual(rem.status_code, 201)
            confirm = self.client.get(r.location).get_data(as_text=True)
            ref, token = re.search(r"/cancel/(CMS-[A-Z0-9-]+)/([A-Za-z0-9_\-]+)", confirm).groups()
            cancelled = self.client.post(f"/cancel/{ref}/{token}", data={"csrf_token": self.csrf})
            self.assertEqual(cancelled.status_code, 200)
            conn = connect()
            try:
                n = query_one("SELECT COUNT(*) AS n FROM notification_logs WHERE status = 'SIMULATED'", db=conn)["n"]
                self.assertGreaterEqual(n, 2)  # owner alert + slot-available reminder
                rm = query_one("SELECT status FROM slot_reminders WHERE booking_date = %s AND hour = 19", (self.day,), db=conn)
                self.assertEqual(rm["status"], "NOTIFIED")
            finally:
                conn.close()
        finally:
            self.app.config["WHATSAPP_ENABLED"] = False

    def test_expired_today_slots_cannot_be_booked(self):
        from datetime import datetime
        from unittest.mock import patch

        fixed_now = date.today().replace(year=date.today().year)  # today
        fake_time = datetime.combine(fixed_now, datetime.min.time()).replace(hour=17, minute=0)
        with patch("services.slots.club_now", return_value=fake_time), \
             patch("services.bookings.club_today", return_value=fixed_now):
            status = self.client.get(f"/api/slots?date={fixed_now.isoformat()}").get_json()
            states = {s["hour"]: s["state"] for s in status["slots"]}
            for h in range(10, 18):  # 10 AM through 5 PM have passed at 17:00
                self.assertEqual(states[h], "EXPIRED", f"hour {h}")
            for h in range(18, 22):
                self.assertIn(states[h], ("AVAILABLE", "BOOKED"))

            # Server-side rejection of a passed slot
            resp = self.client.post("/booking/confirm", data={
                "csrf_token": self.csrf,
                "booking_date": fixed_now.isoformat(),
                "hours": ["15"],
                "full_name": "Late Player",
                "mobile": "9000099999",
                "player_names": ["Late Player"],
                "whatsapp_consent": "1",
            })
            self.assertEqual(resp.status_code, 400)
            self.assertIn("already passed", resp.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
