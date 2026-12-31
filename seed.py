"""Fictional development sample data for Cue Master Snooker Academy.

All names and phone numbers below are invented for local testing only.
Never use real customer details here. Run: python seed.py
Remove with: python setup_db.py --clear-demo
"""

import hashlib
import secrets
from datetime import date, datetime, timedelta

from config import Config
from db import connect

DEMO_TAG = "[DEMO]"


def _owner_id(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM admin ORDER BY id ASC LIMIT 1")
        row = cur.fetchone()
    return row["id"] if row else None


def _upsert_customer(cur, name, mobile, consent=1):
    cur.execute("SELECT id FROM customers WHERE mobile = %s", (mobile,))
    row = cur.fetchone()
    if row:
        return row["id"]
    cur.execute(
        """INSERT INTO customers (full_name, mobile, whatsapp_consent, consent_at)
           VALUES (%s, %s, %s, %s)""",
        (f"{name} {DEMO_TAG}", mobile, consent, datetime.now() if consent else None),
    )
    return cur.lastrowid


def _insert_booking(cur, owner_id, customer_id, bdate, hours, player_names, source="walkin", paid=False):
    start_hour, end_hour = hours[0], hours[-1] + 1
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    amount = len(hours) * Config.HOURLY_RATE_INR
    ref = "CMS-" + bdate.strftime("%Y%m%d") + "-" + secrets.token_hex(3).upper()
    cur.execute(
        """INSERT INTO bookings
           (booking_ref, customer_id, booking_date, start_hour, end_hour,
            duration_hours, total_amount, status, source, cancel_token_hash,
            notes, created_by)
           VALUES (%s, %s, %s, %s, %s, %s, %s, 'CONFIRMED', %s, %s, %s, %s)""",
        (ref, customer_id, bdate, start_hour, end_hour, len(hours), amount,
         source, token_hash, f"{DEMO_TAG} fictional sample booking", owner_id),
    )
    booking_id = cur.lastrowid
    for hour in hours:
        cur.execute(
            "INSERT INTO booking_slots (booking_id, booking_date, hour) VALUES (%s, %s, %s)",
            (booking_id, bdate, hour),
        )
    for idx, pname in enumerate(player_names, start=1):
        cur.execute(
            "INSERT INTO players (booking_id, player_order, player_name) VALUES (%s, %s, %s)",
            (booking_id, idx, pname),
        )
    cur.execute(
        """INSERT INTO payments (booking_id, amount, status, method, paid_at, recorded_by)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (booking_id, amount, "PAID" if paid else "UNPAID",
         "UPI" if paid else None, datetime.now() if paid else None,
         owner_id if paid else None),
    )
    return booking_id


def seed_demo_data():
    conn = connect()
    try:
        owner_id = _owner_id(conn)
        today = date.today()
        tomorrow = today + timedelta(days=1)
        day_after = today + timedelta(days=2)

        with conn.cursor() as cur:
            # Avoid double-seeding
            cur.execute("SELECT COUNT(*) AS n FROM bookings WHERE notes LIKE %s", (f"%{DEMO_TAG}%",))
            if cur.fetchone()["n"] > 0:
                print("Fictional sample data already exists; skipping.")
                return

            c1 = _upsert_customer(cur, "Aarav Mehta", "919000010001")
            c2 = _upsert_customer(cur, "Rohan Verma", "919000010002")
            c3 = _upsert_customer(cur, "Neha Kapoor", "919000010003")
            c4 = _upsert_customer(cur, "Vikram Rao", "919000010004")

            _insert_booking(cur, owner_id, c1, today, [12, 13],
                            ["Aarav Mehta (DEMO)", "Kabir Shah (DEMO)"], paid=True)
            _insert_booking(cur, owner_id, c2, today, [17, 18, 19],
                            ["Rohan Verma (DEMO)", "Simran Gill (DEMO)", "Dev Patel (DEMO)"], paid=False)
            _insert_booking(cur, owner_id, c3, tomorrow, [10, 11],
                            ["Neha Kapoor (DEMO)", "Ananya Iyer (DEMO)"], source="online", paid=False)
            _insert_booking(cur, owner_id, c4, day_after, [20],
                            ["Vikram Rao (DEMO)"], source="online", paid=False)

            cur.execute(
                """INSERT IGNORE INTO blocked_slots (booking_date, hour, reason, created_by)
                   VALUES (%s, %s, %s, %s)""",
                (today, 15, f"{DEMO_TAG} Table maintenance", owner_id),
            )
            cur.execute(
                """INSERT IGNORE INTO slot_reminders
                   (booking_date, hour, customer_name, mobile, whatsapp_consent, status)
                   VALUES (%s, %s, %s, %s, 1, 'PENDING')""",
                (today, 12, "Imran Khan (DEMO)", "919000010005"),
            )
        conn.commit()
        print("Inserted fictional development sample data.")
    finally:
        conn.close()


def clear_demo_data():
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM bookings WHERE notes LIKE %s", (f"%{DEMO_TAG}%",))
            ids = [r["id"] for r in cur.fetchall()]
            if ids:
                placeholders = ",".join(["%s"] * len(ids))
                cur.execute(f"DELETE FROM notification_logs WHERE booking_id IN ({placeholders})", ids)
                cur.execute(f"DELETE FROM bookings WHERE id IN ({placeholders})", ids)
            cur.execute("DELETE FROM slot_reminders WHERE customer_name LIKE %s", (f"%{DEMO_TAG}%",))
            cur.execute("DELETE FROM blocked_slots WHERE reason LIKE %s", (f"%{DEMO_TAG}%",))
            cur.execute("DELETE FROM customers WHERE full_name LIKE %s", (f"%{DEMO_TAG}%",))
        conn.commit()
        print("Removed all fictional sample data.")
    finally:
        conn.close()


if __name__ == "__main__":
    seed_demo_data()
