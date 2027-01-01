"""Transactional booking creation, modification and cancellation."""

import secrets
from datetime import datetime

from db import execute, query_all, query_one, transaction
from security import generate_cancel_token, normalize_mobile, valid_mobile, valid_name, verify_cancel_token
from services.slots import (
    ALL_HOURS, has_blocked_slots, has_booked_slots, is_expired, parse_selected_hours,
    slot_start_datetime,
)
from services.timeutil import club_now, club_today


class BookingError(Exception):
    """Validation / business-rule error safe to show to the user."""


class SlotUnavailableError(BookingError):
    pass


def _booking_ref(day) -> str:
    return "CMS-" + day.strftime("%Y%m%d") + "-" + secrets.token_hex(3).upper()


def _upsert_customer(conn, full_name: str, mobile: str, consent: bool) -> int:
    if not mobile:
        # No mobile collected: give each customer a unique internal key.
        mobile = "NA-" + secrets.token_hex(8)
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO customers (full_name, mobile, whatsapp_consent)
                   VALUES (%s, %s, 0)""",
                (full_name, mobile),
            )
            return cur.lastrowid
    with conn.cursor() as cur:
        cur.execute("SELECT id, full_name, whatsapp_consent FROM customers WHERE mobile = %s FOR UPDATE", (mobile,))
        row = cur.fetchone()
        if row:
            # Keep the most recent name; upgrade consent only when explicitly granted.
            new_consent = 1 if (consent or row["whatsapp_consent"]) else 0
            if full_name != row["full_name"] or new_consent != row["whatsapp_consent"]:
                cur.execute(
                    "UPDATE customers SET full_name = %s, whatsapp_consent = %s, consent_at = %s WHERE id = %s",
                    (full_name, new_consent, club_now() if new_consent and not row["whatsapp_consent"] else None, row["id"]),
                )
            return row["id"]
        try:
            cur.execute(
                """INSERT INTO customers (full_name, mobile, whatsapp_consent, consent_at)
                   VALUES (%s, %s, %s, %s)""",
                (full_name, mobile, 1 if consent else 0, club_now() if consent else None),
            )
            return cur.lastrowid
        except Exception as exc:
            if getattr(exc, "args", (None,))[0] != 1062:
                raise
            cur.execute("SELECT id FROM customers WHERE mobile = %s", (mobile,))
            return cur.fetchone()["id"]


def _validate_payload(data: dict, max_players: int = 7):
    full_name = (data.get("full_name") or "").strip()
    if not valid_name(full_name):
        raise BookingError("Please enter the main customer's full name (2–120 characters).")
    mobile_raw = (data.get("mobile") or "").strip()
    mobile = normalize_mobile(mobile_raw) if mobile_raw else ""
    if mobile_raw and not valid_mobile(mobile_raw):
        raise BookingError("Please enter a valid 10-digit mobile number.")
    players = [str(p).strip() for p in (data.get("players") or []) if str(p).strip()]
    if not 1 <= len(players) <= max_players:
        raise BookingError(f"Number of players must be between 1 and {max_players}.")
    for p in players:
        if not valid_name(p):
            raise BookingError(f"Invalid player name: '{p[:40]}'. Use letters, spaces, dots, hyphens or apostrophes.")
    raw_date = data.get("booking_date")
    if isinstance(raw_date, datetime):
        day = raw_date.date()
    elif hasattr(raw_date, "year"):
        day = raw_date
    else:
        try:
            day = datetime.strptime(str(raw_date), "%Y-%m-%d").date()
        except (ValueError, TypeError):
            raise BookingError("Please choose a valid booking date.")
    hours = parse_selected_hours(data.get("hours") or data.get("slots") or [])
    return {
        "full_name": full_name,
        "mobile": mobile,
        "players": players,
        "date": day,
        "hours": hours,
        "consent": bool(data.get("whatsapp_consent")),
        "notes": (data.get("notes") or "").strip()[:500] or None,
    }


def create_booking(data: dict, source: str = "online", admin_id=None, max_players: int = 7,
                   allow_past: bool = False) -> dict:
    """Create a booking atomically, preventing double-booking under concurrency."""
    payload = _validate_payload(data, max_players)
    day, hours = payload["date"], payload["hours"]
    today = club_today()

    if not allow_past:
        if day < today:
            raise BookingError("You cannot book a date in the past.")
        expired = [h for h in hours if is_expired(day, h)]
        if expired:
            raise BookingError("One or more selected time slots have already passed. Please choose an upcoming slot.")
    if day > today.replace(year=today.year + 1):
        raise BookingError("Bookings can be made up to one year in advance.")

    raw_token, token_hash = generate_cancel_token()
    with transaction(serialize=True) as conn:
        blocked = has_blocked_slots(conn, day, hours)
        if blocked:
            reason = blocked["reason"] or "This slot is blocked by the club"
            raise SlotUnavailableError(reason if blocked["hour"] is None else f"{reason} ({hours[0]}:00).")
        if has_booked_slots(conn, day, hours):
            raise SlotUnavailableError("One or more selected slots have just been booked. Please refresh availability.")

        customer_id = _upsert_customer(conn, payload["full_name"], payload["mobile"], payload["consent"])
        hours_count = len(hours)
        start_hour, end_hour = hours[0], hours[-1] + 1
        amount = hours_count * current_app_rate()
        ref = _booking_ref(day)

        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO bookings
                   (booking_ref, customer_id, booking_date, start_hour, end_hour,
                    duration_hours, total_amount, status, source, cancel_token_hash, notes, created_by)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, 'CONFIRMED', %s, %s, %s, %s)""",
                (ref, customer_id, day, start_hour, end_hour, hours_count, amount,
                 source, token_hash, payload["notes"], admin_id),
            )
            booking_id = cur.lastrowid
            for hour in hours:
                cur.execute(
                    "INSERT INTO booking_slots (booking_id, booking_date, hour) VALUES (%s, %s, %s)",
                    (booking_id, day, hour),
                )
            for order, name in enumerate(payload["players"], start=1):
                cur.execute(
                    "INSERT INTO players (booking_id, player_order, player_name) VALUES (%s, %s, %s)",
                    (booking_id, order, name),
                )
            cur.execute(
                "INSERT INTO payments (booking_id, amount, status) VALUES (%s, %s, 'UNPAID')",
                (booking_id, amount),
            )

    booking = get_booking_by_id(booking_id)
    booking["cancel_token"] = raw_token
    booking["whatsapp_consent"] = payload["consent"]
    try:
        from services import notifications

        notifications.notify_owner_booking(booking)
    except Exception:
        current_app.logger.exception("Owner WhatsApp notification failed.")
    try:
        from services import push as push_svc

        push_svc.notify_owner_booking(booking)
    except Exception:
        current_app.logger.exception("Owner push notification failed.")
    return booking


def current_app_rate() -> int:
    from flask import current_app

    return int(current_app.config["HOURLY_RATE_INR"]) if current_app else 300


def get_booking_by_id(booking_id: int, db=None) -> dict | None:
    row = query_one(
        """SELECT b.*, c.full_name, c.mobile, c.whatsapp_consent,
                  p.status AS payment_status, p.method AS payment_method,
                  p.paid_at, p.notes AS payment_notes
           FROM bookings b
           JOIN customers c ON c.id = b.customer_id
           LEFT JOIN payments p ON p.booking_id = b.id
           WHERE b.id = %s""",
        (booking_id,), db=db,
    )
    if not row:
        return None
    row["player_names"] = [
        r["player_name"] for r in query_all(
            "SELECT player_name FROM players WHERE booking_id = %s ORDER BY player_order", (booking_id,), db=db
        )
    ]
    return row


def get_booking_by_ref(ref: str, db=None) -> dict | None:
    row = query_one("SELECT id FROM bookings WHERE booking_ref = %s", (ref,), db=db)
    return get_booking_by_id(row["id"], db=db) if row else None


def can_cancel_booking(booking: dict, is_owner: bool = False) -> tuple[bool, str]:
    if booking["status"] == "CANCELLED":
        return False, "This booking has already been cancelled."
    if booking["status"] == "COMPLETED" and not is_owner:
        return False, "Completed bookings cannot be cancelled online."
    now = club_now()
    start = slot_start_datetime(booking["booking_date"], int(booking["start_hour"]))
    if now >= start and not is_owner:
        return False, "Bookings can only be cancelled before the reserved slot starts."
    return True, ""


def cancel_booking(booking_ref: str, raw_token: str = None, admin_id=None,
                   reason: str = "", is_owner: bool = False) -> dict:
    """Cancel a booking, release its slots, and trigger WhatsApp reminders."""
    with transaction(serialize=True) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM bookings WHERE booking_ref = %s FOR UPDATE", (booking_ref,))
            booking = cur.fetchone()
        if not booking:
            raise BookingError("Booking not found.")
        if not is_owner and not verify_cancel_token(raw_token or "", booking["cancel_token_hash"]):
            raise BookingError("Invalid cancellation link. Please use the private link from your confirmation.")
        full = get_booking_by_id(booking["id"], db=conn)
        allowed, message = can_cancel_booking(full, is_owner=is_owner)
        if not allowed:
            raise BookingError(message)
        released_hours = [r["hour"] for r in query_all(
            "SELECT hour FROM booking_slots WHERE booking_id = %s ORDER BY hour", (booking["id"],), db=conn
        )]
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE bookings SET status = 'CANCELLED', cancelled_at = %s,
                   cancellation_reason = %s WHERE id = %s""",
                (club_now(), (reason or "").strip()[:255] or None, booking["id"]),
            )
            cur.execute("DELETE FROM booking_slots WHERE booking_id = %s", (booking["id"],))
            hour_placeholders = ",".join(["%s"] * len(released_hours))
            cur.execute(
                f"DELETE FROM slot_reminders WHERE booking_date = %s AND hour IN ({hour_placeholders}) AND mobile = %s",
                (booking["booking_date"], *released_hours, full["mobile"]),
            )
    full["status"] = "CANCELLED"
    from services import notifications

    notifications.notify_cancellation(full)
    reminded = notifications.dispatch_slot_reminders(full["booking_date"], released_hours)
    full["reminders_sent"] = reminded
    try:
        from services import push as push_svc

        push_svc.notify_owner_cancellation(full)
    except Exception:
        current_app.logger.exception("Owner push cancellation notification failed.")
    return full


def update_booking(booking_id: int, data: dict, admin_id=None) -> dict:
    """Owner edit of an existing booking (including date/time, customer, players, notes)."""
    existing = get_booking_by_id(booking_id)
    if not existing:
        raise BookingError("Booking not found.")
    if existing["status"] == "CANCELLED":
        raise BookingError("Cancelled bookings cannot be edited. Create a new booking instead.")

    merged = {
        "full_name": data.get("full_name", existing["full_name"]),
        "mobile": data.get("mobile", existing["mobile"]),
        "players": data.get("players") or existing["player_names"],
        "booking_date": data.get("booking_date", existing["booking_date"].isoformat()
                                 if hasattr(existing["booking_date"], "isoformat") else str(existing["booking_date"])),
        "hours": data.get("hours") or list(range(int(existing["start_hour"]), int(existing["end_hour"]))),
        "whatsapp_consent": data.get("whatsapp_consent", bool(existing["whatsapp_consent"])),
        "notes": data.get("notes", existing.get("notes")),
    }
    payload = _validate_payload(merged, current_app_max_players())
    day, hours = payload["date"], payload["hours"]

    with transaction(serialize=True) as conn:
        if (day, hours[0], hours[-1] + 1) != (existing["booking_date"], int(existing["start_hour"]), int(existing["end_hour"])):
            expired = [h for h in hours if is_expired(day, h)]
            if expired:
                raise BookingError("Cannot move a booking to a time slot that has already passed.")
            blocked = has_blocked_slots(conn, day, hours)
            if blocked:
                raise SlotUnavailableError("The requested slot is blocked.")
            with conn.cursor() as cur:
                hour_placeholders = ",".join(["%s"] * len(hours))
                cur.execute(
                    f"""SELECT b.id FROM booking_slots bs JOIN bookings b ON b.id = bs.booking_id
                        WHERE bs.booking_date = %s AND bs.hour IN ({hour_placeholders}) AND b.id <> %s
                          AND b.status IN ('CONFIRMED', 'COMPLETED') LIMIT 1""",
                    (day, *hours, booking_id),
                )
                if cur.fetchone():
                    raise SlotUnavailableError("One or more requested slots are already booked.")

        customer_id = _upsert_customer(conn, payload["full_name"], payload["mobile"], payload["consent"])
        amount = len(hours) * current_app_rate()
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE bookings SET customer_id = %s, booking_date = %s, start_hour = %s,
                   end_hour = %s, duration_hours = %s, total_amount = %s, notes = %s
                   WHERE id = %s""",
                (customer_id, day, hours[0], hours[-1] + 1, len(hours), amount, payload["notes"], booking_id),
            )
            cur.execute("DELETE FROM booking_slots WHERE booking_id = %s", (booking_id,))
            for hour in hours:
                cur.execute(
                    "INSERT INTO booking_slots (booking_id, booking_date, hour) VALUES (%s, %s, %s)",
                    (booking_id, day, hour),
                )
            cur.execute("DELETE FROM players WHERE booking_id = %s", (booking_id,))
            for order, name in enumerate(payload["players"], start=1):
                cur.execute(
                    "INSERT INTO players (booking_id, player_order, player_name) VALUES (%s, %s, %s)",
                    (booking_id, order, name),
                )
            cur.execute("UPDATE payments SET amount = %s WHERE booking_id = %s", (amount, booking_id))
    updated = get_booking_by_id(booking_id)
    try:
        from services import push as push_svc

        push_svc.notify_owner_modification(updated)
    except Exception:
        current_app.logger.exception("Owner push modification notification failed.")
    return updated


def current_app_max_players() -> int:
    from flask import current_app

    return int(current_app.config["MAX_PLAYERS"]) if current_app else 7


def set_payment_status(booking_id: int, status: str, method: str = None,
                       notes: str = "", admin_id=None) -> dict:
    if status not in ("PAID", "UNPAID"):
        raise BookingError("Invalid payment status.")
    if method and method not in ("CASH", "UPI", "CARD", "OTHER"):
        raise BookingError("Invalid payment method.")
    with transaction(serialize=False) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, booking_ref FROM bookings WHERE id = %s", (booking_id,))
            if not cur.fetchone():
                raise BookingError("Booking not found.")
            cur.execute(
                """UPDATE payments
                   SET status = %s, method = %s, paid_at = %s, recorded_by = %s, notes = %s
                   WHERE booking_id = %s""",
                (status, method if status == "PAID" else None,
                 club_now() if status == "PAID" else None,
                 admin_id if status == "PAID" else None,
                 (notes or "").strip()[:255] or None,
                 booking_id),
            )
    return get_booking_by_id(booking_id)


def search_bookings(filters: dict, limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
    where, params = [], []
    if filters.get("date"):
        where.append("b.booking_date = %s")
        params.append(filters["date"])
    if filters.get("from_date"):
        where.append("b.booking_date >= %s")
        params.append(filters["from_date"])
    if filters.get("to_date"):
        where.append("b.booking_date <= %s")
        params.append(filters["to_date"])
    if filters.get("status") in ("CONFIRMED", "COMPLETED", "CANCELLED"):
        where.append("b.status = %s")
        params.append(filters["status"])
    if filters.get("payment_status") in ("PAID", "UNPAID"):
        where.append("p.status = %s")
        params.append(filters["payment_status"])
    search = (filters.get("q") or "").strip()
    if search:
        where.append("""(b.booking_ref LIKE %s OR c.full_name LIKE %s OR c.mobile LIKE %s
                         OR EXISTS (SELECT 1 FROM players pl WHERE pl.booking_id = b.id AND pl.player_name LIKE %s))""")
        like = f"%{search}%"
        params.extend([like, like, like, like])
    clause = " WHERE " + " AND ".join(where) if where else ""

    total = query_one(
        f"""SELECT COUNT(*) AS n FROM bookings b
            JOIN customers c ON c.id = b.customer_id
            LEFT JOIN payments p ON p.booking_id = b.id{clause}""",
        params,
    )["n"]
    rows = query_all(
        f"""SELECT b.*, c.full_name, c.mobile, c.whatsapp_consent,
                   p.status AS payment_status, p.method AS payment_method, p.paid_at
            FROM bookings b
            JOIN customers c ON c.id = b.customer_id
            LEFT JOIN payments p ON p.booking_id = b.id
            {clause}
            ORDER BY b.booking_date DESC, b.start_hour DESC, b.created_at DESC
            LIMIT %s OFFSET %s""",
        [*params, limit, offset],
    )
    ids = [r["id"] for r in rows]
    players_map = {}
    if ids:
        placeholders = ",".join(["%s"] * len(ids))
        for pr in query_all(
            f"SELECT booking_id, player_name FROM players WHERE booking_id IN ({placeholders}) ORDER BY player_order", ids
        ):
            players_map.setdefault(pr["booking_id"], []).append(pr["player_name"])
    for r in rows:
        r["player_names"] = players_map.get(r["id"], [])
    return rows, int(total)
