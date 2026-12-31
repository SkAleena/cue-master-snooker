"""Single-table hourly slot calculations and availability."""

from datetime import date, datetime, timedelta

from db import query_all, query_one
from services.timeutil import club_now

OPEN_HOUR = 10
CLOSE_HOUR = 22  # exclusive
ALL_HOURS = list(range(OPEN_HOUR, CLOSE_HOUR))


def hour_label(hour: int) -> str:
    suffix = "AM" if hour < 12 else "PM"
    h = hour % 12 or 12
    return f"{h}:00 {suffix}"


def slot_label(hour: int) -> str:
    return f"{hour_label(hour)} – {hour_label(hour + 1)}"


def parse_selected_hours(values) -> list[int]:
    """Validate a list of selected one-hour slots; must be contiguous and in range."""
    cleaned = []
    for raw in values or []:
        try:
            hour = int(raw)
        except (TypeError, ValueError):
            raise ValueError("Invalid time slot selected.")
        if hour not in ALL_HOURS:
            raise ValueError("Selected time slot is outside club hours (10 AM – 10 PM).")
        cleaned.append(hour)
    cleaned = sorted(set(cleaned))
    if not cleaned:
        raise ValueError("Please select at least one time slot.")
    if cleaned != list(range(cleaned[0], cleaned[-1] + 1)):
        raise ValueError("Please select consecutive one-hour slots for a single session.")
    return cleaned


def get_day_status(day: date, db=None) -> dict:
    """Return full 12-slot availability for a given date."""
    booked_rows = query_all(
        """SELECT bs.hour, b.booking_ref, b.status, c.full_name
           FROM booking_slots bs
           JOIN bookings b ON b.id = bs.booking_id
           JOIN customers c ON c.id = b.customer_id
           WHERE bs.booking_date = %s AND b.status IN ('CONFIRMED', 'COMPLETED')
           ORDER BY bs.hour""",
        (day,), db=db,
    )
    booked = {r["hour"]: r for r in booked_rows}

    blocked_rows = query_all(
        "SELECT hour, reason FROM blocked_slots WHERE booking_date = %s",
        (day,), db=db,
    )
    closed_reason = None
    blocked = {}
    for r in blocked_rows:
        if r["hour"] is None:
            closed_reason = r["reason"] or "Club closed for this date"
        else:
            blocked[r["hour"]] = r["reason"] or "Slot blocked by the club"

    reminder_rows = query_all(
        """SELECT hour, COUNT(*) AS cnt FROM slot_reminders
           WHERE booking_date = %s AND status = 'PENDING' AND whatsapp_consent = 1
           GROUP BY hour""",
        (day,), db=db,
    )
    reminders = {r["hour"]: int(r["cnt"]) for r in reminder_rows}

    slots = []
    for hour in ALL_HOURS:
        if closed_reason:
            state, reason = "BLOCKED", closed_reason
        elif hour in blocked:
            state, reason = "BLOCKED", blocked[hour]
        elif hour in booked:
            state, reason = "BOOKED", None
        elif is_expired(day, hour):
            state, reason = "EXPIRED", "Time has passed"
        else:
            state, reason = "AVAILABLE", None
        slots.append({
            "hour": hour,
            "label": slot_label(hour),
            "short_label": hour_label(hour),
            "state": state,
            "reason": reason,
            "booking_ref": booked[hour]["booking_ref"] if hour in booked else None,
            "customer_name": booked[hour]["full_name"] if hour in booked else None,
            "reminder_count": reminders.get(hour, 0),
        })

    available = sum(1 for s in slots if s["state"] == "AVAILABLE")
    return {
        "date": day.isoformat(),
        "closed": bool(closed_reason),
        "close_reason": closed_reason,
        "slots": slots,
        "available": available,
        "booked": sum(1 for s in slots if s["state"] == "BOOKED"),
        "blocked": sum(1 for s in slots if s["state"] == "BLOCKED"),
        "total": len(ALL_HOURS),
    }


def get_month_availability(year: int, month: int, db=None) -> dict:
    """Per-day availability summary for the booking calendar."""
    start = date(year, month, 1)
    if month == 12:
        end = date(year + 1, 1, 1)
    else:
        end = date(year, month + 1, 1)
    rows = query_all(
        """SELECT bs.booking_date, COUNT(*) AS booked
           FROM booking_slots bs
           JOIN bookings b ON b.id = bs.booking_id
           WHERE bs.booking_date >= %s AND bs.booking_date < %s
             AND b.status IN ('CONFIRMED', 'COMPLETED')
           GROUP BY bs.booking_date""",
        (start, end), db=db,
    )
    booked_map = {r["booking_date"]: int(r["booked"]) for r in rows}
    blocked_rows = query_all(
        "SELECT booking_date, COUNT(*) AS blocked FROM blocked_slots WHERE booking_date >= %s AND booking_date < %s GROUP BY booking_date",
        (start, end), db=db,
    )
    blocked_map = {r["booking_date"]: int(r["blocked"]) for r in blocked_rows}
    today = club_now().date()
    expired_count = sum(1 for h in ALL_HOURS if is_expired(today, h)) if today.year == year and today.month == month else 0
    return {
        "booked": {k.isoformat() if isinstance(k, date) else str(k): v for k, v in booked_map.items()},
        "blocked": {k.isoformat() if isinstance(k, date) else str(k): v for k, v in blocked_map.items()},
        "expired_today": expired_count,
    }


def slot_start_datetime(day: date, hour: int):
    return datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=0, second=0)


def is_expired(day: date, hour: int) -> bool:
    """True when the one-hour slot's start time has already passed (club timezone)."""
    return slot_start_datetime(day, hour) <= club_now()


def has_booked_slots(conn, day: date, hours: list[int]) -> bool:
    placeholders = ",".join(["%s"] * len(hours))
    with conn.cursor() as cur:
        cur.execute(
            f"""SELECT bs.id FROM booking_slots bs
                JOIN bookings b ON b.id = bs.booking_id
                WHERE bs.booking_date = %s AND bs.hour IN ({placeholders})
                  AND b.status IN ('CONFIRMED', 'COMPLETED') LIMIT 1""",
            (day, *hours),
        )
        return cur.fetchone() is not None


def has_blocked_slots(conn, day: date, hours: list[int]):
    placeholders = ",".join(["%s"] * len(hours))
    with conn.cursor() as cur:
        cur.execute(
            f"""SELECT hour, reason FROM blocked_slots
                WHERE booking_date = %s AND (hour IS NULL OR hour IN ({placeholders})) LIMIT 1""",
            (day, *hours),
        )
        return cur.fetchone()
