"""WhatsApp Business Cloud API notifications, development simulation & waitlist alerts.

Credentials are read from environment variables (see .env.example).
When WHATSAPP_MODE != 'live' or credentials are missing, notifications are
simulated and recorded in notification_logs so the entire workflow stays testable.
"""

import requests
from flask import current_app

from db import execute, query_all
from security import pretty_mobile
from services.slots import hour_label, slot_label
from services.timeutil import club_now


def is_enabled() -> bool:
    """WhatsApp notifications are kept aside/disabled until explicitly enabled."""
    return bool(current_app.config.get("WHATSAPP_ENABLED", False)) if current_app else False


def is_live_mode() -> bool:
    cfg = current_app.config
    if not is_enabled():
        return False
    return (
        cfg["WHATSAPP_MODE"] == "live"
        and bool(cfg["WHATSAPP_ACCESS_TOKEN"])
        and bool(cfg["WHATSAPP_PHONE_NUMBER_ID"])
    )


def send_whatsapp(recipient_mobile: str, message: str, notification_type: str,
                  recipient_name: str = "", booking_id=None, reminder_id=None) -> bool:
    """Send (or simulate) one WhatsApp message and record it in notification_logs."""
    if not is_enabled():
        return False
    cfg = current_app.config
    mobile = "".join(ch for ch in recipient_mobile if ch.isdigit())
    live = is_live_mode()
    status, provider_id, error = "SIMULATED", None, None

    if live:
        url = f"https://graph.facebook.com/{cfg['WHATSAPP_API_VERSION']}/{cfg['WHATSAPP_PHONE_NUMBER_ID']}/messages"
        headers = {"Authorization": f"Bearer {cfg['WHATSAPP_ACCESS_TOKEN']}", "Content-Type": "application/json"}
        template_name = cfg.get("WHATSAPP_TEMPLATE_NAME", "")
        if template_name:
            # Pre-approved Meta template whose body contains a single {{1}} variable.
            payload = {
                "messaging_product": "whatsapp",
                "to": mobile,
                "type": "template",
                "template": {
                    "name": template_name,
                    "language": {"code": cfg.get("WHATSAPP_TEMPLATE_LANGUAGE", "en_US")},
                    "components": [{"type": "body", "parameters": [{"type": "text", "text": message}]}],
                },
            }
        else:
            payload = {
                "messaging_product": "whatsapp",
                "to": mobile,
                "type": "text",
                "text": {"preview_url": False, "body": message},
            }
        try:
            resp = requests.post(url, json=payload, headers=headers, timeout=12)
            body = resp.json() if resp.content else {}
            if resp.ok and body.get("messages"):
                status = "SENT"
                provider_id = body["messages"][0].get("id")
            else:
                status = "FAILED"
                error = str(body.get("error", {}).get("message") or resp.text)[:480]
                current_app.logger.warning("WhatsApp API error: %s", error)
        except requests.RequestException as exc:
            status, error = "FAILED", str(exc)[:480]
            current_app.logger.warning("WhatsApp request failed: %s", exc)
    else:
        current_app.logger.info(
            "[WHATSAPP DEV SIMULATION] to=%s type=%s: %s", pretty_mobile(mobile), notification_type, message
        )

    channel = "WHATSAPP" if live else "DEV_SIMULATION"
    execute(
        """INSERT INTO notification_logs
           (booking_id, reminder_id, notification_type, channel, recipient_name,
            recipient_mobile, message, status, provider_message_id, error_message)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (booking_id, reminder_id, notification_type, channel, recipient_name or None,
         mobile, message, status, provider_id, error),
    )
    # Notification logging is independent of booking transactions.
    from db import get_db

    get_db().commit()
    return status in ("SENT", "SIMULATED")


def owner_booking_message(booking: dict) -> str:
    cfg = current_app.config
    date_str = booking["booking_date"].strftime("%a, %d %b %Y") if hasattr(booking["booking_date"], "strftime") else str(booking["booking_date"])
    time_str = f"{hour_label(int(booking['start_hour']))} – {hour_label(int(booking['end_hour']))}"
    players = ", ".join(booking.get("player_names", []))
    return (
        f"🎱 *New Booking at {cfg['CLUB_NAME']}*\n\n"
        f"Booking ID: *{booking['booking_ref']}*\n"
        f"Date: {date_str}\n"
        f"Time: {time_str}\n"
        f"Duration: {booking['duration_hours']} hour(s)\n"
        f"Players: {players}\n"
        f"Total: ₹{int(booking['total_amount']):,} (pay at club)\n"
        f"Main Customer: {booking['full_name']}\n"
        f"Booked online at {booking.get('created_at', club_now().strftime('%d %b %Y %I:%M %p'))}"
    )


def notify_owner_booking(booking: dict) -> bool:
    """Notify the club owner on WhatsApp when a customer books (dev mode logs it)."""
    if not is_enabled():
        return False
    cfg = current_app.config
    owner_number = cfg["OWNER_WHATSAPP_NUMBER"] or ""
    if not owner_number:
        current_app.logger.warning("OWNER_WHATSAPP_NUMBER not set; skipping owner booking notification.")
        return False
    return send_whatsapp(
        owner_number, owner_booking_message(booking), "BOOKING_CONFIRMATION",
        recipient_name="Club Owner", booking_id=booking.get("id"),
    )


def booking_confirmation_message(booking: dict) -> str:
    cfg = current_app.config
    date_str = booking["booking_date"].strftime("%a, %d %b %Y") if hasattr(booking["booking_date"], "strftime") else str(booking["booking_date"])
    players = ", ".join(booking.get("player_names", []))
    cancel_link = f"{cfg['BASE_URL']}/cancel/{booking['booking_ref']}/{booking['cancel_token']}"
    return (
        f"🎉 *Congratulations! Your slot is booked.*\n\n"
        f"*{cfg['CLUB_NAME']}*\n"
        f"Booking ID: *{booking['booking_ref']}*\n"
        f"Date: {date_str}\n"
        f"Time: {hour_label(int(booking['start_hour']))} – {hour_label(int(booking['end_hour']))}\n"
        f"Duration: {booking['duration_hours']} hour(s)\n"
        f"Players: {players}\n"
        f"Total: ₹{int(booking['total_amount']):,} (pay at the club)\n\n"
        f"Cancel before your slot starts: {cancel_link}\n"
        f"Thank you for booking with us!"
    )


def booking_cancellation_message(booking: dict) -> str:
    cfg = current_app.config
    date_str = booking["booking_date"].strftime("%a, %d %b %Y") if hasattr(booking["booking_date"], "strftime") else str(booking["booking_date"])
    time_str = f"{hour_label(int(booking['start_hour']))} – {hour_label(int(booking['end_hour']))}"
    return (
        f"🎱 *{cfg['CLUB_NAME']} - Booking Cancelled*\n\n"
        f"Booking ID: *{booking['booking_ref']}*\n"
        f"Date: {date_str} | Time: {time_str}\n"
        f"Your table has been released. We hope to see you again soon!\n"
        f"Book again: {cfg['BASE_URL']}/booking"
    )


def slot_available_message(name: str, day, hour: int) -> str:
    cfg = current_app.config
    date_str = day.strftime("%a, %d %b %Y") if hasattr(day, "strftime") else str(day)
    link = f"{cfg['BASE_URL']}/booking?date={day}&hour={hour}"
    return (
        f"🎱 *Good news, {name}!* A slot at *{cfg['CLUB_NAME']}* is now available.\n\n"
        f"Date: {date_str}\n"
        f"Time: {slot_label(hour)}\n\n"
        f"Slots are first-come, first-served and not held automatically.\n"
        f"Book now: {link}"
    )


def notify_booking_confirmation(booking: dict) -> bool:
    if not booking.get("whatsapp_consent"):
        return False
    return send_whatsapp(
        booking["mobile"], booking_confirmation_message(booking), "BOOKING_CONFIRMATION",
        recipient_name=booking["full_name"], booking_id=booking.get("id"),
    )


def notify_cancellation(booking: dict) -> None:
    """Notify customer (if consented) and always alert the owner."""
    if booking.get("whatsapp_consent"):
        send_whatsapp(
            booking["mobile"], booking_cancellation_message(booking), "BOOKING_CANCELLATION",
            recipient_name=booking["full_name"], booking_id=booking.get("id"),
        )
    cfg = current_app.config
    owner_number = cfg["OWNER_WHATSAPP_NUMBER"] or "919000000000"
    date_str = booking["booking_date"].strftime("%d %b %Y") if hasattr(booking["booking_date"], "strftime") else str(booking["booking_date"])
    time_str = f"{hour_label(int(booking['start_hour']))} – {hour_label(int(booking['end_hour']))}"
    owner_msg = (
        f"⚠️ *Cancellation Alert - {cfg['CLUB_NAME']}*\n"
        f"Booking {booking['booking_ref']} cancelled.\n"
        f"Customer: {booking['full_name']} ({pretty_mobile(booking['mobile'])})\n"
        f"Date: {date_str} | Time: {time_str}\n"
        f"Reason: {booking.get('cancellation_reason') or 'Not specified'}"
    )
    send_whatsapp(owner_number, owner_msg, "CANCELLATION_OWNER_ALERT",
                  recipient_name="Club Owner", booking_id=booking.get("id"))


def dispatch_slot_reminders(day, hours: list[int]) -> int:
    """FIFO notification of waiting customers for newly released slots.

    Reminders are never converted into reservations; everyone notified competes
    fairly on a first-come, first-served basis.
    """
    if not hours or not is_enabled():
        return 0
    placeholders = ",".join(["%s"] * len(hours))
    rows = query_all(
        f"""SELECT * FROM slot_reminders
            WHERE booking_date = %s AND hour IN ({placeholders})
              AND status = 'PENDING' AND whatsapp_consent = 1
            ORDER BY created_at ASC, id ASC""",
        (day, *hours),
    )
    sent = 0
    for row in rows:
        message = slot_available_message(row["customer_name"], row["booking_date"], int(row["hour"]))
        ok = send_whatsapp(
            row["mobile"], message, "SLOT_AVAILABLE_REMINDER",
            recipient_name=row["customer_name"], reminder_id=row["id"],
        )
        if ok:
            execute(
                "UPDATE slot_reminders SET status = 'NOTIFIED', notified_at = %s WHERE id = %s",
                (club_now(), row["id"]),
            )
            from db import get_db

            get_db().commit()
            sent += 1
    return sent


def expire_old_reminders() -> int:
    rows = query_all(
        "SELECT id FROM slot_reminders WHERE status = 'PENDING' AND booking_date < %s",
        (club_now().date(),),
    )
    if not rows:
        return 0
    ids = [r["id"] for r in rows]
    placeholders = ",".join(["%s"] * len(ids))
    execute(f"UPDATE slot_reminders SET status = 'EXPIRED' WHERE id IN ({placeholders})", ids)
    from db import get_db

    get_db().commit()
    return len(ids)


def create_reminder(day, hour: int, name: str, mobile: str, consent: bool) -> str:
    """Insert a waitlist request. Returns 'ok', 'duplicate', or 'unavailable'."""
    if not is_enabled():
        return "unavailable"
    from services.slots import get_day_status

    status = get_day_status(day)
    slot = next((s for s in status["slots"] if s["hour"] == hour), None)
    if not slot or slot["state"] != "BOOKED":
        return "unavailable"
    try:
        execute(
            """INSERT INTO slot_reminders
               (booking_date, hour, customer_name, mobile, whatsapp_consent, status)
               VALUES (%s, %s, %s, %s, %s, 'PENDING')""",
            (day, hour, name.strip(), mobile, 1 if consent else 0),
        )
        from db import get_db

        get_db().commit()
        return "ok"
    except Exception as exc:
        from db import get_db

        get_db().rollback()
        if getattr(exc, "args", (None,))[0] == 1062:
            return "duplicate"
        raise
