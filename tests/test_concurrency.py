"""Concurrent double-booking prevention test (real MySQL transactions)."""

import os
import threading
import unittest
from datetime import date, timedelta

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-unit-tests")

from app import create_app
from db import connect, query_all, query_one
from security import hash_password
from services.bookings import BookingError, create_booking


class ConcurrencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests import require_test_db

        require_test_db()
        cls.app = create_app()
        cls.app.config["TESTING"] = True
        cls.day = date.today() + timedelta(days=75)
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
            conn.commit()
        finally:
            conn.close()

    def test_simultaneous_bookings_same_slot(self):
        results = []
        barrier = threading.Barrier(4)

        def worker(i):
            with self.app.app_context():
                barrier.wait()
                try:
                    b = create_booking({
                        "booking_date": self.day.isoformat(),
                        "hours": [18],
                        "full_name": f"Concurrent Player {i}",
                        "mobile": f"970000000{i}",
                        "players": [f"Concurrent Player {i}"],
                    })
                    results.append(("success", b["booking_ref"]))
                except BookingError as exc:
                    results.append(("rejected", str(exc)))

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)

        successes = [r for r in results if r[0] == "success"]
        rejections = [r for r in results if r[0] == "rejected"]
        self.assertEqual(len(successes), 1, f"Expected exactly 1 winner, got {results}")
        self.assertEqual(len(rejections), 3)

        conn = connect()
        try:
            rows = query_all(
                """SELECT bs.* FROM booking_slots bs JOIN bookings b ON b.id = bs.booking_id
                   WHERE bs.booking_date = %s AND bs.hour = 18 AND b.status = 'CONFIRMED'""",
                (self.day,), db=conn,
            )
            self.assertEqual(len(rows), 1)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
